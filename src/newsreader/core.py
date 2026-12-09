"""NewsRadar 采集与分析脚本共享的纯工具与本地 Ollama 调用。"""
import json
import math
import os
import re
from pathlib import Path
from urllib.request import Request, urlopen

OLLAMA_GENERATE_URL = "http://127.0.0.1:11434/api/generate"
OLLAMA_EMBED_URL = "http://127.0.0.1:11434/api/embeddings"

DEFAULT_PROXY = "http://127.0.0.1:17890"

#: 采集链「本地 Ollama 生成模型」的唯一真源（写作链走 writing_agent/llm.py 的
#: NEWSRADAR_MODEL，两者是不同通道，不可混用）。
#:
#: 用函数而非模块级常量：cli.py 顶层就 import 各 stage，而 .env 是在 cmd_*()
#: 里才 load 的。若做成模块级常量，import 时会早于 .env 加载而拿到默认值。
LOCAL_MODEL_ENV = "NEWSRADAR_LOCAL_MODEL"
DEFAULT_LOCAL_MODEL = "qwen2.5:14b-instruct"


def local_llm_model() -> str:
    """返回采集链本地生成模型名；换模型只需改 .env 的 NEWSRADAR_LOCAL_MODEL。"""
    return os.environ.get(LOCAL_MODEL_ENV, "").strip() or DEFAULT_LOCAL_MODEL


def nums(text):
    return set(re.findall(r"\d+(?:\.\d+)?", text))


class UnionFind:
    def __init__(self, size):
        self.parent = list(range(size))

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        root_a, root_b = self.find(a), self.find(b)
        if root_a != root_b:
            self.parent[root_b] = root_a


def configure_proxy(proxy=DEFAULT_PROXY, *, lowercase=False, bypass_local=False):
    os.environ.setdefault("HTTP_PROXY", proxy)
    os.environ.setdefault("HTTPS_PROXY", proxy)
    if lowercase:
        os.environ.setdefault("http_proxy", proxy)
        os.environ.setdefault("https_proxy", proxy)
    if bypass_local:
        os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
        os.environ.setdefault("no_proxy", "localhost,127.0.0.1")


def load_env_file(path=".env"):
    """把 .env 中尚未设置的变量补充到环境变量；不打印、不覆盖已有值。"""
    env_path = Path(path)
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def ollama_generate(
    prompt,
    model,
    *,
    temperature=0,
    num_predict=512,
    timeout=120,
    url=OLLAMA_GENERATE_URL,
):
    body = json.dumps(
        {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": num_predict},
        }
    ).encode()
    request = Request(url, data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())["response"].strip()


def ollama_embed(text, model, timeout=60, url=OLLAMA_EMBED_URL):
    body = json.dumps({"model": model, "prompt": text}).encode()
    request = Request(url, data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        vector = json.loads(response.read().decode())["embedding"]
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]
