#!/usr/bin/env python3
"""跟随 WorkBuddy 当前选中的模型，同步到 NewsRadar 的 .env。

真源：~/.workbuddy/models.json（WorkBuddy 界面里选中的那一个）
目标：项目 .env 的 NEWSRADAR_MODEL + NEWSRADAR_PROVIDERS 链首项的 model

设计要点
--------
1. 不写死任何模型名 —— 用户在 WorkBuddy 换模型后，跑一次本脚本即可生效。
2. 只改 model 字段，不动 base_url / api_key_env / timeout / 回退链的其余项。
   因为 WorkBuddy 的 url/apiKey 与 NewsRadar 的通道配置属于两套体系，
   强行同步端点会破坏回退链里已验证的备用通道。
3. 默认只同步 model id；如端点也要跟随，加 --sync-url（谨慎，会改链首项 base_url）。
4. 幂等：值相同则跳过；--dry-run 预演不写盘。
5. 不读、不打印任何密钥字段。

用法
----
    python3 scripts/sync_workbuddy_model.py --show       # 看 WorkBuddy 当前选中模型
    python3 scripts/sync_workbuddy_model.py --dry-run    # 预演
    python3 scripts/sync_workbuddy_model.py              # 实际同步
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Final

ENV_MODEL: Final[str] = "NEWSRADAR_MODEL"
ENV_PROVIDERS: Final[str] = "NEWSRADAR_PROVIDERS"
WB_MODELS_FILE: Final[Path] = Path.home() / ".workbuddy" / "models.json"

EXIT_OK: Final[int] = 0
EXIT_ERROR: Final[int] = 1


class SyncError(RuntimeError):
    """可预期的失败。"""


# --------------------------------------------------------------------------- #
# 定位
# --------------------------------------------------------------------------- #
def find_project_root(start: Path) -> Path:
    for candidate in (start, *start.parents):
        if (candidate / ".env").is_file() and (candidate / "src" / "writing_agent" / "llm.py").is_file():
            return candidate
    raise SyncError(f"从 {start} 往上找不到 NewsRadar 项目根目录")


def read_workbuddy_model() -> dict[str, Any]:
    """从 WorkBuddy models.json 读取当前选中的模型（只取非敏感字段）。"""
    if not WB_MODELS_FILE.is_file():
        raise SyncError(f"找不到 WorkBuddy 模型配置：{WB_MODELS_FILE}")
    try:
        data = json.loads(WB_MODELS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SyncError(f"读取 WorkBuddy 模型配置失败：{exc}") from exc

    entries = data if isinstance(data, list) else [data]
    if not entries:
        raise SyncError("WorkBuddy 模型配置为空，请先在 WorkBuddy 里选中一个模型")
    first = entries[0]
    if not isinstance(first, dict):
        raise SyncError("WorkBuddy 模型配置格式异常")

    model_id = first.get("modelId") or first.get("id")
    if not model_id:
        raise SyncError("WorkBuddy 模型配置缺少 modelId / id")
    return {
        "id": str(model_id),
        "name": str(first.get("name") or model_id),
        "url": str(first.get("url") or first.get("endpoint") or ""),
    }


# --------------------------------------------------------------------------- #
# .env 读写（沿用 set_model.py 的语义）
# --------------------------------------------------------------------------- #
def get_env_value(lines: list[str], name: str) -> str | None:
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(name + "="):
            return stripped[len(name) + 1 :]
    return None


def set_env_value(lines: list[str], name: str, value: str) -> list[str]:
    out: list[str] = []
    replaced = False
    for line in lines:
        if line.strip().startswith(name + "="):
            if not replaced:
                out.append(f"{name}={value}\n")
                replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"{name}={value}\n")
    return out


def sync_primary_provider(lines: list[str], model: str, sync_url: bool, url: str) -> tuple[list[str], bool]:
    """同步 NEWSRADAR_PROVIDERS 链首项的 model（可选 base_url）。"""
    raw = get_env_value(lines, ENV_PROVIDERS)
    if not raw:
        return lines, False
    try:
        chain = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SyncError(f"{ENV_PROVIDERS} 不是合法 JSON：{exc}") from exc
    if not isinstance(chain, list) or not chain:
        return lines, False

    first = chain[0]
    if not isinstance(first, dict):
        return lines, False

    changed = False
    if first.get("model") != model:
        first["model"] = model
        changed = True
    if sync_url and url and first.get("base_url") != url:
        first["base_url"] = url
        changed = True
    if not changed:
        return lines, False

    new_raw = json.dumps(chain, ensure_ascii=False, separators=(",", ":"))
    return set_env_value(lines, ENV_PROVIDERS, new_raw), True


def write_env(env_path: Path, lines: list[str]) -> None:
    backup = env_path.with_name(env_path.name + ".bak-sync-model")
    shutil.copy2(env_path, backup)
    env_path.write_text("".join(lines), encoding="utf-8")


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser(description="跟随 WorkBuddy 当前选中模型同步到 NewsRadar .env")
    parser.add_argument("--show", action="store_true", help="只显示 WorkBuddy 当前选中模型")
    parser.add_argument("--dry-run", action="store_true", help="预演，不写盘")
    parser.add_argument("--sync-url", action="store_true", help="同时同步链首项 base_url（谨慎）")
    args = parser.parse_args()

    try:
        wb = read_workbuddy_model()
        print(f"WorkBuddy 当前模型: {wb['id']}  ({wb['name']})")
        if args.show:
            return EXIT_OK

        root = find_project_root(Path.cwd())
        env_path = root / ".env"
        lines = env_path.read_text(encoding="utf-8").splitlines(keepends=True)

        current = get_env_value(lines, ENV_MODEL)
        if current == wb["id"]:
            print(f"{ENV_MODEL} 已是 {wb['id']}，无需改动")
        else:
            lines = set_env_value(lines, ENV_MODEL, wb["id"])
            print(f"{ENV_MODEL}: {current or '<未设置>'} -> {wb['id']}")

        lines, chain_changed = sync_primary_provider(lines, wb["id"], args.sync_url, wb["url"])
        if chain_changed:
            print(f"{ENV_PROVIDERS} 链首项已同步（model{' + base_url' if args.sync_url else ''}）")

        if args.dry_run:
            print("--dry-run：未写盘")
            return EXIT_OK

        write_env(env_path, lines)
        print(f"已写入 {env_path}（备份 .bak-sync-model）")
        return EXIT_OK
    except SyncError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
