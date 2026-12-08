"""统一大模型接入层 —— 模型选型的唯一真源。

背景
----
项目原先把大模型写死在三处：

* ``writing_agent/deepseek.py`` —— ``DeepSeekClient`` 直接打 ``api.deepseek.com``
* ``gen_script_deep.py`` —— ``_call_deepseek()`` 又抄了一份同样的 HTTP 调用
* ``translate.py`` —— 云端兜底打 Groq / Gemini

三处各带一套 key、各自超时、各自的 JSON 解析。换模型要改三个文件，
而且默认值永远落在 DeepSeek 上 —— 那是在用户自己的 WorkBuddy 积分之外
另外烧一份账单。

本模块把这些收敛成一层：

* **模型选型唯一真源**：``NEWSRADAR_MODEL``，默认 ``gemini-3.5-flash-lite``
  （即用户在 WorkBuddy「自定义」里选中的那一个）。换模型只改这一个值，全项目立即生效，
  不存在"某个文件还留着旧模型"的情况。
* **Provider 可插拔**：

  ==============  ==========================================================
  provider        通道
  ==============  ==========================================================
  ``workbuddy``   WorkBuddy 云服务网关，免密钥，消耗用户自己的 WorkBuddy 积分
  ``openai``      任意 OpenAI 兼容端点（DeepSeek / OpenAI / 自建网关）
  ``ollama``      本机 Ollama，完全免费，适合大批量翻译这类高调用量任务
  ==============  ==========================================================

* **零新依赖**：只用标准库，macOS arm64 打包体积不受影响。
* **可测试**：解析逻辑（``iter_sse_content`` / ``extract_delta_content`` /
  ``extract_json_object``）都是纯函数，不触网即可单测。

环境变量
--------
=============================  ================================================
变量                            含义
=============================  ================================================
``NEWSRADAR_LLM_PROVIDER``      ``workbuddy``（默认）/ ``openai`` / ``ollama``
``NEWSRADAR_MODEL``             模型 id，默认 ``gemini-3.5-flash-lite``
``NEWSRADAR_BASE_URL``          网关地址
``NEWSRADAR_PUBLISHABLE_KEY``   WorkBuddy 网关的 publishableKey
``NEWSRADAR_API_KEY``           OpenAI 兼容端点的 API Key
``NEWSRADAR_TIMEOUT``           单次请求超时秒数，默认 180
``NEWSRADAR_TEMPERATURE``       默认采样温度，默认 0.7
``NEWSRADAR_MAX_TOKENS``        单次输出上限，默认 4000
``NEWSRADAR_PROVIDERS``        多通道回退链（JSON 数组），见 :func:`load_provider_chain`
=============================  ================================================

多通道回退
----------
免费额度都带限流和抖动，单通道在 07:30 定时任务里挂一次就得手工补跑。
把一个 JSON 数组塞进 ``NEWSRADAR_PROVIDERS``，接入层就会按顺序尝试，
前一个失败（网络错误 / 429 / 5xx / 空回复）自动切下一个::

    NEWSRADAR_PROVIDERS='[
      {"provider":"openai","model":"glm-4.7-flash",
       "base_url":"https://open.bigmodel.cn/api/paas/v4",
       "api_key_env":"ZHIPU_API_KEY","extra_body":{"thinking":{"type":"disabled"}}},
      {"provider":"openai","model":"gemini-3.5-flash-lite",
       "base_url":"https://generativelanguage.googleapis.com/v1beta/openai",
       "api_key_env":"GEMINI_API_KEY"}
    ]'

每个条目可用的键：``provider`` / ``model`` / ``base_url`` / ``api_key`` /
``api_key_env``（从环境变量取 key，推荐）/ ``timeout`` / ``temperature`` /
``max_tokens`` / ``extra_body``（原样并入请求体，用来传厂商私有参数）/
``no_auth``（免鉴权端点）/ ``optional``（key 缺失时跳过而不报错）。
``base_url`` 支持 ``${VAR}`` 插值，用于 Cloudflare 这类把 account_id 放进路径的端点。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Mapping, Protocol, runtime_checkable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

__all__ = [
    "DEFAULT_MODEL",
    "FallbackClient",
    "LLMClient",
    "LLMConfig",
    "LLMConfigError",
    "LLMError",
    "LLMRequestError",
    "LLMResponseError",
    "OllamaClient",
    "OpenAICompatibleClient",
    "WorkBuddyClient",
    "build_client",
    "extract_delta_content",
    "extract_json_object",
    "iter_sse_content",
    "load_llm_config",
    "load_provider_chain",
]


DEFAULT_MODEL = "gemini-3.5-flash-lite"
"""默认模型：用户在 WorkBuddy「自定义」里选中的那一个。

