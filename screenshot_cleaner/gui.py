"""Small desktop front end for the same processing service used by the CLI."""

from queue import Empty, Queue
from pathlib import Path
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME
from .overview import inspection_overview
from .service import batch_report, inputs, process, save_report

STATUS = {"inspected": "已检测", "cleaned": "已清理", "copied": "副本已验证", "error": "未输出"}
ACTIONS = {"remove": "移除", "normalize": "规范化", "keep": "保留"}


class Window:
    def __init__(self, root):
        root.title(APP_NAME)
        logo = Path(__file__).resolve().parents[1] / "assets" / "jingtuxia.png"
        if logo.is_file():
            self.icon = tk.PhotoImage(master=root, file=str(logo))
            root.iconphoto(True, self.icon)
        root.geometry("920x660")
        root.minsize(640, 480)
        root.protocol("WM_DELETE_WINDOW", self.close)
        outer = ttk.Frame(root, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=APP_NAME, font=("Microsoft YaHei UI", 19, "bold")).pack(anchor="w")
        tabs = ttk.Notebook(outer)
        tabs.pack(fill="both", expand=True, pady=(10, 0))
        self.workflows = []
        for label, clean in (("检测", False), ("清理", True)):
            page = ttk.Frame(tabs, padding=12)
            tabs.add(page, text=label)
            self.workflows.append(Workflow(root, page, clean, self.processing))
        self.root = root

    def processing(self):
        return any(workflow.busy for workflow in self.workflows)

    def close(self):
        if self.processing():
            messagebox.showinfo("正在处理", "请等待当前批次处理完再关闭窗口。", parent=self.root)
        else:
            self.root.destroy()


