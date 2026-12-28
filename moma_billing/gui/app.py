"""DEV-23 / DEV-24 GUI 主窗口：两个导入按钮 + 一个生成按钮与识别预览。"""
from __future__ import annotations

import csv
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path


def _ensure_tcl_library() -> None:
    """兼容嵌入式/虚拟环境 Python 的 Tcl/Tk 路径缺失问题。"""
    if os.environ.get("TCL_LIBRARY"):
        return
    for base in (sys.base_prefix, sys.prefix):
        lib = Path(base) / "lib"
        for tcl_dir in sorted(lib.glob("tcl*"), reverse=True):
            if (tcl_dir / "init.tcl").exists():
                os.environ["TCL_LIBRARY"] = str(tcl_dir)
                tk_dir = tcl_dir.parent / tcl_dir.name.replace("tcl", "tk", 1)
                if tk_dir.exists():
                    os.environ["TK_LIBRARY"] = str(tk_dir)
                return


_ensure_tcl_library()

if sys.platform == "win32":
    # Windows 高 DPI 缩放下避免界面被放大裁切
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import yaml

from moma_billing import __version__
from moma_billing.common.logging_utils import setup_logger
from moma_billing.config import load_config, load_models
from moma_billing.core.pipeline import PipelineResult, run
from moma_billing.gui.settings import ModelsDialog, SettingsDialog
from moma_billing.models import IssueLevel

