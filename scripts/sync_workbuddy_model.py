#!/usr/bin/env python3
"""跟随 WorkBuddy 当前选中的模型，同步到 NewsRadar 的 .env。

真源（按优先级，v2 修正）
-------------------------
1. 会话使用记录：~/.workbuddy/storage/user-*/scoped/*/conversationContextUsage.json
   取 updatedAt 最大的 modelId —— 这是「最近一次对话实际在用的模型」，
   最接近界面里显示的「当前选中」。内置模型（Hy4 / space-bunny 等）只在这里出现。
2. 切换记录交叉验证：同目录 msg-center.json 里的 workbuddy://switch-model?modelId=xxx
3. 展示名 / 自定义端点：~/.workbuddy/models.json
   仅当用户手动加过自定义模型（如某个本地代理）时命中；它不是选中态真源。
   v1 错把这里当成真源，读到的是残留的 gemini 自定义代理，已修正。

目标
----
项目 .env 的 NEWSRADAR_MODEL + NEWSRADAR_PROVIDERS 链首项的 model。

设计要点
--------
1. 不写死任何模型名 —— 用户在 WorkBuddy 换模型后，跑一次本脚本即可生效。
2. 只改 model 字段，不动 base_url / api_key_env / timeout / 回退链其余项。
3. 内置模型（不在 models.json 里）走 WorkBuddy 免密钥网关，需要 provider=workbuddy
   与 publishableKey。本脚本检测到这种组合会明确告警，但不擅自改 provider ——
   端点与凭证属于另一套决策，需人工确认。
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
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Final

ENV_MODEL: Final[str] = "NEWSRADAR_MODEL"
ENV_PROVIDERS: Final[str] = "NEWSRADAR_PROVIDERS"
ENV_LLM_PROVIDER: Final[str] = "NEWSRADAR_LLM_PROVIDER"
WB_HOME: Final[Path] = Path.home() / ".workbuddy"
WB_MODELS_FILE: Final[Path] = WB_HOME / "models.json"
WB_STORAGE: Final[Path] = WB_HOME / "storage"
CONTEXT_USAGE: Final[str] = "conversationContextUsage.json"
MSG_CENTER: Final[str] = "msg-center.json"
SWITCH_MODEL_RE: Final[re.Pattern[str]] = re.compile(r"switch-model\?modelId=([A-Za-z0-9._-]+)")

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


def _iter_json_files(filename: str):
    """遍历 ~/.workbuddy/storage/user-*/scoped/*/<filename>。"""
    if not WB_STORAGE.is_dir():
        return
    for user_dir in sorted(WB_STORAGE.glob("user-*")):
        scoped = user_dir / "scoped"
        if not scoped.is_dir():
            continue
        for scope_dir in sorted(scoped.iterdir()):
            if not scope_dir.is_dir():
                continue
            path = scope_dir / filename
            if path.is_file():
                yield path


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_usage_selection() -> dict[str, Any] | None:
    """从会话使用记录里取 updatedAt 最大的 modelId。"""
    best: dict[str, Any] | None = None
    for path in _iter_json_files(CONTEXT_USAGE):
        data = _read_json(path)
        if not isinstance(data, dict):
            continue
        for entry in data.values():
            if not isinstance(entry, dict):
                continue
            model_id = entry.get("modelId")
            if not model_id:
                continue
            try:
                updated = int(entry.get("updatedAt") or 0)
            except (TypeError, ValueError):
                updated = 0
            if best is None or updated > best["updated"]:
                best = {"id": str(model_id), "updated": updated, "source": path.parent.name}
    return best


def _read_switch_selection() -> str | None:
    """从 msg-center 的用户切换记录里取 modelId（交叉验证用）。"""
    for path in _iter_json_files(MSG_CENTER):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        ids = SWITCH_MODEL_RE.findall(text)
        if ids:
            return ids[-1]
    return None


def _read_custom_models() -> dict[str, dict[str, str]]:
    """读自定义模型表（id -> {name, url}），不碰密钥字段。"""
    out: dict[str, dict[str, str]] = {}
    if not WB_MODELS_FILE.is_file():
        return out
    data = _read_json(WB_MODELS_FILE)
    entries = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        mid = entry.get("modelId") or entry.get("id")
        if not mid:
            continue
        out[str(mid)] = {
            "name": str(entry.get("name") or mid),
            "url": str(entry.get("url") or entry.get("endpoint") or ""),
        }
    return out


def read_workbuddy_model() -> dict[str, Any]:
    """解析 WorkBuddy 当前选中模型（只取非敏感字段）。"""
    usage = _read_usage_selection()
    switch = _read_switch_selection()

    if usage is None and switch is None:
        raise SyncError(
            "找不到 WorkBuddy 当前选中模型：会话使用记录与切换记录均为空，"
            "请先在 WorkBuddy 里选中一个模型并发起一次对话"
        )

    model_id = usage["id"] if usage else switch  # type: ignore[assignment]
    custom = _read_custom_models()
    info = custom.get(str(model_id), {})
    builtin = str(model_id) not in custom

    agree = bool(usage and switch and usage["id"] == switch)
    return {
        "id": str(model_id),
        "name": info.get("name") or (str(model_id) + "（WorkBuddy 内置模型）" if builtin else str(model_id)),
        "url": info.get("url", ""),
        "builtin": builtin,
        "usage_source": usage["source"] if usage else "",
        "switch_id": switch or "",
        "agree": agree,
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
        print(f"WorkBuddy 当前选中模型: {wb['id']}  ({wb['name']})")
        print(f"  来源: 会话使用记录 {wb['usage_source'] or '<无>'}"
              f" / 切换记录 {wb['switch_id'] or '<无>'}"
              f" / {'两源一致' if wb['agree'] else '两源不一致，以会话使用记录为准'}")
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

        llm_provider = get_env_value(lines, ENV_LLM_PROVIDER) or "workbuddy"
        if wb["builtin"] and llm_provider != "workbuddy":
            print(
                "⚠️  该模型是 WorkBuddy 内置模型，当前 provider 仍为 "
                f"{llm_provider}，仅改 model 不会生效。\n"
                "    需改用 NEWSRADAR_LLM_PROVIDER=workbuddy 并配置 NEWSRADAR_PUBLISHABLE_KEY\n"
                "    与网关地址，本脚本不擅自改动 provider / 凭证。"
            )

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
