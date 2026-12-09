"""统一命令行入口。

用法示例：
  newsreader pipeline --workdir ./data
  newsreader fetch --workdir ./data
  newsreader translate --limit 5
  newsreader cluster
  newsreader diff
  newsreader summarize
  newsreader daily --date 2026-12-07

运行依赖（均为本机服务，不产生付费调用）：
  - Ollama  http://127.0.0.1:11434   模型 NEWSRADAR_LOCAL_MODEL（默认 qwen2.5:14b-instruct）/ bge-m3
  - GeLink  http://127.0.0.1:17890   抓取代理，可用 GEPROXY 覆盖
云端翻译兜底仅在显式设置 GROQ_API_KEY / GEMINI_API_KEY 时启用。
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

from newsreader import __version__
from newsreader import cluster, daily, diff, fetch_list, fetch_rss, merge, summarize, translate
from newsreader.core import load_env_file, local_llm_model

# 写作链：以单一真源方式挂接（agents → 深度评论 → 审校 → 发布 → 分发）。
from writing_agent import cli as writing_cli

STAGES = {
    "fetch_rss": fetch_rss,
    "fetch_list": fetch_list,
    "merge": merge,
    "translate": translate,
    "cluster": cluster,
    "diff": diff,
    "summarize": summarize,
    "daily": daily,
}

RESOURCE_DIR = Path(__file__).resolve().parent / "resources"
CONFIG_FILES = ("survey-result.json", "cat.json", "country.json", "source-zh.json")


def _add_common(parser):
    parser.add_argument(
        "--workdir",
        default=".",
        help="读取输入、写入输出的工作目录（默认当前目录）",
    )


def build_parser():
    parser = argparse.ArgumentParser(
        prog="newsreader",
        description="新闻抓取 → 翻译 → 聚类 → 差异分析 → 每日摘要 HTML",
        epilog=(
            "环境变量：GEPROXY 抓取代理；"
            "GROQ_API_KEY / GEMINI_API_KEY 仅在需要云端翻译兜底时设置。"
        ),
    )
    parser.add_argument("--version", action="version", version=f"newsreader {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pipeline = sub.add_parser("pipeline", help="依次执行抓取、翻译、聚类、差异分析、日报")
    _add_common(p_pipeline)
    _add_fetch_args(p_pipeline)
    _add_translate_args(p_pipeline)
    _add_cluster_args(p_pipeline)
    p_pipeline.add_argument("--skip-translate", action="store_true")
    p_pipeline.add_argument("--with-summary", action="store_true", help="额外生成一句话概述")
    p_pipeline.add_argument("--no-daily", action="store_true", help="不生成日报 HTML")
    p_pipeline.add_argument("--date", default=None, help="日报日期，默认今天")

    p_fetch = sub.add_parser("fetch", help="RSS + 列表页采集并抓正文")
    _add_common(p_fetch)
    _add_fetch_args(p_fetch)

    p_translate = sub.add_parser("translate", help="标题翻译")
    _add_common(p_translate)
    _add_translate_args(p_translate)

    p_cluster = sub.add_parser("cluster", help="混合聚类同一事件")
    _add_common(p_cluster)
    _add_cluster_args(p_cluster)

    p_diff = sub.add_parser("diff", help="四层差异分析")
    _add_common(p_diff)
    p_diff.add_argument("--all", action="store_true", help="分析所有簇（含单源）")

    p_summary = sub.add_parser("summarize", help="生成一句话新闻概述")
    _add_common(p_summary)
    p_summary.add_argument("--audit-only", action="store_true", help="只审计，不生成")
    p_summary.add_argument("--source", default="", help="只处理特定来源（子串匹配）")

    p_daily = sub.add_parser("daily", help="生成每日摘要 HTML")
    _add_common(p_daily)
    p_daily.add_argument("--date", default=None, help="日报日期，默认今天")
    p_daily.add_argument("--out-dir", default=None)

    p_selftest = sub.add_parser("selftest", help="离线自检（不联网、不调用模型）")
    _add_common(p_selftest)

    # 写作链：复用 writing_agent 的命令定义（单一真源），统一注入 --workdir。
    writing_cli.attach_commands(sub, with_workdir=True)
    return parser


def _add_fetch_args(parser):
    parser.add_argument("--hours", type=int, default=48, help="RSS 时间窗（小时）")
    parser.add_argument("--per-source", type=int, default=3, help="每个来源保留条数")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--list-limit", type=int, default=10, help="列表页每源最多链接数")
    parser.add_argument("--skip-rss", action="store_true")
    parser.add_argument("--skip-list", action="store_true")


def _add_translate_args(parser):
    parser.add_argument("--model", default=None, help="本地生成模型；默认取 NEWSRADAR_LOCAL_MODEL")
    parser.add_argument("--limit", type=int, default=0, help="只翻前 N 条，0 为全部")
    parser.add_argument(
        "--provider",
        default="auto",
        choices=["auto", "local", "gtrans", "cloud"],
    )


def _add_cluster_args(parser):
    parser.add_argument("--emb", default="bge-m3")
    parser.add_argument("--llm", default=None, help="本地生成模型；默认取 NEWSRADAR_LOCAL_MODEL")
    parser.add_argument("--recall", type=float, default=0.55)


def _prepare(workdir):
    """切换到工作目录、加载 .env、补齐内置配置。"""
    path = Path(workdir).expanduser().resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"工作目录不存在: {path}")
    load_env_file(str(path / ".env"))
    os.chdir(path)
    for name in CONFIG_FILES:
        target = path / name
        if target.exists():
            continue
        source = RESOURCE_DIR / name
        if source.is_file():
            shutil.copyfile(source, target)
    return path


def _stage(name, argv):
    return STAGES[name].main(argv)


def _step(title, name, argv):
    print(f"\n=== {title} ===", file=sys.stderr)
    code = _stage(name, argv)
    return int(code or 0)


def _fetch_args(a):
    return [
        "--hours", str(a.hours),
        "--per-source", str(a.per_source),
        "--workers", str(a.workers),
    ]


def _translate_args(a):
    return ["--model", a.model or local_llm_model(),
            "--provider", a.provider, "--limit", str(a.limit)]


def _cluster_args(a):
    return ["--emb", a.emb, "--llm", a.llm or local_llm_model(),
            "--recall", str(a.recall)]


def cmd_fetch(a):
    _prepare(a.workdir)
    if not a.skip_rss:
        _step("1/3 RSS 采集", "fetch_rss", ["--survey", "survey-result.json", "--out", "rss-digest"] + _fetch_args(a))
    if not a.skip_list:
        _step(
            "2/3 列表页采集",
            "fetch_list",
            ["--survey", "survey-result.json", "--out", "list-digest",
             "--limit", str(a.list_limit), "--workers", str(a.workers)],
        )
    _step(
        "3/3 合并 + 正文",
        "merge",
        ["--out", "daily-digest", "--per-source", str(a.per_source), "--workers", str(a.workers)],
    )
    return 0


def cmd_translate(a):
    _prepare(a.workdir)
    return _stage(
        "translate",
        ["--data", "daily-digest.json", "--out", "daily-digest-zh.json"] + _translate_args(a),
    ) or 0


def cmd_cluster(a):
    _prepare(a.workdir)
    return _stage(
        "cluster",
        ["--data", "daily-digest-zh.json", "--out", "clusters-hybrid"] + _cluster_args(a),
    ) or 0


def cmd_diff(a):
    _prepare(a.workdir)
    argv = [
        "--clusters", "clusters-hybrid.json",
        "--digest", "daily-digest-zh.json",
        "--out", "clusters-hybrid-diff",
    ]
    if a.all:
        argv.append("--all")
    return _stage("diff", argv) or 0


def cmd_summarize(a):
    _prepare(a.workdir)
    argv = []
    if a.audit_only:
        argv.append("--audit-only")
    if a.source:
        argv += ["--source", a.source]
    return _stage("summarize", argv) or 0


def cmd_daily(a):
    _prepare(a.workdir)
    argv = []
    if a.date:
        argv += ["--date", a.date]
    if a.out_dir:
        argv += ["--out-dir", a.out_dir]
    return _stage("daily", argv) or 0


def cmd_pipeline(a):
    _prepare(a.workdir)
    failures = []

    def attempt(title, name, argv):
        try:
            _step(title, name, argv)
        except Exception as error:  # 单个阶段失败不阻断后续可降级阶段
            failures.append((title, str(error)))
            print(f"  ⚠️ {title} 失败：{error}", file=sys.stderr)

    if not a.skip_rss:
        attempt("1/6 RSS 采集", "fetch_rss",
                ["--survey", "survey-result.json", "--out", "rss-digest"] + _fetch_args(a))
    if not a.skip_list:
        attempt("2/6 列表页采集", "fetch_list",
                ["--survey", "survey-result.json", "--out", "list-digest",
                 "--limit", str(a.list_limit), "--workers", str(a.workers)])
    attempt("3/6 合并 + 正文", "merge",
            ["--out", "daily-digest", "--per-source", str(a.per_source),
             "--workers", str(a.workers)])
    if not a.skip_translate:
        attempt("4/6 翻译", "translate",
                ["--data", "daily-digest.json", "--out", "daily-digest-zh.json"] + _translate_args(a))
    attempt("5/6 聚类", "cluster",
            ["--data", "daily-digest-zh.json", "--out", "clusters-hybrid"] + _cluster_args(a))
    attempt("6/6 差异分析", "diff",
            ["--clusters", "clusters-hybrid.json", "--digest", "daily-digest-zh.json",
             "--out", "clusters-hybrid-diff"])
    if a.with_summary:
        attempt("附加：一句话概述", "summarize", [])
    if not a.no_daily:
        argv = ["--date", a.date] if a.date else []
        attempt("附加：日报 HTML", "daily", argv)

    if failures:
        print("\n以下阶段失败，已尽量继续：", file=sys.stderr)
        for title, error in failures:
            print(f"  - {title}: {error}", file=sys.stderr)
        return 1
    print("\n✅ 流水线完成", file=sys.stderr)
    return 0


def cmd_selftest(a):
    path = _prepare(a.workdir)
    modules = tuple(STAGES)
    for name in modules:
        _ = STAGES[name]
    missing = [name for name in CONFIG_FILES if not (path / name).exists()]
    if missing:
        raise FileNotFoundError(f"缺少配置：{', '.join(missing)}")

    # 写作链资源自检（双链合一）：章程、Skill、审校规则须内置可读。
    from pathlib import Path as _Path
    from writing_agent.deepseek import SkillLoader

    pkg = _Path(writing_cli.__file__).parent
    charter = (pkg / "charter" / "author-charter.md").read_text(encoding="utf-8")
    skill = SkillLoader().load("news-writing-agent")
    writing_modules = (
        "writing_agent.pipeline", "writing_agent.services",
        "writing_agent.monetization", "build_daily", "gen_script_deep",
        "merge_fetch", "newsradar_core",
    )
    for name in writing_modules:
        __import__(name)

    print(f"newsreader {__version__}")
    print(f"workdir={path}")
    print(f"collect_modules={','.join(modules)}")
    print(f"writing_modules={','.join(writing_modules)}")
    print(f"resources={','.join(CONFIG_FILES)}")
    print(f"charter={len(charter)} skill={len(skill)}")
    return 0


COMMANDS = {
    "pipeline": cmd_pipeline,
    "fetch": cmd_fetch,
    "translate": cmd_translate,
    "cluster": cmd_cluster,
    "diff": cmd_diff,
    "summarize": cmd_summarize,
    "daily": cmd_daily,
    "selftest": cmd_selftest,
}


def cmd_writing(a):
    """写作链统一入口：先切工作目录/加载 .env，再委托给写作链分派器。"""
    _prepare(a.workdir)
    return writing_cli.dispatch(a) or 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    handler = COMMANDS.get(args.command)
    if handler is None and args.command in writing_cli.WRITING_COMMANDS:
        handler = cmd_writing
    try:
        return handler(args) or 0
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, PermissionError, IndexError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
