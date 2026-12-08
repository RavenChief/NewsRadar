"""兼容层 —— 旧模块名保留，指向新的统一接入层。

历史
----
本模块原先自带一套 DeepSeek HTTP 实现（``DeepSeekClient``）。模型选型收敛到
:mod:`writing_agent.llm` 之后，这里只保留两样东西：

1. ``SkillLoader`` —— 与模型无关，继续留在原处，避免无谓改动调用方。
2. ``DeepSeekClient`` —— 旧名保留为兼容别名，语义变成"显式指向某个
   OpenAI 兼容端点"。**项目默认不再使用它** —— 默认模型由
   ``NEWSRADAR_MODEL`` 决定（默认 ``space-bunny``，即用户在 WorkBuddy 里
   选中的那一个）。

新代码请直接用 :func:`writing_agent.llm.build_client`。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from writing_agent.llm import (
    LLMConfig,
    LLMError,
    OpenAICompatibleClient,
    build_client,
    extract_json_object,
    load_llm_config,
)

__all__ = [
    "DEEPSEEK_URL",
    "DeepSeekClient",
    "SkillLoader",
    "build_client",
    "extract_json_object",
    "load_llm_config",
]

DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"
"""DeepSeek 的 OpenAI 兼容端点（仅在显式配置 ``provider=openai`` 时使用）。"""


class DeepSeekClient(OpenAICompatibleClient):
    """兼容别名：显式指向 DeepSeek 的 OpenAI 兼容端点。

    .. deprecated::
        不再是默认通道。模型选型统一由 ``NEWSRADAR_MODEL`` 决定，
        请改用 :func:`writing_agent.llm.build_client`。
    """

    def __init__(self, model: str = "deepseek-chat") -> None:
        super().__init__(
            LLMConfig(
                provider="openai",
                model=model,
                base_url=(os.environ.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com/v1").rstrip("/"),
                api_key=os.environ.get("DEEPSEEK_API_KEY", ""),
                api_key_env="DEEPSEEK_API_KEY",
                timeout=150.0,
                temperature=0.7,
                max_tokens=6000,
            )
        )


class SkillLoader:
    """按名字加载 ``skills/<name>/SKILL.md``。"""

    def __init__(self, root=None):
        self.root = Path(root) if root is not None else Path(__file__).parent / "skills"

    def load(self, name):
        if not re.fullmatch(r"[a-z0-9-]+", name):
            raise ValueError("Skill 名称无效")
        path = self.root / name / "SKILL.md"
        if not path.is_file():
            raise FileNotFoundError(path)
        return path.read_text(encoding="utf-8")