logger = setup_logger()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"模型费用分摊工具 v{__version__}")
        # 按实际屏幕尺寸自适应初始窗口，避免低分辨率 / 高 DPI 下内容被裁切
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        win_w = min(980, max(680, int(sw * 0.92)))
        win_h = min(720, max(460, int(sh * 0.82)))
        self.geometry(f"{win_w}x{win_h}+{max(0, (sw - win_w) // 2)}+{max(0, (sh - win_h) // 3)}")
        self.minsize(640, 440)
        self.config = load_config()
        self.registry = load_models(self.config)
        self.models_file = Path(self.config["_models_file"])
        self.input_paths: list[Path] = []
        self.user_path: Path | None = None
        self.last_result: PipelineResult | None = None
        self.q: queue.Queue = queue.Queue()
        self._build()
        self.after(120, self._poll)

    def _build(self):
        # 顶部工具栏（固定）
        top = ttk.Frame(self, padding=(8, 6))
        top.pack(side="top", fill="x")
        ttk.Label(top, text="移动模型费用分摊", font=("Microsoft YaHei", 13, "bold")).pack(side="left")
        ttk.Button(top, text="口径设置", command=self._settings).pack(side="right", padx=4)
        ttk.Button(top, text="模型注册表", command=self._models).pack(side="right", padx=4)

        # 底部操作栏（固定，任何屏幕高度下都可见）
        f5 = ttk.Frame(self, padding=(8, 6))
        f5.pack(side="bottom", fill="x")
        self.btn_generate = ttk.Button(f5, text="生成分摊报表", command=self._generate, state="disabled")
        self.btn_generate.pack(side="left")
        self.btn_open = ttk.Button(f5, text="打开输出目录", command=self._open_output, state="disabled")
        self.btn_open.pack(side="left", padx=6)
        self.progress = ttk.Progressbar(f5, mode="indeterminate", length=100)
        self.progress.pack(side="left", padx=6)
        self.lbl_status = ttk.Label(f5, text="就绪：请先导入移动流水/账单与用户信息")
        self.lbl_status.pack(side="left", padx=6)

        # 中间主体：可垂直滚动，窗口高度不足时仍可完整访问所有分区
        outer = ttk.Frame(self)
        outer.pack(side="top", fill="both", expand=True)
        self._canvas = tk.Canvas(outer, highlightthickness=0, bd=0)
        vbar = ttk.Scrollbar(outer, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=vbar.set)
        vbar.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)
        body = ttk.Frame(self._canvas, padding=(4, 2))
        self._body_id = self._canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>", lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all")))
        self._canvas.bind("<Configure>", self._on_canvas_configure)
        self._canvas.bind("<MouseWheel>", self._on_wheel)
        self._canvas.bind("<Button-4>", self._on_wheel)
        self._canvas.bind("<Button-5>", self._on_wheel)

        # ① 移动数据导入
        f1 = ttk.LabelFrame(body, text="① 移动数据导入（流水 / 账单）", padding=6)
        f1.pack(fill="x", padx=4, pady=3)
        bar1 = ttk.Frame(f1)
        bar1.pack(fill="x")
        ttk.Button(bar1, text="导入移动流水/账单", command=self._import_inputs).pack(side="left")
        ttk.Button(bar1, text="清空导入", command=self._clear_inputs).pack(side="left", padx=6)
        self.lbl_input_count = ttk.Label(bar1, text="流水 0 份 / 账单 0 份")
        self.lbl_input_count.pack(side="left", padx=10)
        self.lst_inputs = tk.Listbox(f1, height=2)
        self.lst_inputs.pack(fill="x", pady=(4, 0))
        self.lst_inputs.bind("<Delete>", lambda e: self._remove_selected_input())

        # ② 用户信息导入
        f2 = ttk.LabelFrame(body, text="② 用户信息导入", padding=6)
        f2.pack(fill="x", padx=4, pady=3)
        bar2 = ttk.Frame(f2)
        bar2.pack(fill="x")
        ttk.Button(bar2, text="导入用户信息", command=self._import_user).pack(side="left")
        ttk.Button(bar2, text="清空导入", command=self._clear_user).pack(side="left", padx=6)
        self.lbl_user = ttk.Label(bar2, text="未导入用户信息包中间表")
        self.lbl_user.pack(side="left", padx=10)

        # ③ 识别预览
        f3 = ttk.LabelFrame(body, text="③ 识别预览（自动刷新）", padding=6)
        f3.pack(fill="x", padx=4, pady=3)
        self.lbl_preview1 = ttk.Label(f3, text="模型清单：—  |  账期：—")
        self.lbl_preview1.pack(anchor="w")
        self.lbl_preview2 = ttk.Label(f3, text="明细 0 行 | 部门分表 0 个 | 未分配 api_key：0 个 / ¥0.00")
        self.lbl_preview2.pack(anchor="w", pady=(2, 0))

        # ④ 告警与校验明细（带独立滚动条，高度不抢占其他分区）
        f4 = ttk.LabelFrame(body, text="④ 告警与校验明细", padding=6)
        f4.pack(fill="x", padx=4, pady=3)
        bar4 = ttk.Frame(f4)
        bar4.pack(fill="x")
        ttk.Button(bar4, text="导出告警清单", command=self._export_issues).pack(side="right")
        cols = ("级别", "代码", "说明", "来源文件", "Sheet", "行号", "api_key")
        tree_box = ttk.Frame(f4)
        tree_box.pack(fill="both", expand=True, pady=(4, 0))
        self.tree = ttk.Treeview(tree_box, columns=cols, show="headings", height=6)
        widths = (60, 110, 380, 220, 90, 45, 85)
        for c, w in zip(cols, widths):
            self.tree.heading(c, text=c)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "说明"))
        tree_bar = ttk.Scrollbar(tree_box, orient="vertical", command=self.tree.yview)
        tree_hbar = ttk.Scrollbar(tree_box, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=tree_bar.set, xscrollcommand=tree_hbar.set)
        tree_bar.pack(side="right", fill="y")
        tree_hbar.pack(side="bottom", fill="x")
        self.tree.pack(side="left", fill="both", expand=True)

    def _on_canvas_configure(self, event):
        self._canvas.itemconfigure(self._body_id, width=event.width)

    def _on_wheel(self, event):
        if getattr(event, "num", 0) == 4:
            self._canvas.yview_scroll(-1, "units")
        elif getattr(event, "num", 0) == 5:
            self._canvas.yview_scroll(1, "units")
        else:
            self._canvas.yview_scroll(-int(getattr(event, "delta", 0) / 120), "units")

    # ---- 导入动作 ----
    def _import_inputs(self):
        d = filedialog.askdirectory(title="选择移动流水/账单文件夹（可多次追加）")
        if d:
            paths = [Path(d)]
        else:
            names = filedialog.askopenfilenames(title="选择移动流水/账单 Excel（可多选）",
                                                filetypes=[("Excel 文件", "*.xlsx")])
            paths = [Path(x) for x in names]
        for p in paths:
            if p not in self.input_paths:
                self.input_paths.append(p)
                self.lst_inputs.insert("end", str(p))
        self._refresh_preview()

    def _remove_selected_input(self):
        for idx in reversed(self.lst_inputs.curselection()):
            self.lst_inputs.delete(idx)
            self.input_paths.pop(idx)
        self._refresh_preview()

    def _clear_inputs(self):
        self.input_paths.clear()
        self.lst_inputs.delete(0, "end")
        self._refresh_preview()

    def _import_user(self):
        name = filedialog.askopenfilename(title="选择用户信息包中间表",
                                          filetypes=[("Excel 文件", "*.xlsx")])
        if not name:
            return
        self.user_path = Path(name)
        self.lbl_user.config(text=f"{self.user_path.name}（读取中…）")
        self._refresh_preview()

    def _clear_user(self):
        self.user_path = None
        self.lbl_user.config(text="未导入用户信息包中间表")
        self._refresh_preview()

    # ---- 预览与生成 ----
    def _refresh_preview(self):
        self.btn_generate.config(state="disabled")
        self.lbl_status.config(text="正在解析与核对…")
        self.progress.start(10)

        def work():
            cfg = load_config()
            reg = load_models(cfg)
            return run(cfg, reg, list(self.input_paths),
                       [self.user_path] if self.user_path else [], write_outputs=False)

        threading.Thread(target=lambda: self.q.put(("preview", work())), daemon=True).start()

    def _generate(self):
        if not self.last_result or self.last_result.has_blocking_errors:
            messagebox.showwarning("无法生成", "请先解决阻断错误后再生成。")
            return
        s = self.last_result.summary
        sheets = ["用量明细", "汇总明细"] + s.departments + ["发财务", "发行政部"]
        label = f"{s.periods[0]}-{s.periods[-1]}" if len(s.periods) > 1 else (s.periods[0] if s.periods else "全部")
        out_dir = Path.cwd() / "output"
        skipped = sum(1 for i in self.last_result.issues if i.code == "XLSX_OPEN")
        info = (
            f"将生成 3 个工作簿到：{out_dir}\n\n"
            f"主工作簿 Sheet（{len(sheets)} 个）：{', '.join(sheets)}\n"
            f"未分配工作簿：用量明细 / 汇总明细 / 发财务 / 发行政部\n"
            f"校验报告：运行摘要 / 对账表 / 缺项表 / 告警明细 / 勾稽检查 / 部门Sheet映射\n\n"
            f"已分配 ¥{s.allocated_fee:.2f}（含公摊 ¥{s.public_fee:.2f}），"
            f"未分配 ¥{s.unallocated_fee:.2f}（不计入主结果）\n"
            + (f"注意：有 {skipped} 个无法打开的 .xlsx 文件已跳过，请确认不是有效流水/账单\n" if skipped else "")
            + "\n确认生成？"
        )
        if not messagebox.askyesno("生成前确认", info):
            return
        self.progress.start(10)
        self.btn_generate.config(state="disabled")
        self.lbl_status.config(text="生成中…")

        def work():
            cfg = load_config()
            reg = load_models(cfg)
            return run(cfg, reg, list(self.input_paths), [self.user_path], out_dir, True)

        threading.Thread(target=lambda: self.q.put(("generate", work())), daemon=True).start()

    def _poll(self):
        try:
            kind, result = self.q.get_nowait()
        except queue.Empty:
            self.after(120, self._poll)
            return
        self.progress.stop()
        self.last_result = result
        self._render(result, kind)
        self.after(120, self._poll)

    def _render(self, result: PipelineResult, kind: str):
        s = result.summary
        self.lbl_input_count.config(text=f"流水 {s.flow_files} 份 / 账单 {s.bill_files} 份")
        self.lbl_preview1.config(text=f"模型清单：{', '.join(s.models) or '—'}  |  账期：{', '.join(s.periods) or '—'}")
        self.lbl_preview2.config(
            text=f"明细 {s.flow_rows} 行 | 部门分表 {len(s.departments)} 个 | "
                 f"未分配 api_key：{s.unallocated_keys} 个 / ¥{s.unallocated_fee:.2f}"
        )
        if self.user_path:
            self.lbl_user.config(
                text=f"{self.user_path.name}（在职 {s.active_users} / 离职 {s.resigned_users} / "
                     f"公摊 {s.public_keys} 个 api_key）"
            )
        for item in self.tree.get_children():
            self.tree.delete(item)
        for issue in result.issues:
            d = issue.as_dict()
            self.tree.insert("", "end", values=[
                d["级别"], d["代码"], d["说明"], d["来源文件"], d["Sheet"], d["行号"], d["api_key"]
            ])
        errs = sum(1 for i in result.issues if i.level == IssueLevel.ERROR)
        warns = sum(1 for i in result.issues if i.level == IssueLevel.WARNING)

        if kind == "generate":
            if errs:
                self.lbl_status.config(text=f"生成失败：{errs} 项阻断错误")
                messagebox.showerror("生成失败", f"存在 {errs} 项阻断错误，请查看告警明细。")
            else:
                self.btn_open.config(state="normal")
                self.lbl_status.config(
                    text=f"已完成：主结果 / 未分配 / 校验报告已生成（{warns} 项警告）"
                )
                messagebox.showinfo(
                    "生成完成",
                    f"主结果：{result.output_paths.get('main')}\n"
                    f"未分配：{result.output_paths.get('unallocated')}\n"
                    f"校验报告：{result.output_paths.get('report')}\n\n警告 {warns} 项"
                )
            self.btn_generate.config(state="normal" if not errs else "disabled")
            return

        if not self.input_paths:
            self.lbl_status.config(text="就绪：请先导入移动流水/账单与用户信息")
        elif not self.user_path:
            self.lbl_status.config(text="请先导入用户信息包中间表")
        elif errs:
            self.lbl_status.config(text=f"存在 {errs} 项阻断错误，生成已禁用")
        else:
            self.btn_generate.config(state="normal")
            self.lbl_status.config(text=f"就绪：{warns} 项警告，可生成（警告将记入校验报告）")

    def _export_issues(self):
        if not self.last_result:
            return
        path = filedialog.asksaveasfilename(
            title="导出告警清单", defaultextension=".csv",
            initialfile="告警清单.csv", filetypes=[("CSV 文件", "*.csv")],
        )
        if not path:
            return
        cols = ["级别", "代码", "说明", "来源文件", "Sheet", "行号", "api_key"]
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for i in self.last_result.issues:
                w.writerow(i.as_dict())
        messagebox.showinfo("导出完成", path)

    def _open_output(self):
        d = Path.cwd() / "output"
        d.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(d))
        else:
            subprocess.Popen(["open", str(d)])

    def _settings(self):
        SettingsDialog(self, self.config)

    def _models(self):
        with open(self.models_file, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {"schema_version": 1, "models": []}
        dlg = ModelsDialog(self, self.config, data)
        self.wait_window(dlg)
        self.registry = load_models(self.config)


def main() -> int:
    app = App()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
