import argparse
import json


# 写作链命令集合：供上层统一 CLI（newsreader）识别并委托分派。
WRITING_COMMANDS = (
    "propose",
    "research",
    "run",
    "recheck",
    "revise",
    "publish",
    "distribute",
    "wechat-draft",
    "__build-daily",
    "__selftest",
)


def attach_commands(subcommands, *, with_workdir=False):
    """把写作链子命令挂到外部 subparsers。

    架构意图：命令定义保持单一真源。newsreader 统一 CLI 与独立的
    writing-agent CLI 共用本函数，避免两处参数漂移。

    ``with_workdir=True`` 时为每个子命令注入 ``--workdir``，供统一 CLI
    在指定工作目录内运行写作链（与采集链口径一致）。
    """
    created = []

    def _parser(name, **kwargs):
        node = subcommands.add_parser(name, **kwargs)
        created.append(node)
        return node

    propose = _parser("propose")
    propose.add_argument("--date", required=True)
    propose.add_argument("--count", type=int, default=20)

    research = _parser("research")
    research.add_argument("--draft", required=True)
    research.add_argument("--select", required=True)

    run = _parser("run")
    run.add_argument("--draft", required=True)
    run.add_argument("--select", required=True)
    run.add_argument("--image-decisions")
    run.add_argument("--image-file")

    recheck = _parser("recheck")
    recheck.add_argument("--draft", required=True)

    revise = _parser("revise")
    revise.add_argument("--draft", required=True)
    revise.add_argument("--index", type=int, required=True)
    revise.add_argument("--note", required=True)

    publish = _parser("publish")
    publish.add_argument("--draft", required=True)
    publish.add_argument("--approved-by-user", action="store_true")

    distribute = _parser("distribute")
    distribute.add_argument("--draft", required=True)
    distribute.add_argument("--out")
    distribute.add_argument("--open", action="store_true")
    distribute.add_argument(
        "--json",
        action="store_true",
        help="以单行 JSON 输出结果到标准输出，便于程序读取",
    )

    wechat = _parser("wechat-draft")
    wechat.add_argument("--draft")
    wechat.add_argument("--check", action="store_true")
    wechat.add_argument("--author")

    _parser("__build-daily")
    _parser("__selftest")

    if with_workdir:
        for node in created:
            node.add_argument(
                "--workdir",
                default=".",
                help="读取输入、写入输出的工作目录（默认当前目录）",
            )
    return subcommands


def build_parser():
    parser = argparse.ArgumentParser(prog="news-writing-agent")
    attach_commands(parser.add_subparsers(dest="command", required=True))
    return parser


def dispatch(args, *, services=None):
    """分派已解析的写作链参数；供统一 CLI 与独立 CLI 共用。"""
    if args.command == "distribute":
        from writing_agent.monetization import distribute

        if getattr(args, "json", False):
            try:
                return distribute(args)
            except (ValueError, PermissionError, FileNotFoundError) as error:
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "command": "distribute",
                            "error": str(error),
                            "error_type": type(error).__name__,
                        },
                        ensure_ascii=False,
                    )
                )
                return 2
        return distribute(args)
    if args.command == "wechat-draft":
        from writing_agent.wechat import create_draft

        return create_draft(args)
    if args.command == "__build-daily":
        from build_daily import main as build_daily_main

        return build_daily_main()
    if args.command == "__selftest":
        from pathlib import Path

        import build_daily
        import gen_script_deep
        import merge_fetch
        import newsradar_core
        from writing_agent import monetization, wechat
        from writing_agent.deepseek import SkillLoader

        package = Path(__file__).parent
        charter = (package / "charter" / "author-charter.md").read_text(encoding="utf-8")
        skill = SkillLoader().load("news-writing-agent")
        modules = ",".join(
            module.__name__
            for module in (
                build_daily,
                gen_script_deep,
                merge_fetch,
                newsradar_core,
                monetization,
                wechat,
            )
        )
        print(f"selftest ok charter={len(charter)} skill={len(skill)} modules={modules}")
        return 0
    if services is None:
        from writing_agent.services import AgentServices

        services = AgentServices.default()
    handler = {
        "propose": services.propose,
        "research": services.research,
        "run": services.run,
        "recheck": services.recheck,
        "revise": services.revise,
        "publish": services.publish,
    }
    return handler[args.command](args)


def main(argv=None, services=None):
    args = build_parser().parse_args(argv)
    return dispatch(args, services=services)
