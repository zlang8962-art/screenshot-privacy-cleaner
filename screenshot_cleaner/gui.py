"""Small desktop front end for the same processing service used by the CLI."""

from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .service import batch_report, inputs, process, save_report

STATUS = {"inspected": "已检测", "cleaned": "已清理", "copied": "副本已验证", "error": "未输出"}
ACTIONS = {"remove": "移除", "normalize": "规范化", "keep": "保留"}


class Window:
    def __init__(self, root):
        self.root = root
        self.paths = ()
        self.output_dir = ""
        self.events = Queue()
        self.busy = False
        self.results = []
        self.report = None
        self.strip_icc = tk.BooleanVar(root)
        self.selection = tk.StringVar(root, "请选择 JPEG / PNG 文件或文件夹")
        self.destination = tk.StringVar(root, "输出位置　原图旁的 cleaned 文件夹")
        self.status = tk.StringVar(root, "就绪")

        root.title("截图隐私清理")
        root.geometry("850x620")
        root.minsize(640, 480)
        root.protocol("WM_DELETE_WINDOW", self.close)
        outer = ttk.Frame(root, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="截图隐私清理", font=("Microsoft YaHei UI", 19, "bold")).pack(anchor="w")
        ttk.Label(outer, text="离线检测 JPEG / PNG 元数据，验证通过后保存副本。").pack(anchor="w", pady=(4, 12))

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill="x")
        self.controls = []
        for label, handler in (("选择图片", self.choose_files), ("选择文件夹", self.choose_folder),
                               ("输出位置", self.choose_output), ("仅检测", lambda: self.start(False)),
                               ("清理并验证", lambda: self.start(True))):
            button = ttk.Button(toolbar, text=label, command=handler)
            button.pack(side="left", padx=(0, 6))
            self.controls.append(button)
        self.save = ttk.Button(toolbar, text="导出报告", command=self.export, state="disabled")
        self.save.pack(side="right")
        ttk.Label(outer, textvariable=self.selection, wraplength=580).pack(anchor="w", pady=(8, 0))
        ttk.Label(outer, textvariable=self.destination, wraplength=580).pack(anchor="w")
        icc = ttk.Checkbutton(outer, text="同时移除 ICC 颜色配置（可能改变显示颜色）",
                              variable=self.strip_icc)
        icc.pack(anchor="w", pady=(2, 8))
        self.controls.append(icc)

        panes = ttk.Panedwindow(outer, orient="vertical")
        panes.pack(fill="both", expand=True)
        table_box = ttk.Frame(panes)
        self.table = ttk.Treeview(table_box, columns=("file", "state", "output"),
                                  show="headings", selectmode="browse", height=6)
        for name, label, width in (("file", "原图文件", 255), ("state", "结果", 120),
                                   ("output", "副本文件", 255)):
            self.table.heading(name, text=label)
            self.table.column(name, width=width, stretch=name != "state")
        self.table.bind("<<TreeviewSelect>>", self.show_details)
        self._scroll(table_box, self.table)
        panes.add(table_box, weight=1)

        details_box = ttk.Frame(panes)
        self.details = tk.Text(details_box, height=12, wrap="word", state="disabled",
                               font=("Microsoft YaHei UI", 10), padx=10, pady=8)
        self._scroll(details_box, self.details)
        panes.add(details_box, weight=2)
        self.set_details("选中结果可查看原图和副本的文件结构、保留项及像素验证。")
        ttk.Label(outer, textvariable=self.status).pack(anchor="w", pady=(7, 0))

    @staticmethod
    def _scroll(parent, widget):
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=widget.yview)
        scrollbar.pack(side="right", fill="y")
        widget.configure(yscrollcommand=scrollbar.set)
        widget.pack(side="left", fill="both", expand=True)

    def set_details(self, text):
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def choose_files(self):
        files = filedialog.askopenfilenames(parent=self.root, title="选择原图",
                  filetypes=[("JPEG 和 PNG", "*.jpg *.jpeg *.png"), ("所有文件", "*")])
        if files:
            self.paths = files
            self.selection.set(f"已选 {len(files)} 个文件")

    def choose_folder(self):
        path = filedialog.askdirectory(parent=self.root, title="选择图片文件夹")
        if path:
            self.paths = (path,)
            self.selection.set(f"文件夹（仅第一层）　{path}")

    def choose_output(self):
        path = filedialog.askdirectory(parent=self.root, title="选择副本输出位置")
        if path:
            self.output_dir = path
            self.destination.set(f"输出位置　{path}")

    def start(self, clean):
        if not self.paths:
            messagebox.showinfo("截图隐私清理", "请先选择图片或文件夹。", parent=self.root)
            return
        self.busy = True
        self.results.clear()
        self.report = None
        self.table.delete(*self.table.get_children())
        self.set_details("")
        self.save.configure(state="disabled")
        for button in self.controls:
            button.configure(state="disabled")
        self.status.set("正在处理…")
        Thread(target=self.work, args=(self.paths, self.output_dir or None, clean,
                                      self.strip_icc.get()), daemon=True).start()
        self.root.after(60, self.poll)

    def work(self, paths, output_dir, clean, strip_icc):
        error = None
        try:
            for path in inputs(paths):
                self.events.put(("item", process(path, clean=clean, output_dir=output_dir,
                                                 strip_icc=strip_icc)))
        except Exception as exc:
            error = f"处理中断（{exc.__class__.__name__}）"
        finally:
            self.events.put(("done", (clean, strip_icc, error)))

    def poll(self):
        while True:
            try:
                kind, value = self.events.get_nowait()
            except Empty:
                self.root.after(60, self.poll)
                return
            if kind == "done":
                self.finish(*value)
                return
            index = str(len(self.results))
            self.results.append(value)
            self.table.insert("", "end", iid=index,
                              values=(value["input"], STATUS[value["status"]], value["output"] or "—"))
            if index == "0":
                self.table.selection_set(index)
            self.status.set(f"已处理 {len(self.results)} 张…")

    def finish(self, clean, strip_icc, error):
        self.busy = False
        for button in self.controls:
            button.configure(state="normal")
        if not self.results:
            self.status.set(error or "所选文件夹里没有可处理的 JPEG / PNG")
            return
        self.report = batch_report(self.results, clean=clean, strip_icc=strip_icc)
        self.save.configure(state="normal")
        failed = sum(item["status"] == "error" for item in self.results)
        self.status.set(error or f"已处理 {len(self.results)} 张，失败 {failed} 张")

    def export(self):
        if self.report is None:
            return
        path = filedialog.asksaveasfilename(parent=self.root, title="导出前后报告",
               defaultextension=".json", initialfile="screenshot.report.json",
               filetypes=[("JSON 报告", "*.json")], confirmoverwrite=False)
        if path:
            try:
                save_report(path, self.report)
            except OSError as exc:
                messagebox.showerror("报告未保存", f"请确认文件名未被占用且目录可写（{type(exc).__name__}）。",
                                     parent=self.root)
            else:
                self.status.set("已导出报告")

    def show_details(self, _event=None):
        selected = self.table.selection()
        if not selected:
            return
        result = self.results[int(selected[0])]
        lines = [f"{result['input']}　·　{STATUS[result['status']]}"]
        if result.get("error"):
            lines.append(result["error"])
        for title, key in (("原图", "before"), ("候选副本", "after")):
            image = result[key]
            if image is None:
                continue
            if key == "after" and result["output"]:
                title = "已保存副本"
            lines.append(f"\n{title}　{image['format']}　{image['width']} × {image['height']}　{image['bytes']:,} 字节")
            for block in image["blocks"]:
                hint = "　含 vivo 相关明文线索" if block["vivo_text_hint"] else ""
                lines.append(f"  {ACTIONS[block['action']]}　{block['marker']} · {block['kind']}　"
                             f"{block['byte_count']:,} 字节{hint}")
                if block.get("fields"):
                    lines.append("    字段　" + "、".join(block["fields"]))
            if not image["blocks"]:
                lines.append("  未发现附加块")
            if image["exif_fields_detected"]:
                lines.append("  EXIF 字段　" + "、".join(image["exif_fields_detected"]))
        verification = result["verification"]
        if verification:
            for key, label in (("decoded_input", "原图可解码"), ("decoded_output", "候选副本可解码"),
                               ("coded_image_identical", "编码图像数据一致"),
                               ("decoded_pixels_identical", "解码像素一致"),
                               ("removable_blocks_absent", "约定移除项复核")):
                lines.append(f"{label}　{'通过' if verification[key] else '未通过或未完成'}")
        lines.extend(result.get("notes", []))
        lines.extend(blocker for blocker in result.get("clean_blockers", []) if blocker != result.get("error"))
        self.set_details("\n".join(lines))

    def close(self):
        if self.busy:
            messagebox.showinfo("正在处理", "请等待当前批次写出后关闭窗口。", parent=self.root)
        else:
            self.root.destroy()


def run():
    root = tk.Tk()
    Window(root)
    root.mainloop()
