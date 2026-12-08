import json
import os
import re
from pathlib import Path
from urllib.request import Request, urlopen


DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"


class DeepSeekClient:
    def __init__(self, model="deepseek-chat"):
        self.model = model

    def _api_key(self):
        key = os.environ.get("DEEPSEEK_API_KEY")
        if not key:
            raise RuntimeError("缺少 DEEPSEEK_API_KEY 环境变量")
        return key

    def _payload(self, system, user, temperature):
        return {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": 6000,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }

    def call(self, system, user, temperature=0.7):
        key = self._api_key()
        payload = self._payload(system, user, temperature)
        request = Request(
            DEEPSEEK_URL,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
            },
            method="POST",
        )
        with urlopen(request, timeout=150) as response:
            data = json.loads(response.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()

    def call_json(self, system, user, temperature=0.7):
        next_user = user
        for attempt in range(2):
            raw = self.call(system, next_user, temperature=temperature)
            try:
                return _parse_json_object(raw)
            except (json.JSONDecodeError, ValueError) as error:
                if attempt == 1:
                    raise ValueError(f"模型未返回有效 JSON: {raw}") from error
            next_user = "上次输出不是有效 JSON 对象。只返回 JSON。\n" + user


def _parse_json_object(text):
    stripped = text.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", stripped, re.DOTALL)
    if fence:
        stripped = fence.group(1).strip()
    data = json.loads(stripped)
    if not isinstance(data, dict):
        raise ValueError("JSON 顶层不是对象")
    return data


class SkillLoader:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else Path(__file__).parent / "skills"

    def load(self, name):
        if not re.fullmatch(r"[a-z0-9-]+", name):
            raise ValueError("Skill 名称无效")
        path = self.root / name / "SKILL.md"
        if not path.is_file():
            raise FileNotFoundError(path)
        return path.read_text(encoding="utf-8")
