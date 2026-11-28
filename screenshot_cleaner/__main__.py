"""Windows GUI and scriptable offline CLI."""

import argparse
import sys

from . import __version__


def main(argv=None):
    parser = argparse.ArgumentParser(prog="screenshot-cleaner", description="离线检测和清理 JPEG/PNG")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command")
    for command, help_text in (("inspect", "只读检测"), ("clean", "验证后写出副本")):
        options = commands.add_parser(command, help=help_text)
        options.add_argument("paths", nargs="+", help="文件或文件夹，文件夹仅处理第一层")
        options.add_argument("--report", help="另存 UTF-8 JSON 报告，要求文件名未被占用")
        options.add_argument("--strip-icc", action="store_true", help="清除颜色配置，可能改变显示颜色")
        if command == "clean":
            options.add_argument("--out", help="副本目录，默认使用各原图旁的 cleaned 文件夹")
    commands.add_parser("gui", help="打开桌面窗口")
    args = parser.parse_args(argv)

    try:
        if args.command in (None, "gui"):
            from .gui import run
            run()
            return 0
        from .service import batch_report, inputs, process, report_json, save_report
    except ModuleNotFoundError as exc:
        print(f"缺少运行组件 {exc.name}，请参阅 README.md。", file=sys.stderr)
        return 2

    clean = args.command == "clean"
    try:
        selected = list(inputs(args.paths))
    except (OSError, RuntimeError) as exc:
        print(f"无法读取输入列表（{exc.__class__.__name__}）", file=sys.stderr)
        return 2
    if not selected:
        print("文件夹里没有可处理的 JPEG/PNG", file=sys.stderr)
        return 2
    results = [process(path, clean=clean, output_dir=getattr(args, "out", None),
                       strip_icc=args.strip_icc) for path in selected]
    report = batch_report(results, clean=clean, strip_icc=args.strip_icc)
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write(report_json(report))
    else:
        sys.stdout.write(report_json(report).decode("utf-8"))
    if args.report:
        try:
            save_report(args.report, report)
        except OSError as exc:
            print(f"报告另存失败，结果已显示在终端（{exc.__class__.__name__}）", file=sys.stderr)
            return 2
    return int(any(item["status"] == "error" for item in results))


if __name__ == "__main__":
    raise SystemExit(main())