class Workflow:
    def __init__(self, root, page, clean, processing):
        self.root = root
        self.clean = clean
        self.processing = processing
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

        instructions = ("选取 JPEG / PNG，验证通过后保存清理副本。" if clean else
                        "选取原图或已保存的副本，查看文件中能识别的信息。")
        ttk.Label(page, text=instructions).pack(anchor="w", pady=(0, 8))

        toolbar = ttk.Frame(page)
        toolbar.pack(fill="x")
        self.controls = []
        commands = [("选择图片", self.choose_files), ("选择文件夹", self.choose_folder)]
        if clean:
            commands.append(("输出位置", self.choose_output))
        commands.append(("清理并验证" if clean else "开始检测", self.start))
        for label, handler in commands:
            button = ttk.Button(toolbar, text=label, command=handler)
            button.pack(side="left", padx=(0, 6))
            self.controls.append(button)
        self.save = ttk.Button(toolbar, text="导出报告", command=self.export, state="disabled")
        self.save.pack(side="right")
        ttk.Label(page, textvariable=self.selection, wraplength=580).pack(anchor="w", pady=(8, 8))
        if clean:
            ttk.Label(page, textvariable=self.destination, wraplength=580).pack(anchor="w")
            icc = ttk.Checkbutton(page, text="同时移除 ICC 颜色配置（可能改变显示颜色）",
                                  variable=self.strip_icc)
            icc.pack(anchor="w", pady=(2, 8))
            self.controls.append(icc)

        panes = ttk.Panedwindow(page, orient="vertical")
        panes.pack(fill="both", expand=True)
        table_box = ttk.Frame(panes)
        columns = ("file", "state", "output") if clean else ("file", "state", "found")
        self.table = ttk.Treeview(table_box, columns=columns,
                                  show="headings", selectmode="browse", height=6)
        headings = [("file", "原图文件" if clean else "所选文件", 255), ("state", "结果", 120)]
        if clean:
            headings.append(("output", "副本文件", 255))
        else:
            headings.append(("found", "发现的信息", 270))
        for name, label, width in headings:
            self.table.heading(name, text=label)
            self.table.column(name, width=width, stretch=name != "state")
        self.table.bind("<<TreeviewSelect>>", self.show_details)
        self._scroll(table_box, self.table)
        panes.add(table_box, weight=1)

        result_panel = ttk.Frame(panes)
        details_box = result_panel
        if not clean:
            self.result_views = ttk.Notebook(result_panel)
            self.result_views.pack(fill="both", expand=True)
            overview_box = ttk.Frame(self.result_views)
            details_box = ttk.Frame(self.result_views)
            self.result_views.add(overview_box, text="概览")
            self.result_views.add(details_box, text="技术详情")
            self.overview = tk.Text(overview_box, height=14, wrap="word", state="disabled",
                                    font=("Microsoft YaHei UI", 11), padx=20, pady=12,
                                    background="#f5f7fa", foreground="#1b2a38", relief="flat")
            self.overview.tag_configure("facts", foreground="#4b5d70", spacing3=7)
            self.overview.tag_configure("counts", foreground="#4b5d70", spacing3=8)
            self.overview.tag_configure("section", font=("Microsoft YaHei UI", 11, "bold"),
                                        foreground="#243e57", background="#e6edf5", spacing1=11, spacing3=5)
            self.overview.tag_configure("label", font=("Microsoft YaHei UI", 11, "bold"),
                                        foreground="#243e57", lmargin1=10, lmargin2=10)
            for tone, color in (("clear", "#126246"), ("attention", "#854318"), ("error", "#9a2a2d")):
                self.overview.tag_configure(tone, foreground=color,
                                            font=("Microsoft YaHei UI", 15, "bold"), spacing3=5)
            self._scroll(overview_box, self.overview)
        self.details = tk.Text(details_box, height=12, wrap="word", state="disabled",
                               font=("Microsoft YaHei UI", 10), padx=10, pady=8)
        self._scroll(details_box, self.details)
        panes.add(result_panel, weight=3)
        self.reset_result_view("选择图片后开始检测。" if not clean else "选中一条结果查看详细信息。")
        ttk.Label(page, textvariable=self.status).pack(anchor="w", pady=(7, 0))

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

    def reset_result_view(self, text):
        self.set_details(text)
        if not self.clean:
            self.overview.configure(state="normal")
            self.overview.delete("1.0", "end")
            self.overview.insert("end", text)
            self.overview.configure(state="disabled")
            self.result_views.select(0)

    def show_overview(self, row):
        view = inspection_overview(row)
        text = self.overview
        text.configure(state="normal")
        text.delete("1.0", "end")
        text.insert("end", view["headline"] + "\n", view["tone"])
        if view["facts"]:
            text.insert("end", view["facts"] + "\n", "facts")
            text.insert("end", f"待清理 {view['pending']} 个文件块  ·  保留 {view['retained']} 个文件块\n", "counts")
        for notice in view["notices"]:
            text.insert("end", notice + "\n", "facts")
        for section in view["sections"]:
            text.insert("end", "  " + section["title"] + "\n", "section")
            for item in section["items"]:
                text.insert("end", item["label"] + "　", "label")
                text.insert("end", item["value"] + "\n")
        text.yview_moveto(0)
        text.configure(state="disabled")

    def choose_files(self):
        title = "选择要清理的原图" if self.clean else "选择要检测的图片"
        files = filedialog.askopenfilenames(parent=self.root, title=title,
                  filetypes=[("JPEG 和 PNG", "*.jpg *.jpeg *.png"), ("所有文件", "*")])
        if files:
            self.set_selection(files, f"已选 {len(files)} 个文件")

    def choose_folder(self):
        path = filedialog.askdirectory(parent=self.root, title="选择图片文件夹")
        if path:
            self.set_selection((path,), f"文件夹（仅第一层）　{path}")

    def set_selection(self, paths, label):
        self.paths = paths
        self.selection.set(label)
        self.results.clear()
        self.report = None
        self.table.delete(*self.table.get_children())
        self.reset_result_view("点击「清理并验证」。" if self.clean else "点击「开始检测」。")
        self.save.configure(state="disabled")
        self.status.set("就绪")

    def choose_output(self):
        path = filedialog.askdirectory(parent=self.root, title="选择副本输出位置")
        if path:
            self.output_dir = path
            self.destination.set(f"输出位置　{path}")

    def start(self):
        if self.processing():
            messagebox.showinfo("正在处理", "请等待当前批次处理完。", parent=self.root)
            return
        if not self.paths:
            messagebox.showinfo(APP_NAME, "请先选择图片或文件夹。", parent=self.root)
            return
        self.busy = True
        self.results.clear()
        self.report = None
        self.table.delete(*self.table.get_children())
        self.reset_result_view("")
        self.save.configure(state="disabled")
        for button in self.controls:
            button.configure(state="disabled")
        self.status.set("正在处理…")
        Thread(target=self.work, args=(self.paths, self.output_dir or None, self.clean,
                                      self.strip_icc.get()), daemon=True).start()
        self.root.after(60, self.poll)

    def work(self, paths, output_dir, clean, strip_icc):
        error = None
        try:
            for path in inputs(paths):
                self.events.put(("item", process(path, clean=clean, output_dir=output_dir,
                                                 strip_icc=strip_icc, local_details=True)))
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
            cells = (value["input"], STATUS[value["status"]])
            if self.clean:
                cells += (value["output"] or "—",)
            else:
                view = inspection_overview(value)
                state = {"error": "检测未完成", "clear": "无待清理项",
                         "attention": "暂不可清理" if value.get("clean_blockers") else
                         f"{view['pending']} 个待清理块"}[view["tone"]]
                cells = (value["input"], state, view["list_hint"] or "—")
            self.table.insert("", "end", iid=index, values=cells)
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
        if not self.clean:
            self.show_overview(result)
        lines = [f"{result['input']}　·　{STATUS[result['status']]}"]
        if result.get("error"):
            lines.append(result["error"])
        for title, key in ((("原图" if self.clean else "所选图片"), "before"), ("候选副本", "after")):
            image = result[key]
            if image is None:
                continue
            if key == "after" and result["output"]:
                title = "已保存副本"
            lines.append(f"\n{title}　{image['format']}　{image['width']} × {image['height']}　{image['bytes']:,} 字节")
            summary = image["metadata_summary"]
            lines.append(f"待移除或规范化 {summary['to_remove_or_normalize']} 项 · 保留 {summary['retained']} 项")
            for block in image["blocks"]:
                hint = "　含 vivo 相关明文线索" if block["vivo_text_hint"] else ""
                lines.append(f"  {ACTIONS[block['action']]}　{block['marker']} · {block['kind']}　"
                             f"{block['byte_count']:,} 字节 · 偏移 {block['offset']:,}{hint}")
                if block.get("fields"):
                    lines.append("    字段　" + "、".join(block["fields"]))
            if not image["blocks"]:
                lines.append("  未发现附加块")
            if image["exif_fields_detected"]:
                lines.append("  EXIF 字段　" + "、".join(image["exif_fields_detected"]))
            values = result.get("local_values", {}).get(key, [])
            if values:
                lines.append("  可读取的值（仅本机显示）")
                lines.extend(f"    {item['name']}　{item['value']}" for item in values)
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

def run():
    root = tk.Tk()
    Window(root)
    root.mainloop()
