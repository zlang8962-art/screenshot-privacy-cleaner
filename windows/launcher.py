"""Entry point for the bundled Windows desktop application."""

from pathlib import Path
import sys

from screenshot_cleaner.gui import Window, run


def smoke_test(source, report_path):
    import tkinter as tk

    from screenshot_cleaner.service import batch_report, process, save_report

    root = tk.Tk()
    root.withdraw()
    try:
        Window(root)
        root.update_idletasks()
    finally:
        root.destroy()
    report_path = Path(report_path)
    result = process(source, clean=True, output_dir=report_path.parent / "cleaned")
    save_report(report_path, batch_report([result], clean=True, strip_icc=False))
    return int(result["status"] == "error")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--smoke-test":
        raise SystemExit(smoke_test(*sys.argv[2:]))
    run()
