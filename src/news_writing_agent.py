import sys

from writing_agent.cli import main


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, PermissionError, FileNotFoundError) as error:
        print(f"错误：{error}", file=sys.stderr)
        raise SystemExit(2)
