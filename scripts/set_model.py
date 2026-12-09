#!/usr/bin/env python3
"""切换 NewsRadar 使用的模型（``NEWSRADAR_MODEL``）。

用法::

    python3 scripts/set_model.py --model deepseek-v4.1-flash
    python3 scripts/set_model.py --show

保护逻辑
--------
只有当 ``.env`` 里 ``NEWSRADAR_MODEL`` 的**当前值**是 ``space-bunny`` 或
``deepseek-v4.1-flash`` 时才会改写 —— 这两个值是「无人值守定时任务」可以
自行管理的默认值。用户手动选了别的模型，说明那是他的选择，脚本会输出
「已跳过」并保持原样。

需要强行覆盖时显式加 ``--force``。

为什么还要同步 ``NEWSRADAR_PROVIDERS``
--------------------------------------
``NEWSRADAR_PROVIDERS`` 非空时回退链优先，而链首项就是主通道
（见 ``.env`` 里的注释「也是回退链的第 1 项」）。只改
``NEWSRADAR_MODEL`` 的话，主通道仍然跑旧模型 —— 换模型不会真正生效。
所以改写时同步链首项的 ``model`` 字段，其余字段（端点、key、超时）原样保留。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Final

MODEL_ENV_NAME: Final[str] = "NEWSRADAR_MODEL"
PROVIDERS_ENV_NAME: Final[str] = "NEWSRADAR_PROVIDERS"

#: 允许定时任务自行改写的当前模型值。其余取值视为「用户手动选的」。
SWITCHABLE_CURRENT_MODELS: Final[frozenset[str]] = frozenset(
    {"space-bunny", "deepseek-v4.1-flash"}
)

EXIT_OK: Final[int] = 0
EXIT_ERROR: Final[int] = 1


class SetModelError(RuntimeError):
    """脚本自身的可预期失败（找不到项目、.env 格式坏了等）。"""


# --------------------------------------------------------------------------- #
# 定位项目
# --------------------------------------------------------------------------- #
def find_project_root(start: Path) -> Path:
    """从 ``start`` 往上找 NewsRadar 项目根目录。

    判据：同时存在 ``.env`` 和 ``src/writing_agent/llm.py`` —— 单有 ``.env``
    会误命中仓库里其它配置文件。
    """
    for candidate in (start, *start.parents):
        if (candidate / ".env").is_file() and (candidate / "src" / "writing_agent" / "llm.py").is_file():
            return candidate
    raise SetModelError(
        f"从 {start} 往上找不到 NewsRadar 项目根目录"
        f"（需要同时存在 .env 与 src/writing_agent/llm.py）"
    )


# --------------------------------------------------------------------------- #
# .env 解析
# --------------------------------------------------------------------------- #
def read_env_lines(env_path: Path) -> list[str]:
    """读出 ``.env`` 的原始行（保留注释与空行）。"""
    try:
        return env_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise SetModelError(f"读取 {env_path} 失败：{exc}") from exc


def get_env_value(lines: list[str], name: str) -> str | None:
    """取环境变量的当前值；未设置返回 ``None``。注释行不算设置。"""
    prefix = f"{name}="
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#") or not stripped.startswith(prefix):
            continue
        return stripped[len(prefix):].strip().strip("\"'")
    return None


def set_env_value(lines: list[str], name: str, value: str) -> list[str]:
    """就地改写环境变量；不存在则追加到末尾。返回新行列表。"""
    prefix = f"{name}="
    updated = list(lines)
    for index, line in enumerate(updated):
        stripped = line.strip()
        if stripped.startswith("#") or not stripped.startswith(prefix):
            continue
        updated[index] = f"{name}={value}"
        return updated
    updated.append(f"{name}={value}")
    return updated


def sync_primary_provider(lines: list[str], model: str) -> tuple[list[str], bool]:
    """把回退链首项的 ``model`` 同步成 ``model``。

    返回 ``(新行列表, 是否真的改了)``。链首项就是主通道，只改
    ``NEWSRADAR_MODEL`` 不改这里的话，换模型不会生效。
    """
    raw = get_env_value(lines, PROVIDERS_ENV_NAME)
    if not raw:
        return lines, False

    try:
        chain: list[dict[str, Any]] = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SetModelError(f"{PROVIDERS_ENV_NAME} 不是合法 JSON，无法同步链首项：{exc}") from exc

    if not chain or not isinstance(chain[0], dict):
        return lines, False
    if chain[0].get("model") == model:
        return lines, False

    chain[0]["model"] = model
    # 用紧凑分隔符，保持与 .env 里原有写法一致（不引入多余空格）。
    payload = json.dumps(chain, ensure_ascii=False, separators=(",", ":"))
    return set_env_value(lines, PROVIDERS_ENV_NAME, payload), True


# --------------------------------------------------------------------------- #
# 写盘
# --------------------------------------------------------------------------- #
def write_env(env_path: Path, lines: list[str]) -> None:
    """原子写回 ``.env``，并保留原有权限位。"""
    backup_path = env_path.with_suffix(env_path.suffix + ".bak")
    shutil.copy2(env_path, backup_path)

    tmp_path = env_path.with_suffix(env_path.suffix + ".tmp")
    try:
        tmp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.chmod(tmp_path, env_path.stat().st_mode & 0o777)
        os.replace(tmp_path, env_path)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise SetModelError(f"写回 {env_path} 失败：{exc}") from exc


# --------------------------------------------------------------------------- #
# 子命令
# --------------------------------------------------------------------------- #
def cmd_show(root: Path) -> int:
    """打印当前模型配置。"""
    env_path = root / ".env"
    lines = read_env_lines(env_path)

    current = get_env_value(lines, MODEL_ENV_NAME)
    providers_raw = get_env_value(lines, PROVIDERS_ENV_NAME)
    primary = None
    if providers_raw:
        try:
            chain = json.loads(providers_raw)
            if chain and isinstance(chain[0], dict):
                primary = chain[0].get("model")
        except json.JSONDecodeError:
            primary = "<解析失败>"

    print(f"项目根目录: {root}")
    print(f"配置文件  : {env_path}")
    print(f"{MODEL_ENV_NAME} = {current if current else '<未设置>'}")
    print(f"回退链首项模型 = {primary if primary else '<无回退链>'}")
    return EXIT_OK


def cmd_set(root: Path, target: str, force: bool) -> int:
    """把模型切成 ``target``，受保护逻辑约束。"""
    env_path = root / ".env"
    lines = read_env_lines(env_path)

    current = get_env_value(lines, MODEL_ENV_NAME)
    if current == target:
        print(f"当前模型已经是 {target}，无需改动。")
        return EXIT_OK

    if current is not None and current not in SWITCHABLE_CURRENT_MODELS and not force:
        print(
            f"已跳过：{MODEL_ENV_NAME} 当前值是 {current}，"
            f"不在可自动改写的范围（{'、'.join(sorted(SWITCHABLE_CURRENT_MODELS))}），"
            f"说明是手动选定的模型，保持原样。"
        )
        return EXIT_OK

    updated = set_env_value(lines, MODEL_ENV_NAME, target)
    updated, chain_synced = sync_primary_provider(updated, target)
    write_env(env_path, updated)

    print(f"已把 {MODEL_ENV_NAME} 从 {current if current else '<未设置>'} 改为 {target}。")
    if chain_synced:
        print(f"已同步 {PROVIDERS_ENV_NAME} 链首项的 model（主通道即链首项，否则不生效）。")
    print(f"备份: {env_path.with_suffix(env_path.suffix + '.bak')}")
    return EXIT_OK


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="set_model.py",
        description="切换 NewsRadar 的模型（NEWSRADAR_MODEL）。",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", metavar="NAME", help="要切换到的模型 id，例如 deepseek-v4.1-flash")
    group.add_argument("--show", action="store_true", help="只打印当前模型，不做任何改动")
    parser.add_argument(
        "--force",
        action="store_true",
        help="跳过保护逻辑，即使当前模型是手动选定的也强行改写",
    )
    parser.add_argument(
        "--project",
        metavar="DIR",
        default=None,
        help="项目根目录；默认从脚本所在位置往上找",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        start = Path(args.project).resolve() if args.project else Path(__file__).resolve().parent
        root = find_project_root(start)
        if args.show:
            return cmd_show(root)
        return cmd_set(root, args.model, args.force)
    except SetModelError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
