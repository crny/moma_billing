"""DEV-25 口径设置与模型注册表界面。"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Dict, List

import yaml

from moma_billing.config import ASSETS_DIR, default_config_dir, save_config, save_models


def _fit_screen(win, width: int, height: int) -> None:
    """按屏幕可用尺寸限制弹窗大小并居中，避免低分辨率下按钮被裁切。"""
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    w = min(width, max(480, int(sw * 0.92)))
    h = min(height, max(340, int(sh * 0.85)))
    win.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")


def _scrollable_frame(parent):
    """构造带垂直滚动条的容器，返回可放入控件的内部 Frame。"""
    canvas = tk.Canvas(parent, highlightthickness=0, bd=0)
    vbar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=vbar.set)
    vbar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    inner = ttk.Frame(canvas)
    wid = canvas.create_window((0, 0), window=inner, anchor="nw")
    inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda e: canvas.itemconfigure(wid, width=e.width))
    canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-int(e.delta / 120), "units"))
    return inner


def _scrollable_page(notebook, title: str):
    page = ttk.Frame(notebook)
    notebook.add(page, text=title)
    return _scrollable_frame(page)


class SettingsDialog(tk.Toplevel):
    def __init__(self, parent, config: Dict):
        super().__init__(parent)
        self.title("口径设置")
        _fit_screen(self, 560, 520)
        self.transient(parent)
        self.grab_set()
        self.config = config
        self.vars: Dict[str, tk.Variable] = {}
        self._build()

    def _add(self, frame, key: str, label: str, options=None, kind="str"):
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, width=26).pack(side="left")
        val = self.config.get(key, "")
        if options:
            var = tk.StringVar(value=str(val))
            ttk.Combobox(row, textvariable=var, values=options, state="readonly", width=28).pack(side="left")
        elif kind == "bool":
            var = tk.BooleanVar(value=bool(val))
            ttk.Checkbutton(row, variable=var).pack(side="left")
        else:
            var = tk.StringVar(value=str(val))
            ttk.Entry(row, textvariable=var, width=30).pack(side="left")
        self.vars[key] = var

    def _build(self):
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=6)
        p1 = _scrollable_page(nb, "业务口径")
        p2 = _scrollable_page(nb, "输出与对账")

        self._add(p1, "token_total_basis", "token总量口径", ["gross_input_plus_output", "net_input_plus_output"])
        self._add(p1, "month_format", "月份格式", ["YYYYMM", "YYYY-MM", "CN"])
        self._add(p1, "glm_no_time_slot_target", "无时段模型落位", ["night", "day"])
        self._add(p1, "head_fix_enabled", "修正 222 表头笔误", kind="bool")
        self._add(p1, "same_name_multi_department_split", "同名跨部门保护(Q-15)", kind="bool")
        self._add(p1, "missing_department_name", "部门为空账户归属", )
        self._add(p1, "public_department_name", "公摊部门名称")
        self._add(p1, "unallocated_department_name", "未分配部门标识")
        self._add(p1, "include_empty_department_sheets", "生成无流水部门空表", kind="bool")

        self._add(p2, "reconcile_threshold_pct", "对账差异告警阈值(%)")
        self._add(p2, "diff_suspend_department", "差额挂账部门(留空不调平)")
        self._add(p2, "multi_bill_conflict_strategy", "多账单冲突策略", ["accumulate", "replace_whole_file"])
        self._add(p2, "admin_model_order", "行政部模型列顺序", ["registry", "first_seen"])
        self._add(p2, "sheet_order", "部门 Sheet 顺序", ["first_seen", "sorted"])
        self._add(p2, "overwrite_existing", "允许覆盖同名输出", kind="bool")

        bar = ttk.Frame(self)
        bar.pack(side="bottom", fill="x", pady=6)
        ttk.Button(bar, text="打开配置目录", command=self._open_dir).pack(side="left", padx=10)
        ttk.Button(bar, text="恢复默认配置", command=self._reset).pack(side="left", padx=6)
        ttk.Button(bar, text="保存", command=self._save).pack(side="right", padx=10)
        ttk.Button(bar, text="取消", command=self.destroy).pack(side="right")

    def _open_dir(self):
        import os, subprocess
        d = default_config_dir()
        d.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(d))
        else:
            subprocess.Popen(["open" if os.name == "posix" else "xdg-open", str(d)])

    def _reset(self):
        if messagebox.askyesno("恢复默认", "将用户目录下的 config.yaml 恢复为默认模板，是否继续？"):
            cfg_file = default_config_dir() / "config.yaml"
            with open(ASSETS_DIR / "config.yaml", encoding="utf-8") as f:
                data = yaml.safe_load(f)
            save_config(data, cfg_file)
            messagebox.showinfo("完成", "已恢复默认配置，请重启程序使全部设置生效。")

    def _save(self):
        for key, var in self.vars.items():
            val = var.get()
            if isinstance(var, tk.BooleanVar):
                self.config[key] = bool(val)
            elif key in ("reconcile_threshold_pct",):
                try:
                    self.config[key] = float(val)
                except ValueError:
                    messagebox.showerror("输入错误", f"{key} 必须为数字")
                    return
            else:
                self.config[key] = val
        save_config(self.config)
        messagebox.showinfo("保存成功", "口径设置已保存，下次生成时生效。")
        self.destroy()


class ModelsDialog(tk.Toplevel):
    COLS = ("model_key", "display_name", "bill_spec", "order_id", "discount", "filename_keywords")

    def __init__(self, parent, config: Dict, models_data: Dict):
        super().__init__(parent)
        self.title("模型注册表")
        _fit_screen(self, 920, 420)
        self.transient(parent)
        self.grab_set()
        self.config = config
        self.models_data = models_data
        self._build()

    def _build(self):
        bar = ttk.Frame(self)
        bar.pack(side="top", fill="x", padx=8, pady=6)
        ttk.Button(bar, text="新增模型", command=self._add_row).pack(side="left", padx=4)
        ttk.Button(bar, text="删除选中", command=self._del_row).pack(side="left", padx=4)
        ttk.Button(bar, text="保存注册表", command=self._save).pack(side="right", padx=4)
        ttk.Button(bar, text="取消", command=self.destroy).pack(side="right")

        cols = self.COLS
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=10)
        widths = {"model_key": 200, "display_name": 200, "bill_spec": 220,
                  "order_id": 110, "discount": 70, "filename_keywords": 220}
        for c in cols:
            self.tree.heading(c, text=c)
            self.tree.column(c, width=widths[c], anchor="w")
        bar_tree = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar_tree.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=4)
        bar_tree.pack(side="right", fill="y", padx=(0, 8), pady=4)
        self.tree.bind("<Double-1>", self._edit_cell)

        for item in self.models_data.get("models", []):
            self.tree.insert("", "end", values=[
                item.get("model_key", ""), item.get("display_name", ""),
                item.get("bill_spec", ""), item.get("order_id", ""),
                item.get("discount", 1.0), ",".join(item.get("filename_keywords", [])),
            ])

    def _add_row(self):
        self.tree.insert("", "end", values=["", "", "", "", 1.0, ""])

    def _del_row(self):
        for sel in self.tree.selection():
            self.tree.delete(sel)

    def _edit_cell(self, event):
        item = self.tree.identify("item", event.x, event.y)
        col = self.tree.identify("column", event.x, event.y)
        if not item or col not in self.COLS:
            return
        idx = self.COLS.index(col)
        old = self.tree.item(item, "values")[idx]
        dlg = tk.Toplevel(self)
        dlg.title(f"编辑 {col}")
        dlg.geometry("360x100")
        dlg.transient(self)
        var = tk.StringVar(value=str(old))
        ttk.Entry(dlg, textvariable=var, width=44).pack(pady=18)
        def ok():
            vals = list(self.tree.item(item, "values"))
            vals[idx] = var.get()
            self.tree.item(item, values=vals)
            dlg.destroy()
        ttk.Button(dlg, text="确定", command=ok).pack()
        dlg.grab_set()

    def _save(self):
        existing = {m.get("model_key"): m for m in self.models_data.get("models", [])}
        models = []
        for item in self.tree.get_children():
            vals = list(self.tree.item(item, "values"))
            if not vals[0].strip():
                continue
            try:
                disc = float(vals[4] or 1.0)
            except ValueError:
                messagebox.showerror("输入错误", f"折扣系数必须为数字：{vals[4]}")
                return
            old = existing.get(vals[0].strip(), {})
            models.append({
                "model_key": vals[0].strip(),
                "display_name": (vals[1] or vals[0]).strip(),
                "bill_spec": vals[2].strip(),
                "order_id": vals[3].strip(),
                "discount": disc,
                "filename_keywords": [x.strip() for x in (vals[5] or "").split(",") if x.strip()],
                "pricing": old.get("pricing", {}),
                "header_keywords": old.get("header_keywords", []),
            })
        path = save_models(self.config, models)
        messagebox.showinfo("保存成功", f"模型注册表已保存：{path}\n下次运行时生效。")
        self.destroy()