换模型 = 改 ``NEWSRADAR_MODEL``（或 ``load_llm_config(model=...)``），
不需要动任何业务代码。注意 ``NEWSRADAR_PROVIDERS`` 非空时回退链优先，
换主通道需同步改链首项。
"""

WORKBUDDY_LLM_PATH = "/.cloud/llm/chat/completions"
"""WorkBuddy 云服务的 LLM 数据面路径。"""

REASONING_EFFORTS = ("low", "medium", "high", "xhigh", "max")
"""推理档位。各模型对思考链的支持不同：不支持关闭思考的模型最低只能降到 ``low``。"""

OLLAMA_DEFAULT_BASE_URL = "http://127.0.0.1:11434"

_AUTH_STYLES = ("webapp-access-key", "bearer", "x-publishable-key", "query")

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
"""默认 UA。

urllib 默认发 ``Python-urllib/3.x``，Cloudflare 前置的端点（Groq、部分网关）
会直接用 1010 拦掉——日志里看起来像"模型不可用"，其实是 UA 被拉黑。
"""


# --------------------------------------------------------------------------- #
# 异常体系
# --------------------------------------------------------------------------- #
class LLMError(RuntimeError):
    """所有大模型接入错误的基类。"""


class LLMConfigError(LLMError):
    """配置缺失或非法 —— 通常是环境变量没写。"""


class LLMRequestError(LLMError):
    """网络层失败：连不上、超时、被拒绝。"""


class LLMResponseError(LLMError, ValueError):
    """模型返回了无法解析的内容。

    同时继承 ``ValueError``：老代码路径用 ``ValueError`` 表达"模型没给出
    可解析的 JSON"，保留这个类型关系，既有调用方的 except 分支不用改。
    """


# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class LLMConfig:
    """一次模型接入所需的全部参数。"""

    provider: str = "workbuddy"
    model: str = DEFAULT_MODEL
    base_url: str = ""
    api_key: str = ""
    api_key_env: str = "NEWSRADAR_API_KEY"
    timeout: float = 180.0
    temperature: float = 0.7
    max_tokens: int = 4000
    reasoning_effort: str = ""
    origin: str = ""
    extra_headers: Mapping[str, str] = field(default_factory=dict)
    no_auth: bool = False
    """免鉴权端点（如 Kilo 免费池：不带 Authorization 头才能用）。"""
    extra_body: Mapping[str, Any] = field(default_factory=dict)
    """原样并入请求体的厂商私有参数（如智谱的 ``thinking``、百炼的 ``enable_thinking``）。"""


@dataclass(frozen=True)
class _RawConfig:
    """环境变量读取结果（尚未套用 provider 默认值）。"""

    provider: str
    model: str
    base_url: str
    api_key: str
    timeout: float
    temperature: float
    max_tokens: int
    reasoning_effort: str
    origin: str


@runtime_checkable
class LLMClient(Protocol):
    """业务代码只依赖这个协议，不关心底层是哪个 provider。"""

    model: str

    def call(
        self,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """单轮对话，返回模型正文。``max_tokens`` 可临时压低本次输出上限。"""

    def call_json(
        self,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """要求模型返回 JSON 对象。"""


# --------------------------------------------------------------------------- #
# 纯函数工具
# --------------------------------------------------------------------------- #
def extract_json_object(text: str) -> dict[str, Any]:
    """从模型输出里抠出 JSON 对象（容忍 ```json 围栏）。"""
    stripped = (text or "").strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", stripped, re.DOTALL)
    if fence:
        stripped = fence.group(1).strip()
    data = json.loads(stripped)
    if not isinstance(data, dict):
        raise ValueError("JSON 顶层不是对象")
    return data


def extract_delta_content(chunk: Mapping[str, Any]) -> str:
    """从一个流式分片里取出文本增量。"""
    if not isinstance(chunk, Mapping):
        return ""
    choices = chunk.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, Mapping):
        return ""
    for key in ("delta", "message"):
        holder = first.get(key)
        if isinstance(holder, Mapping):
            content = holder.get("content")
            if isinstance(content, str):
                return content
    text = first.get("text")
    return text if isinstance(text, str) else ""


def iter_sse_content(lines: Iterable[str | bytes]) -> Iterator[str]:
    """把 SSE 行流解析成文本增量序列。

    只关心 ``data:`` 帧；``[DONE]`` 结束流；``event: error`` 抛异常。
    """
    for raw in lines:
        line = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw
        line = line.strip()
        if not line or line.startswith(":") or not line.startswith("data:"):
            continue
        payload = line[len("data:") :].strip()
        if payload == "[DONE]":
            return
        if not payload:
            continue
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if isinstance(chunk, Mapping) and chunk.get("error"):
            raise LLMResponseError(f"模型返回错误：{chunk['error']}")
        text = extract_delta_content(chunk)
        if text:
            yield text


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or "").strip() or default


def _env_float(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as error:
        raise LLMConfigError(f"环境变量 {name} 不是合法数字：{raw}") from error


def _env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as error:
        raise LLMConfigError(f"环境变量 {name} 不是合法整数：{raw}") from error


def load_llm_config(**overrides: Any) -> LLMConfig:
    """读取环境变量并套用 provider 默认值，得到最终配置。

    显式传入的 ``overrides`` 优先于环境变量 —— 这样测试和临时换模型
    都不需要改环境。
    """
    raw = _RawConfig(
        provider=str(overrides.pop("provider", "") or _env("NEWSRADAR_LLM_PROVIDER", "workbuddy")).strip().lower(),
        model=str(overrides.pop("model", "") or _env("NEWSRADAR_MODEL", DEFAULT_MODEL)).strip(),
        base_url=str(overrides.pop("base_url", "") or _env("NEWSRADAR_BASE_URL", "")).strip(),
        api_key=str(
            overrides.pop("api_key", "")
            or _env("NEWSRADAR_PUBLISHABLE_KEY")
            or _env("NEWSRADAR_API_KEY")
            or _env("DEEPSEEK_API_KEY")
        ).strip(),
        timeout=float(overrides.pop("timeout", 0) or _env_float("NEWSRADAR_TIMEOUT", 180.0)),
        temperature=float(overrides.pop("temperature", 0) or _env_float("NEWSRADAR_TEMPERATURE", 0.7)),
        max_tokens=int(overrides.pop("max_tokens", 0) or _env_int("NEWSRADAR_MAX_TOKENS", 4000)),
        reasoning_effort=str(
            overrides.pop("reasoning_effort", "") or _env("NEWSRADAR_REASONING_EFFORT")
        ).strip().lower(),
        origin=str(overrides.pop("origin", "") or _env("NEWSRADAR_ORIGIN", "")).strip(),
    )
    if overrides:
        raise LLMConfigError(f"未知的配置项：{sorted(overrides)}")

    effort = raw.reasoning_effort
    if effort and effort not in REASONING_EFFORTS:
        raise LLMConfigError(
            f"NEWSRADAR_REASONING_EFFORT 取值非法：{effort}"
            f"（可用：{'、'.join(REASONING_EFFORTS)}）"
        )

    provider = raw.provider
    base_url = raw.base_url
    api_key = raw.api_key

    if provider == "workbuddy":
        if not base_url:
            raise LLMConfigError(
                "缺少 WorkBuddy 网关地址：请设置 NEWSRADAR_BASE_URL"
                "（在 WorkBuddy 里开通 NewsRadar 应用的云服务后即可拿到）"
            )
        if not api_key:
            raise LLMConfigError(
                "缺少 WorkBuddy publishableKey：请设置 NEWSRADAR_PUBLISHABLE_KEY"
            )
    elif provider in {"openai", "openai_compatible"}:
        provider = "openai"
        base_url = base_url or _env("DEEPSEEK_BASE_URL")
        if not base_url:
            raise LLMConfigError(
                "缺少 OpenAI 兼容端点地址：请设置 NEWSRADAR_BASE_URL"
                "（例如 https://api.deepseek.com/v1）"
            )
        if not api_key:
            raise LLMConfigError(
                "缺少 API Key：请设置 NEWSRADAR_API_KEY"
                "（或沿用旧变量 DEEPSEEK_API_KEY）"
            )
    elif provider == "ollama":
        base_url = base_url or OLLAMA_DEFAULT_BASE_URL
    else:
        raise LLMConfigError(
            f"未知的 LLM provider：{provider}（可用：workbuddy / openai / ollama）"
        )

    return LLMConfig(
        provider=provider,
        model=raw.model,
        base_url=base_url.rstrip("/"),
        api_key=api_key,
        api_key_env="NEWSRADAR_PUBLISHABLE_KEY" if provider == "workbuddy" else "NEWSRADAR_API_KEY",
        timeout=raw.timeout,
        temperature=raw.temperature,
        max_tokens=raw.max_tokens,
        reasoning_effort=effort,
        origin=raw.origin,
    )


# --------------------------------------------------------------------------- #
# Provider 实现
# --------------------------------------------------------------------------- #
class _JsonCapable:
    """给任何 ``call`` 补一个 ``call_json``。"""

    def call_json(
        self,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        next_user = user
        raw = ""
        last_error: Exception | None = None
        for _ in range(2):
            raw = self.call(  # type: ignore[attr-defined]
                system, next_user, temperature=temperature, max_tokens=max_tokens
            )
            try:
                return extract_json_object(raw)
            except (json.JSONDecodeError, ValueError) as error:
                last_error = error
                next_user = "上次输出不是有效 JSON 对象。只返回 JSON。\n" + user
        raise LLMResponseError(f"模型未返回有效 JSON: {raw}") from last_error


class WorkBuddyClient(_JsonCapable):
    """走 WorkBuddy 云服务的免密钥 LLM 网关。

    调用应用自己的数据面 ``/.cloud/llm/chat/completions``，消耗的是用户账号的
    WorkBuddy 积分，而不是某个第三方模型厂商的独立账单 —— 这正是"用我选的模型"
    落到工程上的形态。

    该接口只支持流式（``stream: true``），因此必须自己解析 SSE。
    """

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self.model = config.model
        self._auth_style: str | None = None

    def _url(self, style: str) -> str:
        base = self.config.base_url.rstrip("/")
        if style == "query":
            separator = "&" if "?" in base else "?"
            return f"{base}{WORKBUDDY_LLM_PATH}{separator}{urlencode({'publishableKey': self.config.api_key})}"
        return f"{base}{WORKBUDDY_LLM_PATH}"

    def _headers(self, style: str) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": USER_AGENT,
        }
        # Origin 只在显式配置时发：服务端按「应用自己的域名」校验，
        # 把数据面域名当 Origin 会被 403 拒掉；命令行脚本本来就没有 Origin。
        if self.config.origin:
            headers["Origin"] = self.config.origin
        if style == "webapp-access-key":
            # 云 SDK 实际使用的头名：x-wb-webapp-access-key = publishableKey
            headers["x-wb-webapp-access-key"] = self.config.api_key
        elif style == "bearer":
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        elif style == "x-publishable-key":
            headers["X-Publishable-Key"] = self.config.api_key
        headers.update(self.config.extra_headers)
        return headers

    def _payload(
        self,
        system: str,
        user: str,
        temperature: float | None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": True,
            "temperature": (
                self.config.temperature if temperature is None else temperature
            ),
            "max_tokens": _fit(self.config.max_tokens, max_tokens),
        }
        # reasoning 是 Genie BaaS 扩展，只对 WorkBuddy 网关有意义；
        # 丢给 OpenAI 兼容端点会被当成非法参数拒掉。
        if self.config.reasoning_effort:
            payload["reasoning"] = {"effort": self.config.reasoning_effort}
        if self.config.extra_body:
            payload.update(self.config.extra_body)
        return payload

    def _stream_once(
        self,
        style: str,
        system: str,
        user: str,
        temperature: float | None,
        max_tokens: int | None = None,
    ) -> Iterator[str]:
        request = Request(
            self._url(style),
            data=json.dumps(
                self._payload(system, user, temperature, max_tokens), ensure_ascii=False
            ).encode(
                "utf-8"
            ),
            headers=self._headers(style),
            method="POST",
        )
        with urlopen(request, timeout=self.config.timeout) as response:
            yield from iter_sse_content(response)

    def _stream(
        self,
        system: str,
        user: str,
        temperature: float | None,
        max_tokens: int | None = None,
    ) -> Iterator[str]:
        styles = (self._auth_style,) if self._auth_style else _AUTH_STYLES
        last_error: Exception | None = None
        for index, style in enumerate(styles):
            try:
                yield from self._stream_once(style, system, user, temperature, max_tokens)
            except HTTPError as error:
                last_error = error
                retryable = error.code in (401, 403) and index < len(styles) - 1
                if not retryable:
                    raise LLMRequestError(
                        f"WorkBuddy 网关返回 HTTP {error.code}："
                        f"{_read_error_body(error)}"
                    ) from error
                continue
            except URLError as error:
                raise LLMRequestError(
                    f"无法连接 WorkBuddy 网关 {self.config.base_url}：{error.reason}"
                ) from error
            except TimeoutError as error:
                raise LLMRequestError(
                    f"WorkBuddy 网关请求超时（{self.config.timeout}s）"
                ) from error
            else:
                self._auth_style = style
                return
        raise LLMRequestError(
            f"WorkBuddy 网关鉴权失败：{last_error}"
        )

    def call(
        self,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        started = time.time()
        text = "".join(self._stream(system, user, temperature, max_tokens)).strip()
        _log(
            f"{self.config.model} {time.time() - started:.0f}s → {len(text)} 字"
            f"（{self.config.provider}）"
        )
        return text


class OpenAICompatibleClient(_JsonCapable):
    """任意 OpenAI 兼容端点（DeepSeek / OpenAI / 自建网关）。"""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self.model = config.model

    def _url(self) -> str:
        base = self.config.base_url.rstrip("/")
        return f"{base}/chat/completions"

    def _payload(
        self,
        system: str,
        user: str,
        temperature: float | None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        # 不带 reasoning —— 那是 Genie BaaS 扩展，OpenAI 兼容端点会当成非法参数。
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": (
                self.config.temperature if temperature is None else temperature
            ),
            "max_tokens": _fit(self.config.max_tokens, max_tokens),
        }
        # 厂商私有参数：智谱思考模型必须带 thinking.type=disabled，
        # 否则全部 token 花在 reasoning_content 上，content 为空。
        if self.config.extra_body:
            payload.update(self.config.extra_body)
        return payload

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
        if not self.config.no_auth:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def call(
        self,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        if not self.config.no_auth and not self.config.api_key:
            raise LLMRequestError(f"缺少 API Key：请设置 {self.config.api_key_env}")
        payload = self._payload(system, user, temperature, max_tokens)
        request = Request(
            self._url(),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        started = time.time()
        try:
            with urlopen(request, timeout=self.config.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            raise LLMRequestError(
                f"OpenAI 兼容端点返回 HTTP {error.code}：{_read_error_body(error)}"
            ) from error
        except URLError as error:
            raise LLMRequestError(
                f"无法连接 {self.config.base_url}：{error.reason}"
            ) from error
        except TimeoutError as error:
            raise LLMRequestError(
                f"请求超时（{self.config.timeout}s）"
            ) from error
        try:
            choice = data["choices"][0]
            message = choice.get("message") or {}
            text = (message.get("content") or "").strip()
            finish_reason = choice.get("finish_reason")
        except (KeyError, IndexError, TypeError, AttributeError) as error:
            raise LLMResponseError(f"模型响应结构异常：{str(data)[:200]}") from error

        if finish_reason == "length" and text:
            # 被 max_tokens 截断：短任务（翻译/标题）几乎不会遇到，长文写作会遇到。
            # 必须报错让回退链换一个额度更大的通道，否则会静默产出半截文章。
            raise LLMResponseError(
                f"输出被 max_tokens={self.config.max_tokens} 截断（finish_reason=length），"
                f"已生成 {len(text)} 字"
            )

        if not text:
            # 思考模型把 token 全花在 reasoning_content 上时 content 是 null/空。
            # 这种情况必须显式报错，否则会让回退链误以为"成功但没内容"。
            reasoning = str(message.get("reasoning_content") or message.get("reasoning") or "")
            if reasoning:
                raise LLMResponseError(
                    f"模型只输出思考内容（{len(reasoning)} 字），content 为空；"
                    "需要关闭 thinking 或调大 max_tokens"
                )
            raise LLMResponseError("模型返回空正文")
        _log(
            f"{self.config.model} {time.time() - started:.0f}s → {len(text)} 字"
            f"（{self.config.provider}）"
        )
        return text


class OllamaClient(_JsonCapable):
    """本机 Ollama —— 完全免费，适合翻译这类高调用量、低难度的批量任务。"""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self.model = config.model

    def call(
        self,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        payload = {
            "model": self.config.model,
            "prompt": f"{system}\n\n{user}",
            "stream": False,
            "options": {
                "temperature": (
                    self.config.temperature if temperature is None else temperature
                ),
                "num_predict": _fit(self.config.max_tokens, max_tokens),
            },
        }
        request = Request(
            f"{self.config.base_url.rstrip('/')}/api/generate",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.config.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            raise LLMRequestError(
                f"Ollama 返回 HTTP {error.code}：{_read_error_body(error)}"
            ) from error
        except URLError as error:
            raise LLMRequestError(
                f"无法连接本机 Ollama {self.config.base_url}：{error.reason}"
            ) from error
        text = str(data.get("response") or "").strip()
        if not text:
            raise LLMResponseError("Ollama 返回空内容")
        return text


# --------------------------------------------------------------------------- #
# 多通道回退
# --------------------------------------------------------------------------- #
_CHAIN_PROVIDERS = ("openai", "openai_compatible", "workbuddy", "ollama")

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand_env_refs(value: str) -> str:
    """把 ``${VAR}`` 换成环境变量值（Cloudflare 的 base_url 里要带 account_id）。"""
    if not value or "${" not in value:
        return value
    return _ENV_REF.sub(lambda m: os.environ.get(m.group(1), ""), value)


def load_provider_chain(spec: str | None = None) -> list[LLMConfig]:
    """解析 ``NEWSRADAR_PROVIDERS``（JSON 数组）为按优先级排列的配置列表。

    空值 → 返回空列表（表示"不用回退链，走单通道"）。格式错误直接报错，
    因为静默忽略会让定时任务在凌晨用一个它以为存在、其实没生效的通道。
    """
    raw = spec if spec is not None else _env("NEWSRADAR_PROVIDERS")
    if not raw.strip():
        return []

    try:
        entries = json.loads(raw)
    except json.JSONDecodeError as error:
        raise LLMConfigError(f"NEWSRADAR_PROVIDERS 不是合法 JSON：{error}") from error

    if isinstance(entries, Mapping):
        entries = [entries]
    if not isinstance(entries, list) or not entries:
        raise LLMConfigError("NEWSRADAR_PROVIDERS 必须是非空 JSON 数组")

    configs: list[LLMConfig] = []
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, Mapping):
            raise LLMConfigError(f"NEWSRADAR_PROVIDERS 第 {index} 项不是对象")

        provider = str(entry.get("provider") or "openai").strip().lower()
        if provider not in _CHAIN_PROVIDERS:
            raise LLMConfigError(
                f"NEWSRADAR_PROVIDERS 第 {index} 项 provider 非法：{provider}"
                f"（可用：{' / '.join(sorted(set(_CHAIN_PROVIDERS)))}）"
            )
        if provider == "openai_compatible":
            provider = "openai"

        model = _expand_env_refs(str(entry.get("model") or "").strip())
        if not model:
            raise LLMConfigError(f"NEWSRADAR_PROVIDERS 第 {index} 项缺少 model")

        base_url = _expand_env_refs(str(entry.get("base_url") or "").strip()).rstrip("/")
        if provider == "ollama" and not base_url:
            base_url = OLLAMA_DEFAULT_BASE_URL
        if not base_url:
            raise LLMConfigError(f"NEWSRADAR_PROVIDERS 第 {index} 项缺少 base_url")

        api_key = _expand_env_refs(str(entry.get("api_key") or "").strip())
        key_env = str(entry.get("api_key_env") or "").strip()
        optional = bool(entry.get("optional"))
        if not api_key and key_env:
            api_key = _env(key_env)
            if not api_key:
                if optional:
                    # 还没注册/还没填 key 的通道直接跳过，等 key 到位自动生效。
                    _log(f"NEWSRADAR_PROVIDERS 第 {index} 项（{model}）缺 {key_env}，已跳过")
                    continue
                raise LLMConfigError(
                    f"NEWSRADAR_PROVIDERS 第 {index} 项引用了 {key_env}，但该环境变量为空"
                )
        no_auth = bool(entry.get("no_auth"))
        if provider != "ollama" and not api_key and not no_auth:
            raise LLMConfigError(
                f"NEWSRADAR_PROVIDERS 第 {index} 项缺少 api_key / api_key_env"
            )

        extra_body = entry.get("extra_body") or {}
        if not isinstance(extra_body, Mapping):
            raise LLMConfigError(f"NEWSRADAR_PROVIDERS 第 {index} 项 extra_body 必须是对象")

        configs.append(
            LLMConfig(
                provider=provider,
                model=model,
                base_url=base_url,
                api_key=api_key,
                api_key_env=key_env or "NEWSRADAR_API_KEY",
                timeout=float(entry.get("timeout") or _env_float("NEWSRADAR_TIMEOUT", 180.0)),
                temperature=float(
                    entry.get("temperature") or _env_float("NEWSRADAR_TEMPERATURE", 0.7)
                ),
                max_tokens=int(entry.get("max_tokens") or _env_int("NEWSRADAR_MAX_TOKENS", 4000)),
                reasoning_effort=str(entry.get("reasoning_effort") or "").strip().lower(),
                no_auth=no_auth,
                extra_body=dict(extra_body),
            )
        )
    return configs


class FallbackClient(_JsonCapable):
    """按顺序尝试多个通道，前一个失败自动切下一个。

    "失败"包括：连不上、超时、429/5xx、返回空正文。最后一项也失败时
    把所有通道的错误一起抛出 —— 日志里能直接看出是谁挂的，不用翻三个平台。
    """

    def __init__(self, clients: Iterable[LLMClient], *, label: str = "") -> None:
        self._clients = list(clients)
        if not self._clients:
            raise LLMConfigError("回退链为空")
        self.model = getattr(self._clients[0], "model", "")
        self.label = label or self.describe(self._clients)
        self.last_used: str | None = None

    @staticmethod
    def describe(clients: Iterable[LLMClient]) -> str:
        return " → ".join(str(getattr(c, "model", "?")) for c in clients)

    def call(
        self,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        failures: list[str] = []
        total = len(self._clients)
        for index, client in enumerate(self._clients, start=1):
            model = str(getattr(client, "model", "?"))
            try:
                text = client.call(
                    system, user, temperature=temperature, max_tokens=max_tokens
                )
            except LLMError as error:
                failures.append(f"{model}: {error}")
                _log(f"通道 {index}/{total}（{model}）失败，切下一个：{str(error)[:160]}")
                continue
            if not (text or "").strip():
                failures.append(f"{model}: 空回复")
                _log(f"通道 {index}/{total}（{model}）返回空正文，切下一个")
                continue
            if index > 1:
                _log(f"已回退到通道 {index}/{total}（{model}）")
            self.last_used = model
            return text
        raise LLMRequestError("所有模型通道均失败：\n  - " + "\n  - ".join(failures))


# --------------------------------------------------------------------------- #
# 工厂
# --------------------------------------------------------------------------- #
def _build_single(config: LLMConfig) -> LLMClient:
    if config.provider == "workbuddy":
        return WorkBuddyClient(config)
    if config.provider == "openai":
        return OpenAICompatibleClient(config)
    if config.provider == "ollama":
        return OllamaClient(config)
    raise LLMConfigError(f"未知的 LLM provider：{config.provider}")


def build_client(config: LLMConfig | None = None) -> LLMClient:
    """按配置造出客户端；显式配置优先，否则自动装配多通道回退链。"""
    if config is not None:
        return _build_single(config)
    chain = load_provider_chain()
    if chain:
        return FallbackClient([_build_single(item) for item in chain])
    return _build_single(load_llm_config())


class LazyLLMClient:
    """延迟构造的模型客户端。

    配置缺失属于**运行时**问题，不该在程序启动时就炸 —— 不依赖模型的阶段
    （比如纯计算的候选打分）必须能跑完。真正要调模型的那一刻再解析配置，
    报错信息里会直接写明该配哪个环境变量。
    """

    def __init__(self, config: LLMConfig | None = None) -> None:
        self._config = config
        self._client: LLMClient | None = None

    @property
    def client(self) -> LLMClient:
        if self._client is None:
            self._client = build_client(self._config)
        return self._client

    @property
    def model(self) -> str:
        return self.client.model

    def call(
        self,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        return self.client.call(system, user, temperature, max_tokens)

    def call_json(
        self,
        system: str,
        user: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        return self.client.call_json(system, user, temperature, max_tokens)


def _fit(configured: int, requested: int | None) -> int:
    """本次调用的 max_tokens：不超过通道配置上限。"""
    if not requested or requested <= 0:
        return configured
    return min(int(requested), int(configured))


def _read_error_body(error: HTTPError) -> str:
    try:
        return error.read().decode("utf-8", "replace")[:300]
    except Exception:  # noqa: BLE001 - 错误正文读不出来不应掩盖原始错误
        return error.reason or ""


def _log(message: str) -> None:
    print(f"    [llm] {message}", file=sys.stderr)
