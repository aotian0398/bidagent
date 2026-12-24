# -*- coding: utf-8 -*-
"""Tkinter 桌面界面：配置 / 项目 / 对话 / 帮助。

线程约定：Tk 控件只在主线程访问；耗时操作放入 worker，通过 queue + after 回主线程。
"""
from __future__ import annotations

import io
import os

# 使用 tkwebui 的纯 Python 主题，避免额外一套原生 Tcl/Tk 运行时给打包带来兼容问题。
# 必须在导入 tkinter / tkwebui 之前设置。
os.environ.setdefault("TKWEBUI_NO_NATIVE", "1")

import tkwebui as ui  # 必须在 import tkinter 之前
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

import json
import queue
import sys
import threading
import time
import webbrowser
from typing import Any, Callable, Optional

from tkinter import simpledialog

from . import __version__ as core_version
from . import chartgen, docedit, editor_ai, service
from .agent import BidAgent, ProjectContext, context_summary
from .appconfig import (
    load_llm_config,
    load_project_config,
    llm_config_path,
    save_llm_config,
    save_project_config,
)
from .llm import (
    LLMConfig,
    OpenAICompatibleClient,
    format_custom_headers,
    normalize_custom_headers,
    normalize_session_id,
)
from .model_presets import (
    PROVIDER_CHOICES,
    infer_provider_id,
    provider_by_id,
    provider_image_models,
    provider_key_url,
    provider_models,
    provider_name,
)

BG = "#EEF3F8"
CARD = "#FFFFFF"
ACCENT = "#1F4E79"
TEXT = "#1F2937"
MUTED = "#6B7280"
BORDER = "#D7E1EC"


class PackageDialog(tk.Toplevel):
    """现代数据表版分标/包选择器：搜索、筛选、排序、分页，避免 800+ 行挤成一团。"""

    def __init__(self, parent, packages: list[dict[str, str]], on_select: Callable[[dict[str, str]], None]):
        super().__init__(parent)
        self.packages = packages
        self.on_select = on_select
        self.title("选择分标/包")
        self.geometry("1220x780")
        self.minsize(980, 600)
        self.configure(bg=ui.PALETTE["bg"])
        self.transient(parent)
        try:
            self.grab_set()
        except Exception:
            pass
        self._build()

    def _build(self):
        wrap = ttk.Frame(self, padding=(18, 14, 18, 12))
        wrap.pack(fill="both", expand=True)
        head = ttk.Frame(wrap)
        head.pack(fill="x", pady=(0, 10))
        font_family = getattr(self.master._root(), "_tkwebui_family", "Microsoft YaHei UI")
        ttk.Label(head, text="选择分标/包", style="Strong.TLabel", font=(font_family, 14, "bold")).pack(side="left")
        ttk.Label(head, text=f"共 {len(self.packages)} 个包", style="Muted.TLabel").pack(side="left", padx=(12, 0))
        ttk.Label(head, text="输入分标编号、分标名称或项目名称搜索；双击或选中后点确定。",
                  style="Muted.TLabel").pack(side="right")

        rows = [[p.get("spec", ""), p.get("project_name", ""), p.get("lot_name", ""), p.get("quote_method", "")]
                for p in self.packages]
        self.table = ui.DataTable(
            wrap,
            columns=[
                {"key": "spec", "text": "分标编号/包", "width": 250},
                {"key": "project", "text": "项目名称", "width": 600},
                {"key": "lot", "text": "分标名称", "width": 220},
                {"key": "quote", "text": "报价方式", "width": 90},
            ],
            rows=rows,
            page_size=15,
            height=14,
        )
        self.table.pack(fill="both", expand=True)
        self.table.tree.configure(selectmode="browse")
        self.table.tree.bind("<Double-1>", lambda _e: self._confirm())
        self.table.tree.bind("<Return>", lambda _e: self._confirm())
        try:
            ui.set_placeholder(self.table.search_entry, "搜索分标编号 / 分标名称 / 项目名称")
        except Exception:
            pass
        # 让项目名称列占满剩余宽度
        try:
            dpi = getattr(self.table, "dpi", 1.0)
            for key, width in (("spec", 250), ("project", 600), ("lot", 220), ("quote", 90)):
                self.table.tree.column(key, width=round(width * dpi), stretch=(key == "project"))
        except Exception:
            pass
        self.table.search_entry.focus_set()

        bottom = ttk.Frame(wrap)
        bottom.pack(fill="x", pady=(12, 0))
        ttk.Button(bottom, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(bottom, text="确定选择", style="Primary.TButton", command=self._confirm).pack(side="right", padx=8)

    def _confirm(self):
        rows = self.table.get_rows("selected")
        if not rows:
            messagebox.showinfo("提示", "请先选择一个包", parent=self)
            return
        spec = rows[0][0]
        pkg = next((p for p in self.packages if p.get("spec") == spec), None)
        if pkg:
            self.on_select(pkg)
        self.destroy()


class TextDialog(tk.Toplevel):
    """多行文本输入弹窗（插入表格/图表数据等）。"""

    def __init__(self, parent, title: str, prompt: str, initial: str = "", height: int = 10):
        super().__init__(parent)
        self.result: Optional[str] = None
        self.title(title)
        self.geometry("720x420")
        self.minsize(520, 300)
        self.transient(parent)
        try:
            self.grab_set()
        except Exception:
            pass
        wrap = ttk.Frame(self, padding=(16, 14, 16, 12))
        wrap.pack(fill="both", expand=True)
        ttk.Label(wrap, text=prompt, style="Muted.TLabel", wraplength=660, justify="left").pack(anchor="w")
        body = ttk.Frame(wrap)
        body.pack(fill="both", expand=True, pady=(8, 10))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.text = tk.Text(body, height=height, wrap="none", font=("Consolas", 10),
                            bg="#FFFFFF", fg=TEXT, relief="flat", highlightthickness=1,
                            highlightbackground=BORDER, padx=8, pady=6)
        self.text.grid(row=0, column=0, sticky="nsew")
        ysb = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        ysb.grid(row=0, column=1, sticky="ns")
        xsb = ttk.Scrollbar(body, orient="horizontal", command=self.text.xview)
        xsb.grid(row=1, column=0, sticky="ew")
        self.text.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        if initial:
            self.text.insert("1.0", initial)
        btns = ttk.Frame(wrap)
        btns.pack(fill="x")
        ttk.Button(btns, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="确定", style="Primary.TButton", command=self._ok).pack(side="right", padx=8)
        self.text.focus_set()

    def _ok(self):
        self.result = self.text.get("1.0", "end-1c")
        self.destroy()

    @classmethod
    def ask(cls, parent, title: str, prompt: str, initial: str = "", height: int = 10) -> Optional[str]:
        dlg = cls(parent, title, prompt, initial, height)
        parent.wait_window(dlg)
        return dlg.result


class BidAgentApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("BidAgent 标书助手")
        self.root.geometry("1200x880")
        self.root.minsize(1040, 760)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.queue: "queue.Queue[tuple[Callable, tuple]]" = queue.Queue()
        self.busy = False
        self.agent: Optional[BidAgent] = None
        self._agent_sig: Optional[tuple] = None
        self._package_dialog: Optional[PackageDialog] = None
        ui.apply_theme(self.root, accent=ACCENT, accent_hover="#2E6DA4")
        self.root.configure(bg=ui.PALETTE["bg"])
        self.ui_font = self._pick_font()

        self.llm_cfg: dict[str, Any] = load_llm_config()
        self.project_cfg: dict[str, str] = load_project_config()
        self.p_vars: dict[str, tk.StringVar] = {}
        self.llm_vars: dict[str, tk.Variable] = {}
        self.action_buttons: list[ttk.Widget] = []
        self._editor_model: Optional[docedit.EditorModel] = None
        self._editor_blocks: dict[int, docedit.EditorBlock] = {}
        self._editor_marks: dict[int, str] = {}
        self._editor_photos: list[Any] = []
        self._editor_next_id = 1
        self.editor_path_var = tk.StringVar(value="")

        self._build_header()
        self._build_notebook()
        self._apply_project(load_project_config())
        self._apply_llm(load_llm_config())
        self._refresh_context_labels()
        self.status_var = tk.StringVar(value="就绪")
        self._build_statusbar()
        self.root.after(100, self._poll_queue)
        self._set_busy(False)
        self.chat_input.focus_set()

    # ------------------------------------------------------------------
    # 基础
    # ------------------------------------------------------------------
    def _pick_font(self) -> str:
        try:
            fs = set(tkfont.families(self.root))
        except Exception:
            fs = set()
        for f in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "SimHei"):
            if f in fs:
                return f
        return "TkDefaultFont"

    def _build_header(self):
        h = ttk.Frame(self.root, padding=(20, 14, 20, 8))
        h.pack(fill="x")
        ttk.Label(h, text="BidAgent 标书助手", style="Strong.TLabel",
                  font=(self.ui_font, 18, "bold")).pack(side="left")
        ttk.Label(h, text=f"v{core_version}  ·  解析 · 生成 · 检查 · 资产库",
                  style="Muted.TLabel").pack(side="right")

    def _build_statusbar(self):
        bar = ttk.Frame(self.root, padding=(20, 4, 20, 8))
        bar.pack(fill="x")
        ttk.Label(bar, textvariable=self.status_var, style="Muted.TLabel").pack(side="left")
        ttk.Label(bar, text="本地处理 · 仅对话时调用已配置模型", style="Muted.TLabel").pack(side="right")

    def _build_notebook(self):
        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=(12, 12), pady=(0, 4))
        self.tab_project = ttk.Frame(self.nb, padding=(16, 12))
        self.tab_editor = ttk.Frame(self.nb, padding=(16, 12))
        self.tab_chat = ttk.Frame(self.nb, padding=(16, 12))
        self.tab_config = ttk.Frame(self.nb, padding=(16, 12))
        self.tab_help = ttk.Frame(self.nb, padding=(16, 12))
        self.nb.add(self.tab_project, text="项目")
        self.nb.add(self.tab_editor, text="标书预览")
        self.nb.add(self.tab_chat, text="对话")
        self.nb.add(self.tab_config, text="大模型配置")
        self.nb.add(self.tab_help, text="帮助")
        self._build_project_tab()
        self._build_editor_tab()
        self._build_chat_tab()
        self._build_config_tab()
        self._build_help_tab()

    # ------------------------------------------------------------------
    # 项目页
    # ------------------------------------------------------------------
    def _build_project_tab(self):
        t = self.tab_project
        t.columnconfigure(0, weight=1)
        t.rowconfigure(6, weight=1)
        self.project_hint_var = tk.StringVar(value="请选择采购文件和分标/包。")
        ttk.Label(t, textvariable=self.project_hint_var, style="Muted.TLabel", wraplength=1100).grid(
            row=0, column=0, sticky="w", pady=(0, 8))

        pf = ttk.LabelFrame(t, text="1. 采购文件", padding=(10, 8))
        pf.grid(row=1, column=0, sticky="ew", pady=4)
        pf.columnconfigure(1, weight=1)
        self._file_row(pf, 0, "采购文件", "procurement", "open",
                       [("Word 文档", "*.docx"), ("所有文件", "*.*")])
        self._file_row(pf, 1, "采购公告", "announcement", "open",
                       [("Word 文档", "*.docx"), ("所有文件", "*.*")])
        self._file_row(pf, 2, "技术规范书（可选）", "tech_spec", "open",
                       [("Word 文档", "*.docx *.doc"), ("所有文件", "*.*")])
        ttk.Label(pf, text="分标/包").grid(row=3, column=0, sticky="w", padx=(0, 8), pady=3)
        pkg_entry = ttk.Entry(pf, textvariable=self.p_vars.setdefault("package", tk.StringVar()))
        pkg_entry.grid(row=3, column=1, sticky="ew", pady=3)
        btn_pkg = ttk.Button(pf, text="读取并选择分标/包…", command=self._action_load_packages)
        btn_pkg.grid(row=3, column=2, padx=(8, 0), pady=3)
        self.action_buttons.append(btn_pkg)
        self.pkg_info_var = tk.StringVar(value="（格式：分标编号/包号；可点右侧按钮从采购文件读取）")
        ttk.Label(pf, textvariable=self.pkg_info_var, style="Muted.TLabel", wraplength=1000).grid(
            row=4, column=1, columnspan=2, sticky="w", pady=(0, 2))

        bf = ttk.LabelFrame(t, text="2. 投标文件", padding=(10, 8))
        bf.grid(row=2, column=0, sticky="ew", pady=4)
        bf.columnconfigure(1, weight=1)
        self._file_row(bf, 0, "商务文件", "biz", "open",
                       [("Word 文档", "*.docx"), ("所有文件", "*.*")])
        self._file_row(bf, 1, "技术文件", "tech", "open",
                       [("Word 文档", "*.docx"), ("所有文件", "*.*")])

        af = ttk.LabelFrame(t, text="3. 资产库与输出", padding=(10, 8))
        af.grid(row=3, column=0, sticky="ew", pady=4)
        af.columnconfigure(1, weight=1)
        self._file_row(af, 0, "资产库 DB", "asset_db", "open",
                       [("SQLite 数据库", "*.db"), ("所有文件", "*.*")])
        self._file_row(af, 1, "资产库 Excel", "asset_excel", "open",
                       [("Excel 工作簿", "*.xlsx"), ("所有文件", "*.*")])
        self._file_row(af, 2, "资产目录（图片）", "asset_root", "dir")
        self._file_row(af, 3, "输出根目录", "out_root", "dir")
        ttk.Label(af, text="输出目录留空时，自动生成在采购文件同目录下的 bid-agent-out/ 中。",
                  style="Muted.TLabel").grid(row=4, column=1, sticky="w", pady=(0, 2))

        btns = ttk.Frame(t)
        btns.grid(row=4, column=0, sticky="ew", pady=(10, 4))
        specs = [
            ("解析采购文件", self._action_parse, "Primary.TButton"),
            ("检查标书", self._action_check, None),
            ("生成商务文件", self._action_fill, None),
            ("生成技术文件", self._action_fill_technical, None),
            ("审计资产库", self._action_audit, None),
            ("导入资产 Excel", self._action_import_assets, None),
            ("打开标书编辑器", self._action_open_editor, None),
            ("打开输出目录", self._action_open_output, None),
        ]
        for i, (text, cmd, style) in enumerate(specs):
            b = ttk.Button(btns, text=text, command=cmd, style=style or "TButton")
            b.grid(row=0, column=i, padx=(0, 8), sticky="w")
            self.action_buttons.append(b)

        ttk.Label(t, text="运行日志", style="Muted.TLabel").grid(row=5, column=0, sticky="w", pady=(8, 2))
        log_frame = ttk.Frame(t)
        log_frame.grid(row=6, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, height=8, wrap="word", font=(self.ui_font, 9),
                                bg="#FFFFFF", fg=TEXT, relief="flat", highlightthickness=1,
                                highlightbackground=BORDER, insertbackground=TEXT, padx=8, pady=6)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=sb.set, state="disabled")

    # ------------------------------------------------------------------
    # 标书预览/编辑页
    # ------------------------------------------------------------------
    def _build_editor_tab(self):
        t = self.tab_editor
        t.columnconfigure(0, weight=1)
        t.rowconfigure(2, weight=1)

        top = ttk.Frame(t)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="标书文件").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(top, textvariable=self.editor_path_var).grid(row=0, column=1, sticky="ew")
        b = ttk.Button(top, text="选择…", command=self._editor_browse)
        b.grid(row=0, column=2, padx=(8, 0))
        self.action_buttons.append(b)
        b = ttk.Button(top, text="读取/刷新", command=self._editor_load)
        b.grid(row=0, column=3, padx=(6, 0))
        self.action_buttons.append(b)
        b = ttk.Button(top, text="导出 Word", style="Primary.TButton", command=self._editor_export)
        b.grid(row=0, column=4, padx=(6, 0))
        self.action_buttons.append(b)

        bar = ttk.Frame(t)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        for text, cmd in (
            ("插入图片", self._editor_insert_image_file),
            ("插入图表", self._editor_insert_chart),
            ("插入表格", self._editor_insert_table),
            ("刷新目录", self._editor_refresh_toc),
        ):
            bb = ttk.Button(bar, text=text, command=cmd)
            bb.pack(side="left", padx=(0, 6))
            self.action_buttons.append(bb)
        ttk.Label(bar, text="左侧目录可点击导航；右侧文字可直接修改。",
                  style="Muted.TLabel").pack(side="left", padx=(8, 0))

        paned = ttk.PanedWindow(t, orient="horizontal")
        paned.grid(row=2, column=0, sticky="nsew")
        left = ttk.Frame(paned, padding=(0, 0, 8, 0))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        ttk.Label(left, text="标书目录", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        tree_wrap = ttk.Frame(left)
        tree_wrap.grid(row=1, column=0, sticky="nsew")
        tree_wrap.columnconfigure(0, weight=1)
        tree_wrap.rowconfigure(0, weight=1)
        self.editor_tree = ttk.Treeview(tree_wrap, show="tree", selectmode="browse")
        self.editor_tree.grid(row=0, column=0, sticky="nsew")
        tsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.editor_tree.yview)
        tsb.grid(row=0, column=1, sticky="ns")
        self.editor_tree.configure(yscrollcommand=tsb.set)
        self.editor_tree.column("#0", width=240, stretch=True)
        self.editor_tree.bind("<<TreeviewSelect>>", self._on_editor_tree_select)
        paned.add(left, weight=1)

        right = ttk.Frame(paned)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        self.editor_text = tk.Text(right, wrap="word", undo=True, font=(self.ui_font, 10),
                                   bg="#FFFFFF", fg=TEXT, relief="flat", highlightthickness=1,
                                   highlightbackground=BORDER, padx=14, pady=12, insertbackground=TEXT)
        self.editor_text.grid(row=0, column=0, sticky="nsew")
        esb = ttk.Scrollbar(right, orient="vertical", command=self.editor_text.yview)
        esb.grid(row=0, column=1, sticky="ns")
        self.editor_text.configure(yscrollcommand=esb.set)
        for lvl, size in ((1, 16), (2, 14), (3, 12), (4, 11), (5, 11), (6, 11)):
            self.editor_text.tag_configure(f"eh{lvl}", font=(self.ui_font, size, "bold"),
                                           foreground=ACCENT, spacing1=8, spacing3=3)
            self.editor_text.tag_raise(f"eh{lvl}")
        self.editor_text.tag_configure("epara", font=(self.ui_font, 10))
        self.editor_text.tag_configure("etable", font=(self.ui_font, 9), background="#F7F9FC")
        paned.add(right, weight=4)

        ai = ttk.LabelFrame(t, text="AI 修改（先选中文字；输入要求后点操作）", padding=(10, 8))
        ai.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ai.columnconfigure(0, weight=1)
        self.editor_ai_instruction_var = tk.StringVar(value="")
        ttk.Entry(ai, textvariable=self.editor_ai_instruction_var).grid(row=0, column=0, columnspan=7, sticky="ew", pady=(0, 6))
        for i, (label, mode) in enumerate((
            ("扩写", "expand"), ("缩写", "shorten"), ("改写", "rewrite"), ("优化", "optimize"),
            ("文字生图", "text_to_image"), ("文字成表", "text_to_table"),
        )):
            bb = ttk.Button(ai, text=label, command=lambda m=mode: self._editor_ai_action(m))
            bb.grid(row=1, column=i, padx=(0, 6), sticky="w")
            self.action_buttons.append(bb)
        self.editor_status_var = tk.StringVar(value="选择商务/技术文件生成结果或任意 Word 文件后点击“读取/刷新”。")
        ttk.Label(t, textvariable=self.editor_status_var, style="Muted.TLabel").grid(row=4, column=0, sticky="w", pady=(6, 0))

    def _set_editor_path(self, path: Optional[str]):
        if hasattr(self, "editor_path_var") and path:
            self.editor_path_var.set(path)

    def _editor_browse(self):
        p = filedialog.askopenfilename(parent=self.root, title="选择要预览/编辑的 Word",
                                       filetypes=[("Word 文档", "*.docx"), ("所有文件", "*.*")])
        if p:
            self.editor_path_var.set(p)

    def _editor_load(self):
        path = self.editor_path_var.get().strip()
        if not path or not os.path.isfile(path):
            messagebox.showinfo("缺少文件", "请选择已存在的 .docx 文件。", parent=self.root)
            return
        self._editor_load_path(path)

    def _editor_load_path(self, path: str):
        self._run_async("正在读取标书并提取目录/图片…",
                        lambda: docedit.load_document(path), on_done=self._render_editor)

    def _editor_make_photo(self, img: docedit.ImageData):
        try:
            from PIL import Image as PILImage, ImageTk
            im = PILImage.open(io.BytesIO(img.data)).convert("RGB")
            im.thumbnail((620, 760))
            photo = ImageTk.PhotoImage(im)
            self._editor_photos.append(photo)
            return photo
        except Exception:
            return None

    def _editor_insert_images(self, block: docedit.EditorBlock, tag: str):
        text = self.editor_text
        for i, img in enumerate(block.images):
            photo = self._editor_make_photo(img)
            if photo is None:
                continue
            start = text.index("end-1c")
            text.image_create("end-1c", image=photo, padx=4, pady=4)
            end = text.index(f"{start}+1c")
            text.tag_add(tag, start, end)
            text.tag_add(f"img{block.id}_{i}", start, end)

    def _render_editor(self, model: docedit.EditorModel):
        self._editor_model = model
        self._editor_blocks = {b.id: b for b in model.blocks}
        self._editor_next_id = max((b.id for b in model.blocks), default=0) + 1
        self._editor_marks = {}
        self._editor_photos = []
        text = self.editor_text
        text.delete("1.0", "end")
        self.editor_tree.delete(*self.editor_tree.get_children())
        for block in model.blocks:
            tag = f"blk{block.id}"
            style_tag = self._editor_style_tag(block)
            mark = f"blkmark{block.id}"
            text.mark_set(mark, text.index("end-1c"))
            text.mark_gravity(mark, "left")
            self._editor_marks[block.id] = mark
            if block.kind == "table":
                content = "\n".join("\t".join(r) for r in block.rows) + "\n" if block.rows else "\n"
                text.insert("end-1c", content, tag, "etable")
            else:
                if block.text:
                    text.insert("end-1c", block.text, tag, style_tag)
                self._editor_insert_images(block, tag)
                text.insert("end-1c", "\n", tag)
        text.edit_reset()
        text.mark_set("insert", "1.0")
        text.see("1.0")
        self._editor_build_tree()
        self.editor_status_var.set(f"已读取：{len(model.blocks)} 个内容块，{sum(1 for b in model.blocks if b.kind == 'heading')} 个目录项。")

    def _editor_style_tag(self, block: docedit.EditorBlock) -> str:
        if block.kind == "heading":
            return f"eh{min(6, max(1, block.level))}"
        if block.kind == "table" or block.orig_kind == "table":
            return "etable"
        return "epara"

    @staticmethod
    def _idx_key(idx: str) -> tuple[int, int]:
        try:
            a, b = str(idx).split(".")
            return int(a), int(b)
        except Exception:
            return 0, 0

    def _editor_ordered_blocks(self) -> list[tuple[int, str, str]]:
        out = []
        marks = set(self.editor_text.mark_names())
        for bid, block in self._editor_blocks.items():
            ranges = self.editor_text.tag_ranges(f"blk{bid}")
            if ranges:
                start, end = str(ranges[0]), str(ranges[1])
            else:
                mark = self._editor_marks.get(bid)
                if mark and mark in marks:
                    start = end = self.editor_text.index(mark)
                elif block.orig_index is not None:
                    continue
                else:
                    continue
            out.append((bid, start, end))
        out.sort(key=lambda x: self._idx_key(x[1]))
        return out

    def _editor_block_current_text(self, block_id: int) -> str:
        ranges = self.editor_text.tag_ranges(f"blk{block_id}")
        if not ranges:
            return ""
        s = self.editor_text.get(str(ranges[0]), str(ranges[1]))
        if s.endswith("\n"):
            s = s[:-1]
        return s

    def _editor_build_tree(self):
        self.editor_tree.delete(*self.editor_tree.get_children())
        stack: list[tuple[int, str]] = []
        for bid, _start, _end in self._editor_ordered_blocks():
            block = self._editor_blocks.get(bid)
            if not block or block.kind != "heading":
                continue
            level = max(1, int(block.level or 1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1] if stack else ""
            iid = f"h{bid}"
            title = self._editor_block_current_text(bid).replace("\n", " ").strip() or "（空标题）"
            self.editor_tree.insert(parent, "end", iid=iid, text=title[:120], open=True)
            stack.append((level, iid))

    def _editor_refresh_toc(self):
        if not self._editor_model:
            return
        self._editor_build_tree()
        self.editor_status_var.set("目录已按当前标题刷新。")

    def _on_editor_tree_select(self, _event=None):
        sel = self.editor_tree.selection()
        if not sel:
            return
        try:
            bid = int(str(sel[0])[1:])
        except Exception:
            return
        mark = self._editor_marks.get(bid)
        if not mark:
            return
        self.editor_text.tag_remove("sel", "1.0", "end")
        self.editor_text.mark_set("insert", mark)
        self.editor_text.see(mark)
        self.editor_text.focus_set()

    def _editor_block_at(self, index: str) -> Optional[int]:
        for tag in self.editor_text.tag_names(index):
            if tag.startswith("blk"):
                try:
                    bid = int(tag[3:])
                except ValueError:
                    continue
                if bid in self._editor_blocks:
                    return bid
        return None

    def _editor_current_block(self) -> Optional[int]:
        bid = self._editor_block_at(self.editor_text.index("insert"))
        if bid is not None:
            return bid
        ordered = self._editor_ordered_blocks()
        return ordered[-1][0] if ordered else None

    def _editor_selection_info(self) -> Optional[dict[str, Any]]:
        ranges = self.editor_text.tag_ranges("sel")
        if not ranges:
            return None
        start, end = str(ranges[0]), str(ranges[1])
        if self.editor_text.compare(start, ">=", end):
            return None
        b1 = self._editor_block_at(start)
        b2 = self._editor_block_at(self.editor_text.index(f"{end}-1c"))
        if b1 is None or b1 != b2:
            raise ValueError("请只选择同一段正文内的文字；不要跨段落、标题或表格选择。")
        return {"start": start, "end": end, "block_id": b1,
                "text": self.editor_text.get(start, end)}

    def _editor_replace_selection(self, info: dict[str, Any], new_text: str):
        block = self._editor_blocks.get(info["block_id"])
        if not block:
            return
        start, end = info["start"], info["end"]
        self.editor_text.delete(start, end)
        self.editor_text.insert(start, new_text)
        new_end = self.editor_text.index(f"{start}+{len(new_text)}c")
        tag = f"blk{block.id}"
        self.editor_text.tag_add(tag, start, new_end)
        self.editor_text.tag_add(self._editor_style_tag(block), start, new_end)
        self.editor_text.tag_remove("sel", "1.0", "end")
        self.editor_text.tag_add("sel", start, new_end)
        if block.kind == "heading":
            iid = f"h{block.id}"
            if self.editor_tree.exists(iid):
                self.editor_tree.item(iid, text=self.editor_text.get(start, new_end).replace("\n", " ")[:120])

    def _editor_insert_block_after(self, after_id: Optional[int], kind: str, *,
                                   text: str = "", rows: list[list[str]] | None = None,
                                   images: list[docedit.ImageData] | None = None, level: int = 0) -> Optional[int]:
        if not self._editor_blocks:
            messagebox.showinfo("提示", "请先读取一份 Word 标书。", parent=self.root)
            return None
        if after_id is None:
            after_id = self._editor_current_block()
        if after_id is None:
            return None
        ranges = self.editor_text.tag_ranges(f"blk{after_id}")
        insert_at = str(ranges[1]) if ranges else self.editor_text.index("end-1c")
        new_id = self._editor_next_id
        self._editor_next_id += 1
        tag = f"blk{new_id}"
        block = docedit.EditorBlock(id=new_id, kind=kind, level=level, text=text,
                                    rows=rows or [], images=images or [])
        self._editor_blocks[new_id] = block
        w = self.editor_text
        start = w.index(insert_at)
        cur = start
        if kind == "table":
            content = ("\n".join("\t".join(str(c) for c in r) for r in (rows or [])) + "\n") if rows else "\n"
            w.insert(cur, content, tag, "etable")
            cur = w.index(f"{start}+{len(content)}c")
        elif kind == "image":
            for i, img in enumerate(images or []):
                photo = self._editor_make_photo(img)
                if photo is None:
                    continue
                w.image_create(cur, image=photo, padx=4, pady=4)
                nxt = w.index(f"{cur}+1c")
                w.tag_add(tag, cur, nxt)
                w.tag_add(f"img{new_id}_{i}", cur, nxt)
                cur = nxt
            w.insert(cur, "\n", tag)
            cur = w.index(f"{cur}+1c")
        else:
            style_tag = self._editor_style_tag(block)
            if text:
                w.insert(cur, text, tag, style_tag)
                cur = w.index(f"{cur}+{len(text)}c")
            w.insert(cur, "\n", tag)
            cur = w.index(f"{cur}+1c")
        w.tag_add(tag, start, cur)
        mark = f"blkmark{new_id}"
        w.mark_set(mark, start)
        w.mark_gravity(mark, "left")
        self._editor_marks[new_id] = mark
        w.mark_set("insert", cur)
        if kind == "heading":
            self._editor_build_tree()
        return new_id

    def _editor_image_data(self, data: bytes, ext: str = ".png") -> docedit.ImageData:
        if not data:
            raise ValueError("图片为空")
        try:
            from PIL import Image as PILImage
            with PILImage.open(io.BytesIO(data)) as im:
                w, h = im.size
                if w <= 0 or h <= 0:
                    raise ValueError("图片尺寸无效")
                width_cm = min(14.0, w / 96.0 * 2.54)
                height_cm = width_cm * h / w
                if height_cm > 19.0:
                    height_cm = 19.0
                    width_cm = height_cm * w / h
        except Exception as e:
            raise ValueError(f"图片无法读取：{e}")
        return docedit.ImageData(data, ext, width_cm, height_cm, w, h)

    def _editor_insert_image_bytes(self, data: bytes, ext: str = ".png", after_id: Optional[int] = None,
                                   status: str = "") -> None:
        try:
            img = self._editor_image_data(data, ext)
        except Exception as e:
            messagebox.showerror("图片无效", str(e), parent=self.root)
            return
        new_id = self._editor_insert_block_after(after_id, "image", images=[img])
        if new_id is not None and status:
            self.editor_status_var.set(status)

    def _editor_insert_image_file(self):
        p = filedialog.askopenfilename(parent=self.root, title="选择要插入的图片",
                                       filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp *.gif"), ("所有文件", "*.*")])
        if not p:
            return
        try:
            with open(p, "rb") as f:
                data = f.read()
            self._editor_insert_image_bytes(data, os.path.splitext(p)[1].lower(),
                                            status=f"已插入图片：{os.path.basename(p)}")
        except Exception as e:
            messagebox.showerror("插入失败", str(e), parent=self.root)

    def _editor_parse_table_text(self, raw: str) -> list[list[str]]:
        rows = []
        for ln in (raw or "").splitlines():
            if not ln.strip():
                continue
            if "\t" in ln:
                cells = ln.split("\t")
            elif "|" in ln:
                cells = ln.strip().strip("|").split("|")
            else:
                cells = ln.split(",")
            rows.append([c.strip() for c in cells])
        return rows

    def _editor_insert_table(self):
        raw = TextDialog.ask(self.root, "插入表格",
                             "每行一行，列用 Tab 或 | 分隔；第一行作为表头。例如：\n"
                             "序号\t采购要求\t响应情况\n1\t...\t...",
                             "列1\t列2\n内容1\t内容2", height=9)
        if raw is None:
            return
        rows = self._editor_parse_table_text(raw)
        if not rows:
            messagebox.showinfo("提示", "没有可插入的表格内容。", parent=self.root)
            return
        if self._editor_insert_block_after(None, "table", rows=rows) is not None:
            self.editor_status_var.set(f"已插入表格（{len(rows)} 行）。")

    def _editor_insert_chart(self):
        if not self._editor_model:
            messagebox.showinfo("提示", "请先读取一份 Word 标书。", parent=self.root)
            return
        chart_type = simpledialog.askstring("插入图表", "图表类型：柱状图 / 折线图 / 饼图",
                                            initialvalue="柱状图", parent=self.root)
        if not chart_type:
            return
        title = simpledialog.askstring("插入图表", "图表标题（可留空）", initialvalue="", parent=self.root)
        if title is None:
            return
        raw = TextDialog.ask(self.root, "插入图表",
                             "每行一个数据项：标签,数值（也支持 Tab 分隔）。例如：\n项目一,10\n项目二,20",
                             "项目一,10\n项目二,20", height=8)
        if raw is None:
            return
        try:
            labels, vals = chartgen.parse_series(raw)
            png = chartgen.chart_image(chart_type, labels, vals, title or "")
            self._editor_insert_image_bytes(png, ".png", status="已插入本地生成的图表。")
        except Exception as e:
            messagebox.showerror("图表生成失败", str(e), parent=self.root)

    def _editor_ai_client(self) -> Optional[OpenAICompatibleClient]:
        cfg = self.llm_cfg
        if not str(cfg.get("base_url", "")).strip() or not str(cfg.get("model", "")).strip():
            return None
        llm = LLMConfig(
            base_url=str(cfg.get("base_url", "")).strip(),
            api_key=str(cfg.get("api_key", "")),
            model=str(cfg.get("model", "")).strip(),
            image_model=str(cfg.get("image_model", "")).strip(),
            temperature=float(cfg.get("temperature", 0.2)),
            max_tokens=int(cfg.get("max_tokens", 4096)),
            use_tools=False,
            session_id=str(cfg.get("session_id", "")),
            custom_headers=normalize_custom_headers(cfg.get("custom_headers") or {}),
        )
        return OpenAICompatibleClient(llm)

    def _editor_ai_action(self, mode: str):
        if not self._editor_model:
            messagebox.showinfo("提示", "请先在“标书预览”页读取一份 Word 标书。", parent=self.root)
            return
        requirement = self.editor_ai_instruction_var.get().strip()
        try:
            sel = self._editor_selection_info()
        except ValueError as e:
            messagebox.showinfo("选择有误", str(e), parent=self.root)
            return
        if mode == "text_to_image":
            block_id = sel["block_id"] if sel else self._editor_current_block()
            if block_id is None:
                messagebox.showinfo("提示", "请先读取标书，并把光标放到要插入图片的位置。", parent=self.root)
                return
            source = sel["text"] if sel else ""
            if not source and not requirement:
                messagebox.showinfo("提示", "请先选中文字，或在下方输入生图要求。", parent=self.root)
                return
            prompt = editor_ai.build_image_prompt(source, requirement)
            cfg = dict(self.llm_cfg)

            def work():
                try:
                    data = editor_ai.generate_image_bytes(cfg, prompt)
                    from PIL import Image as PILImage
                    with PILImage.open(io.BytesIO(data)) as im:
                        im.verify()
                    return data, "llm"
                except Exception:
                    fallback = chartgen.text_card_image(source or requirement or prompt)
                    return fallback, "local"

            self._run_async("正在根据文字生成图片…", work,
                            on_done=lambda res: self._editor_apply_ai_image(sel, block_id, res))
            return

        if not sel:
            messagebox.showinfo("提示", "请先选中要处理的文字。", parent=self.root)
            return
        client = self._editor_ai_client()
        if client is None:
            messagebox.showinfo("缺少模型", "请先在“大模型配置”页填写 Base URL 和模型名称。", parent=self.root)
            return
        if mode == "text_to_table":
            self._run_async("正在把选中文字整理成表格…",
                            lambda: editor_ai.text_to_table(client, sel["text"], requirement),
                            on_done=lambda res: self._editor_apply_ai_table(sel, res))
        else:
            label = editor_ai.MODE_LABELS.get(mode, "修改")
            self._run_async(f"正在{label}选中文字…",
                            lambda: editor_ai.transform_text(client, mode, sel["text"], requirement),
                            on_done=lambda new_text: self._editor_apply_ai_text(sel, new_text))

    def _editor_apply_ai_text(self, sel: dict[str, Any], new_text: str):
        try:
            self._editor_replace_selection(sel, new_text)
            self.editor_status_var.set("已用模型结果覆盖选中的原文。")
            self._log("标书编辑器：AI 文本修改已覆盖原文。")
        except Exception as e:
            messagebox.showerror("替换失败", str(e), parent=self.root)

    def _editor_apply_ai_table(self, sel: dict[str, Any], res: tuple[list[str], list[list[str]]]):
        headers, rows = res
        if self._editor_insert_block_after(sel["block_id"], "table", rows=[headers] + rows) is None:
            return
        try:
            self.editor_text.delete(sel["start"], sel["end"])
        except Exception:
            pass
        self.editor_status_var.set(f"已将选中文字转换为表格（{len(rows)} 行），并覆盖原文部分。")
        self._log("标书编辑器：文字成表完成。")

    def _editor_apply_ai_image(self, sel: Optional[dict[str, Any]], block_id: int,
                               res: tuple[bytes, str]):
        data, source = res
        self._editor_insert_image_bytes(data, ".png", after_id=block_id,
                                        status="已将文字生图结果插入标书。" if source == "llm" else "未调用图片模型，已插入本地文字示意图。")
        if sel:
            try:
                self.editor_text.delete(sel["start"], sel["end"])
            except Exception:
                pass
        self._log("标书编辑器：文字生图完成（" + ("模型生图" if source == "llm" else "本地文字图") + "）。")

    def _editor_collect_blocks(self) -> list[docedit.EditorBlock]:
        out: list[docedit.EditorBlock] = []
        for bid, start, end in self._editor_ordered_blocks():
            b = self._editor_blocks.get(bid)
            if not b:
                continue
            raw = self.editor_text.get(start, end)
            if raw.endswith("\n"):
                raw = raw[:-1]
            images = []
            for i, img in enumerate(b.images):
                if self.editor_text.tag_ranges(f"img{bid}_{i}"):
                    images.append(img)
            is_table = b.kind == "table" or b.orig_kind == "table"
            rows: list[list[str]] = []
            if is_table:
                rows = [ln.split("\t") for ln in raw.split("\n")] if raw else []
            out.append(docedit.EditorBlock(
                id=bid, kind=b.kind, level=b.level,
                text="" if is_table else raw, images=images, rows=rows,
                orig_index=b.orig_index, orig_kind=b.orig_kind, orig_text=b.orig_text,
                orig_rows=b.orig_rows, orig_image_count=b.orig_image_count,
                table_style=b.table_style,
            ))
        return out

    def _editor_export(self):
        if not self._editor_model:
            messagebox.showinfo("提示", "请先读取一份 Word 标书。", parent=self.root)
            return
        base = os.path.splitext(os.path.basename(self._editor_model.path))[0]
        out = filedialog.asksaveasfilename(parent=self.root, title="导出 Word", defaultextension=".docx",
                                           initialfile=base + "-已编辑.docx",
                                           filetypes=[("Word 文档", "*.docx")])
        if not out:
            return
        if os.path.abspath(out) == os.path.abspath(self._editor_model.path):
            messagebox.showinfo("提示", "请另存为新文件，避免覆盖原标书。", parent=self.root)
            return
        blocks = self._editor_collect_blocks()
        path = self._editor_model.path

        def work():
            return docedit.export_document(path, blocks, out)

        def done(saved):
            self._log(f"标书编辑器：已导出 Word：{saved}")
            self.editor_status_var.set(f"已导出：{saved}")
            messagebox.showinfo("导出成功", f"已导出：\n{saved}\n\n已重新读取导出文件，可继续编辑。", parent=self.root)
            self.editor_path_var.set(saved)
            self._editor_load_path(saved)

        self._run_async("正在导出 Word（保留原格式并更新目录域）…", work, on_done=done)

    def _action_open_editor(self):
        path = self.editor_path_var.get().strip()
        if not path and self._editor_model:
            path = self._editor_model.path
        if not path:
            messagebox.showinfo("提示", "请先生成商务/技术文件，或在“标书预览”页选择 Word 文件。", parent=self.root)
            return
        self.nb.select(self.tab_editor)
        if path == (self._editor_model.path if self._editor_model else None) and self._editor_model:
            return
        self.editor_path_var.set(path)
        self._editor_load_path(path)

    def _file_row(self, parent, row: int, label: str, key: str, kind: str, filetypes=None):
        v = self.p_vars.setdefault(key, tk.StringVar())
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=3)
        ttk.Entry(parent, textvariable=v).grid(row=row, column=1, sticky="ew", pady=3)
        btn = ttk.Button(parent, text="浏览…", command=lambda: self._browse(v, kind, filetypes))
        btn.grid(row=row, column=2, padx=(8, 0), pady=3)
        self.action_buttons.append(btn)

    def _browse(self, var: tk.StringVar, kind: str, filetypes=None):
        cur = var.get().strip()
        init = os.path.dirname(cur) if cur else os.getcwd()
        if not os.path.isdir(init):
            init = os.getcwd()
        if kind == "dir":
            p = filedialog.askdirectory(parent=self.root, initialdir=init, title="选择目录")
        else:
            p = filedialog.askopenfilename(parent=self.root, initialdir=init, title="选择文件",
                                           filetypes=filetypes or [("所有文件", "*.*")])
        if p:
            var.set(p)
            self._refresh_context_labels()

    def _current_context(self) -> ProjectContext:
        def v(k):
            return self.p_vars.get(k, tk.StringVar()).get().strip()
        return ProjectContext(
            procurement=v("procurement"), announcement=v("announcement"), package=v("package"),
            biz=v("biz"), tech=v("tech"), tech_spec=v("tech_spec"), asset_db=v("asset_db"),
            asset_root=v("asset_root"), out_root=v("out_root"),
        )

    def _collect_project(self) -> dict[str, str]:
        return {k: self.p_vars.get(k, tk.StringVar()).get().strip()
                for k in ("procurement", "announcement", "package", "biz", "tech", "tech_spec",
                          "asset_db", "asset_excel", "asset_root", "out_root")}

    def _apply_project(self, cfg: dict[str, Any]):
        for k, v in cfg.items():
            if k in ("procurement", "announcement", "package", "biz", "tech", "tech_spec", "asset_db", "asset_excel", "asset_root", "out_root"):
                self.p_vars.setdefault(k, tk.StringVar()).set(v or "")
        for k in ("procurement", "announcement", "package", "biz", "tech", "tech_spec", "asset_db", "asset_excel", "asset_root", "out_root"):
            self.p_vars.setdefault(k, tk.StringVar())

    def _save_project(self):
        cfg = self._collect_project()
        try:
            save_project_config(cfg)
            self.project_cfg = cfg
        except Exception:
            pass

    def _log(self, text: str):
        stamp = time.strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {text.rstrip()}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _status(self, text: str):
        try:
            self.status_var.set(text or "就绪")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 对话页
    # ------------------------------------------------------------------
    def _build_chat_tab(self):
        t = self.tab_chat
        t.columnconfigure(0, weight=1)
        t.rowconfigure(1, weight=1)
        top = ttk.Frame(t)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        top.columnconfigure(0, weight=1)
        self.chat_ctx_var = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.chat_ctx_var, style="Muted.TLabel", wraplength=900).grid(
            row=0, column=0, sticky="w")
        self.clear_chat_btn = ttk.Button(top, text="清空对话", command=self._clear_chat)
        self.clear_chat_btn.grid(row=0, column=1, sticky="e")

        display = ttk.Frame(t)
        display.grid(row=1, column=0, sticky="nsew")
        display.columnconfigure(0, weight=1)
        display.rowconfigure(0, weight=1)
        self.chat_text = tk.Text(display, wrap="word", state="disabled", font=(self.ui_font, 10),
                                 bg="#FFFFFF", fg=TEXT, relief="flat", highlightthickness=1,
                                 highlightbackground=BORDER, padx=12, pady=10, insertbackground=TEXT)
        self.chat_text.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(display, orient="vertical", command=self.chat_text.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.chat_text.configure(yscrollcommand=sb.set)
        self.chat_text.tag_configure("user", foreground="#1F4E79", font=(self.ui_font, 10, "bold"))
        self.chat_text.tag_configure("assistant", foreground=TEXT, font=(self.ui_font, 10))
        self.chat_text.tag_configure("system", foreground=MUTED, font=(self.ui_font, 9))
        self.chat_text.tag_configure("error", foreground="#B91C1C", font=(self.ui_font, 9))

        inp_frame = ttk.Frame(t)
        inp_frame.grid(row=2, column=0, sticky="ew", pady=(10, 4))
        inp_frame.columnconfigure(0, weight=1)
        self.chat_input = tk.Text(inp_frame, height=4, wrap="word", font=(self.ui_font, 10),
                                  bg="#FFFFFF", fg=TEXT, relief="flat", highlightthickness=1,
                                  highlightbackground=BORDER, padx=10, pady=8, insertbackground=TEXT)
        self.chat_input.grid(row=0, column=0, sticky="ew")
        self.chat_input.bind("<Control-Return>", self._on_ctrl_enter)
        sb2 = ttk.Scrollbar(inp_frame, orient="vertical", command=self.chat_input.yview)
        sb2.grid(row=0, column=1, sticky="ns")
        self.chat_input.configure(yscrollcommand=sb2.set)

        bottom = ttk.Frame(t)
        bottom.grid(row=3, column=0, sticky="ew")
        ttk.Label(bottom, text="Ctrl+Enter 发送  ·  直接回车换行  ·  对话中只发送路径/摘要与你的问题，不发送原始标书全文",
                  style="Muted.TLabel").pack(side="left")
        self.chat_send_btn = ttk.Button(bottom, text="发送", style="Primary.TButton", command=self._on_send)
        self.chat_send_btn.pack(side="right")
        self._append_chat("我是标书助手。先在上方“项目”页选择采购文件、分标/包、资产库和资产目录，然后可以直接说：\n"
                          "· 帮我解析采购文件\n· 帮我做包2的商务文件\n· 帮我做技术文件\n· 检查一下标书\n· 看看资产库还有哪些证据没补", "assistant")

    def _on_ctrl_enter(self, _event=None):
        self._on_send()
        return "break"

    def _append_chat(self, text: str, tag: str = "assistant"):
        text = (text or "").rstrip()
        if not text:
            return
        prefix = {"user": "你：\n", "assistant": "助手：\n"}.get(tag, "")
        if tag == "system":
            prefix = "  "
        self.chat_text.configure(state="normal")
        if self.chat_text.index("end-1c") != "1.0":
            self.chat_text.insert("end", "\n")
        self.chat_text.insert("end", prefix, tag)
        self.chat_text.insert("end", text + "\n", tag)
        self.chat_text.see("end")
        self.chat_text.configure(state="disabled")

    def _clear_chat(self):
        if self.busy:
            return
        self.agent = None
        self._agent_sig = None
        self.chat_text.configure(state="normal")
        self.chat_text.delete("1.0", "end")
        self.chat_text.configure(state="disabled")
        self._append_chat("对话已清空。", "system")

    def _on_send(self):
        if self.busy:
            return
        text = self.chat_input.get("1.0", "end-1c").strip()
        if not text:
            return
        self.chat_input.delete("1.0", "end")
        self._append_chat(text, "user")
        ctx = self._current_context()
        cfg = dict(self.llm_cfg)
        sig = self._signature(cfg, ctx)
        if self.agent is None or sig != self._agent_sig:
            if self.agent is not None:
                self._append_chat("项目或模型配置已变更，开始新的对话上下文。", "system")
            llm = None
            if str(cfg.get("base_url", "")).strip() and str(cfg.get("model", "")).strip():
                llm = LLMConfig(
                    base_url=str(cfg.get("base_url", "")).strip(),
                    api_key=str(cfg.get("api_key", "")),
                    model=str(cfg.get("model", "")).strip(),
                    temperature=float(cfg.get("temperature", 0.2)),
                    max_tokens=int(cfg.get("max_tokens", 4096)),
                    use_tools=bool(cfg.get("use_tools", True)),
                    image_model=str(cfg.get("image_model", "")),
                    session_id=str(cfg.get("session_id", "")),
                    custom_headers=normalize_custom_headers(cfg.get("custom_headers") or {}),
                )
            self.agent = BidAgent(llm, ctx, progress=self._agent_progress)
            self._agent_sig = sig
        self._set_busy(True)
        self._status("助手正在思考…")
        agent = self.agent

        def worker():
            try:
                reply = agent.chat(text)
            except Exception as e:
                self.queue.put((self._chat_error, (f"{type(e).__name__}: {e}",)))
            else:
                self.queue.put((self._chat_done, (reply,)))

        threading.Thread(target=worker, daemon=True).start()

    def _agent_progress(self, msg: str):
        if msg:
            self.queue.put((self._on_agent_progress, (msg,)))

    def _on_agent_progress(self, msg: str):
        self._status(msg)
        self._append_chat("· " + msg, "system")

    def _chat_done(self, reply: str):
        self._set_busy(False)
        self._append_chat(reply, "assistant")
        self._status("就绪")
        self._refresh_context_labels()
        self.chat_input.focus_set()

    def _chat_error(self, msg: str):
        self._set_busy(False)
        self._append_chat("出错了：" + msg, "error")
        self._status("就绪")
        messagebox.showerror("对话失败", msg, parent=self.root)

    def _signature(self, cfg: dict[str, Any], ctx: ProjectContext) -> tuple:
        return (
            str(cfg.get("base_url", "")), str(cfg.get("model", "")), str(cfg.get("api_key", "")),
            bool(cfg.get("use_tools", True)),
            str(cfg.get("session_id", "")),
            tuple(sorted((cfg.get("custom_headers") or {}).items())),
            ctx.procurement, ctx.announcement, ctx.package, ctx.biz, ctx.tech, ctx.tech_spec,
            ctx.asset_db, ctx.asset_root, ctx.out_root,
        )

    # ------------------------------------------------------------------
    # 配置页
    # ------------------------------------------------------------------
    def _build_config_tab(self):
        t = self.tab_config
        t.columnconfigure(1, weight=1)
        ttk.Label(t, text="配置大模型：先选服务商，自动填地址和默认模型，只需要填 API Key",
                  style="Muted.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 14))
        self._provider_by_name = {p["name"]: p for p in PROVIDER_CHOICES}
        self.provider_var = tk.StringVar(value="")
        self.provider_combo = ttk.Combobox(
            t, textvariable=self.provider_var, state="readonly",
            values=[p["name"] for p in PROVIDER_CHOICES],
        )
        ttk.Label(t, text="服务商").grid(row=1, column=0, sticky="w", pady=6, padx=(0, 12))
        self.provider_combo.grid(row=1, column=1, sticky="ew", pady=6)
        self.provider_combo.bind("<<ComboboxSelected>>", self._on_provider_selected)
        self.provider_hint_var = tk.StringVar(value="选择服务商后自动填入 Base URL 和默认模型；API Key 由你填写。")
        ttk.Label(t, textvariable=self.provider_hint_var, style="Muted.TLabel").grid(
            row=1, column=2, sticky="w", padx=(12, 0), pady=6)

        rows = [
            ("API Base URL", "base_url", "自动填入，也可手动改成代理/内部网关地址"),
            ("API Key", "api_key", "本地服务可留空；Windows 下用 DPAPI 加密保存"),
            ("模型名称", "model", "选择服务商后带出默认模型，也可直接修改"),
            ("Session ID", "session_id", "OpenCode Go 必带 x-opencode-session；留空时自动生成 ses_…"),
            ("Temperature", "temperature", "0–2，默认 0.2"),
            ("Max Tokens", "max_tokens", "单次回复上限，默认 4096"),
            ("图片模型", "image_model", "可选，用于文字生图；未配置时使用本地文字示意图"),
        ]
        for i, (label, key, hint) in enumerate(rows, 2):
            ttk.Label(t, text=label).grid(row=i, column=0, sticky="w", pady=6, padx=(0, 12))
            var = self.llm_vars.setdefault(key, tk.StringVar())
            if key == "model":
                self.model_combo = ttk.Combobox(t, textvariable=var, state="normal")
                e = self.model_combo
            elif key == "image_model":
                self.image_model_combo = ttk.Combobox(t, textvariable=var, state="normal")
                e = self.image_model_combo
            else:
                e = ttk.Entry(t, textvariable=var, show="•" if key == "api_key" else "")
            e.grid(row=i, column=1, sticky="ew", pady=6)
            ttk.Label(t, text=hint, style="Muted.TLabel").grid(row=i, column=2, sticky="w", padx=(12, 0), pady=6)
        ttk.Label(t, text="自定义请求头").grid(row=9, column=0, sticky="nw", pady=6, padx=(0, 12))
        self.custom_headers_text = tk.Text(
            t, height=3, wrap="word", font=(self.ui_font, 9), bg="#FFFFFF", fg=TEXT,
            relief="solid", borderwidth=1, highlightthickness=1, highlightbackground=BORDER,
            insertbackground=TEXT, padx=6, pady=4,
        )
        self.custom_headers_text.grid(row=9, column=1, sticky="ew", pady=6)
        ttk.Label(
            t, text="每行一个 Name: Value（如 X-Tenant: demo）；随 Chat/图片请求发送",
            style="Muted.TLabel", wraplength=300, justify="left",
        ).grid(row=9, column=2, sticky="nw", padx=(12, 0), pady=6)
        self.llm_vars.setdefault("use_tools", tk.BooleanVar(value=True))
        ttk.Checkbutton(t, text="启用工具调用（关闭后模型只能聊天，不能解析/生成/检查文件）",
                        variable=self.llm_vars["use_tools"]).grid(row=10, column=1, sticky="w", pady=8)

        btns = ttk.Frame(t)
        btns.grid(row=11, column=0, columnspan=3, sticky="w", pady=(10, 8))
        self.test_btn = ttk.Button(btns, text="测试连接", command=self._test_connection)
        self.test_btn.pack(side="left")
        self.save_cfg_btn = ttk.Button(btns, text="保存配置", style="Primary.TButton", command=self._save_llm)
        self.save_cfg_btn.pack(side="left", padx=8)
        self.key_btn = ttk.Button(btns, text="打开 Key 页面", command=self._open_key_page)
        self.key_btn.pack(side="left", padx=8)
        self.config_msg_var = tk.StringVar(value="")
        ttk.Label(t, textvariable=self.config_msg_var, style="Muted.TLabel").grid(
            row=12, column=0, columnspan=3, sticky="w")

        ttk.Separator(t, orient="horizontal").grid(row=13, column=0, columnspan=3, sticky="ew", pady=16)
        notes = (
            "说明：\n"
            "1. 服务商预设包括 DeepSeek、Kimi、智谱 GLM、通义千问、OpenAI、Gemini、OpenRouter、Groq、本地 Ollama、OpenCode Go 和自定义；\n"
            "2. 模型名称会随厂商更新，预填不适用时可直接在模型下拉框中修改；\n"
            "3. OpenCode Go 的请求会携带 x-opencode-session 会话头：Session ID 留空时，每个 Agent 对话/客户端自动生成；填写后固定使用；\n"
            "4. 自定义请求头每行写 Name: Value，会随请求发送并保存在本地配置文件，请勿在此重复填写 API Key；\n"
            "5. 程序只把当前项目路径/少量结构化摘要、工具结果和你的问题发给所配置的模型，不发送原始标书全文；\n"
            "6. API Key 不会写入日志；Windows 下用当前用户的 DPAPI 加密保存；\n"
            "7. 不同模型对 tools/function calling 的兼容性不同；不支持时程序会自动退回本地指令模式；\n"
            "8. 程序不会自动签章、自动决定报价或上传平台。\n"
            f"配置文件：{llm_config_path()}"
        )
        ttk.Label(t, text=notes, style="Muted.TLabel", wraplength=1000, justify="left").grid(
            row=14, column=0, columnspan=3, sticky="w")

    def _on_provider_selected(self, _event=None):
        p = self._provider_by_name.get(self.provider_var.get())
        if not p:
            return
        if p["id"] == "custom":
            self._current_key_url = ""
            self.model_combo.configure(values=[])
            self.image_model_combo.configure(values=[])
            self.provider_hint_var.set("手动填写 Base URL、模型名称和 API Key。")
            self.key_btn.configure(state="disabled")
            return
        self.llm_vars["base_url"].set(p.get("base_url", ""))
        models = list(p.get("models") or [])
        self.model_combo.configure(values=models)
        self.llm_vars["model"].set(models[0] if models else "")
        image_models = list(p.get("image_models") or [])
        self.image_model_combo.configure(values=image_models)
        self.llm_vars["image_model"].set(image_models[0] if image_models else "")
        self._current_key_url = str(p.get("key_url") or "")
        self.key_btn.configure(state="normal" if self._current_key_url else "disabled")
        self.provider_hint_var.set(str(p.get("note") or ""))
        self.config_msg_var.set("已填入服务商地址和默认模型；填写 API Key 后点“测试连接”。")

    def _open_key_page(self):
        url = str(getattr(self, "_current_key_url", "") or "").strip()
        if not url:
            messagebox.showinfo("提示", "当前服务商没有可打开的 Key 页面。", parent=self.root)
            return
        try:
            webbrowser.open(url)
        except Exception as e:
            messagebox.showerror("打开失败", str(e), parent=self.root)

    def _apply_llm(self, cfg: dict[str, Any]):
        provider_id = str(cfg.get("provider", "")).strip()
        p = provider_by_id(provider_id)
        if not p:
            provider_id = infer_provider_id(str(cfg.get("base_url", "")))
            p = provider_by_id(provider_id)
        if p and p["id"] != "custom":
            inferred = infer_provider_id(str(cfg.get("base_url", "")))
            if inferred != p["id"]:
                provider_id = inferred
                p = provider_by_id(provider_id)
        p = p or PROVIDER_CHOICES[-1]
        self.provider_var.set(p["name"])
        models = list(p.get("models") or [])
        image_models = list(p.get("image_models") or [])
        self.model_combo.configure(values=models)
        self.image_model_combo.configure(values=image_models)
        self._current_key_url = str(p.get("key_url") or "")
        self.key_btn.configure(state="normal" if self._current_key_url else "disabled")
        self.provider_hint_var.set(str(p.get("note") or ""))
        for k in ("base_url", "api_key", "model", "image_model", "session_id"):
            self.llm_vars.setdefault(k, tk.StringVar()).set(str(cfg.get(k, "")))
        self.custom_headers_text.delete("1.0", "end")
        self.custom_headers_text.insert("1.0", format_custom_headers(cfg.get("custom_headers") or {}))
        self.llm_vars.setdefault("temperature", tk.StringVar()).set(str(cfg.get("temperature", 0.2)))
        self.llm_vars.setdefault("max_tokens", tk.StringVar()).set(str(cfg.get("max_tokens", 4096)))
        self.llm_vars.setdefault("use_tools", tk.BooleanVar(value=True)).set(bool(cfg.get("use_tools", True)))
        self.llm_cfg = dict(cfg)
        self.llm_cfg["provider"] = p["id"]
        if cfg.get("_api_key_error"):
            self.config_msg_var.set(cfg["_api_key_error"])
        elif cfg.get("_headers_error"):
            self.config_msg_var.set(cfg["_headers_error"])
        elif cfg.get("_session_error"):
            self.config_msg_var.set(cfg["_session_error"])
        elif cfg.get("_error"):
            self.config_msg_var.set(cfg["_error"])

    def _form_llm(self) -> dict[str, Any]:
        try:
            temp = float(str(self.llm_vars["temperature"].get()).strip() or "0.2")
        except ValueError:
            raise ValueError("Temperature 必须是数字")
        try:
            max_tokens = int(str(self.llm_vars["max_tokens"].get()).strip() or "4096")
        except ValueError:
            raise ValueError("Max Tokens 必须是整数")
        if temp < 0 or temp > 2:
            raise ValueError("Temperature 建议在 0–2 之间")
        base_url = str(self.llm_vars["base_url"].get()).strip()
        selected = self._provider_by_name.get(self.provider_var.get())
        provider_id = selected["id"] if selected else "custom"
        if provider_id != "custom" and infer_provider_id(base_url) != provider_id:
            provider_id = "custom"
        session_id = normalize_session_id(self.llm_vars["session_id"].get())
        custom_headers = normalize_custom_headers(self.custom_headers_text.get("1.0", "end"))
        return {
            "provider": provider_id,
            "base_url": base_url,
            "api_key": str(self.llm_vars["api_key"].get()).strip(),
            "model": str(self.llm_vars["model"].get()).strip(),
            "image_model": str(self.llm_vars["image_model"].get()).strip(),
            "session_id": session_id,
            "custom_headers": custom_headers,
            "temperature": temp,
            "max_tokens": max_tokens,
            "use_tools": bool(self.llm_vars["use_tools"].get()),
        }

    def _save_llm(self):
        try:
            cfg = self._form_llm()
            save_llm_config(cfg)
        except Exception as e:
            messagebox.showerror("保存失败", str(e), parent=self.root)
            return
        self.llm_cfg = cfg
        self.config_msg_var.set("已保存。下次对话、图片识别和编辑器 AI 修改生效。")
        self._refresh_context_labels()
        self._status("模型配置已保存")

    def _test_connection(self):
        try:
            cfg = self._form_llm()
        except Exception as e:
            messagebox.showerror("配置错误", str(e), parent=self.root)
            return
        if not cfg["base_url"] or not cfg["model"]:
            messagebox.showinfo("提示", "请先填写 API Base URL 和模型名称。", parent=self.root)
            return
        self.config_msg_var.set("正在测试连接…")
        llm = LLMConfig(base_url=cfg["base_url"], api_key=cfg["api_key"], model=cfg["model"],
                        temperature=0, max_tokens=8, use_tools=False,
                        session_id=cfg.get("session_id", ""),
                        custom_headers=cfg.get("custom_headers") or {})

        def done(text: str):
            self.config_msg_var.set(f"连接成功：{text[:80]}")
            self._status("模型连接成功")

        def err(msg: str):
            self.config_msg_var.set(f"连接失败：{msg}")
            self._status("模型连接失败")
            messagebox.showerror("连接失败", msg, parent=self.root)

        self._run_async("正在测试模型连接…", lambda: OpenAICompatibleClient(llm).test_connection(),
                        on_done=done, on_error=err)

    # ------------------------------------------------------------------
    # 帮助页
    # ------------------------------------------------------------------
    def _build_help_tab(self):
        t = self.tab_help
        t.columnconfigure(0, weight=1)
        t.rowconfigure(0, weight=1)
        text = tk.Text(t, wrap="word", font=(self.ui_font, 10), bg="#FFFFFF", fg=TEXT,
                       relief="flat", highlightthickness=1, highlightbackground=BORDER, padx=16, pady=14)
        text.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(t, orient="vertical", command=text.yview)
        sb.grid(row=0, column=1, sticky="ns")
        text.configure(yscrollcommand=sb.set)
        content = f"""BidAgent 标书助手 v{core_version}

一、建议使用顺序
1. “大模型配置”页：先选服务商（DeepSeek/Kimi/智谱 GLM/通义千问/OpenAI/Gemini/OpenRouter/Groq/本地 Ollama/OpenCode Go/自定义），自动填入 Base URL 和默认模型；只需要填 API Key，点“测试连接”并保存（不配置也能用本地指令按钮）。OpenCode Go 会自动带 x-opencode-session 会话头，也可手动填写 Session ID 和自定义请求头。
2. “项目”页：选择采购文件、采购公告、技术规范书（可选），填写或通过“读取并选择分标/包…”选择分标/包。
3. 选择商务/技术投标文件、资产库 DB（以及可选的资产库 Excel）。
4. 选择“资产目录（图片）”：放营业执照、信用报告、审计报告、资质证书、专利等扫描件；程序会先用 OCR 识别图片文字（默认），文字不足时可用大模型视觉识别，再按识别结果和文件名自动放入对应章节。
5. 先点“解析采购文件”，再点“生成商务文件”“生成技术文件”“检查标书”“审计资产库”。
6. 生成后在“标书预览”页点“读取/刷新”：左侧目录树点击导航，右侧直接修改；选中文字后可用“扩写/缩写/改写/优化/文字生图/文字成表”，结果会覆盖原文；也可插入图片、表格、图表；最后“导出 Word”会保留原格式并标记更新目录域。
7. 或在“对话”页直接说：帮我做商务文件 / 帮我做技术文件 / 检查标书 / 看资产库缺口。

二、对话能力
· 解析采购文件 → 响应清单（资格、评分点、否决条款、格式清单、输入缺口）；技术规范书一并解析
· 生成商务文件初稿 → docx + 填充报告（待补/待确认/数据告警）
· 生成技术文件初稿 → 技术偏差表、业绩、团队/简历、技术评分支撑框架；有技术规范书时自动填写2.3～2.6段落
· 检查投标文件 → 风险报告 + 人工核验清单
· 资产库审计 → 业绩证据、人员证书、证照有效期
· 支持 OpenAI 兼容接口和工具调用；不支持工具的模型会自动退回本地指令模式。

三、限制
· 技术规范书自动生成的2.3～2.6段落仍需逐段复核；未选择规范书时这些章节为待补充框架；价格文件不自动生成；不自动签章、不自动上传；
· 不编造业绩、证书、人员、财务、信用；
· 资产目录中匹配到的图片会自动插入；PDF、未匹配或命名不规范的，仍需人工插入；文档中所有【待补充】【待确认】标记必须人工处理；
· 图片 OCR/视觉分类只是辅助判断，不能替代人工核对证照号、有效期、印章和原件；使用视觉模型时图片会发送到已配置的模型接口；
· 编辑器会尽量保留原 Word 的封面、页眉页脚和样式；修改过的段落/表格会重建其内容；“文字生图”需要配置图片模型，未配置/调用失败时会插入本地文字示意图；
· 生成文件前请确认采购文件中的分标/包选择正确。

四、数据与安全
· 文件默认在本地处理；对话、AI 文本修改、文字生图时只发送选区/要求或摘要；开启大模型图片识别时会把图片发送到模型接口；
· API Key 用 Windows DPAPI 加密，不写入日志；
· 修改资产库 Excel 后，需要先“导入资产 Excel”或在命令行 assets import。

五、配置文件位置
{llm_config_path()}
"""
        text.insert("1.0", content)
        text.configure(state="disabled")

    # ------------------------------------------------------------------
    # 忙闲 / 队列
    # ------------------------------------------------------------------
    def _set_busy(self, busy: bool):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in self.action_buttons:
            try:
                b.configure(state=state)
            except Exception:
                pass
        for b in ("chat_send_btn", "test_btn", "save_cfg_btn", "clear_chat_btn"):
            w = getattr(self, b, None)
            if w is not None:
                try:
                    w.configure(state=state)
                except Exception:
                    pass
        if self.busy:
            self.status_var.set("正在处理…")
        elif self.status_var.get() == "正在处理…":
            self.status_var.set("就绪")

    def _run_async(self, label: str, fn: Callable[[], Any],
                   on_done: Optional[Callable[[Any], None]] = None,
                   on_error: Optional[Callable[[str], None]] = None):
        if self.busy:
            messagebox.showinfo("提示", "当前有任务正在执行，请稍候。", parent=self.root)
            return
        self._set_busy(True)
        self._status(label)

        def worker():
            try:
                res = fn()
            except Exception as e:
                self.queue.put((self._async_error, (f"{type(e).__name__}: {e}", on_error)))
            else:
                self.queue.put((self._async_done, (res, on_done)))

        threading.Thread(target=worker, daemon=True).start()

    def _async_done(self, res: Any, on_done: Optional[Callable[[Any], None]]):
        self._set_busy(False)
        self._status("就绪")
        if on_done:
            try:
                on_done(res)
            except Exception as e:
                messagebox.showerror("回调失败", str(e), parent=self.root)

    def _async_error(self, msg: str, on_error: Optional[Callable[[str], None]]):
        self._set_busy(False)
        self._status("失败")
        if on_error:
            on_error(msg)
        else:
            messagebox.showerror("操作失败", msg, parent=self.root)

    def _poll_queue(self):
        try:
            while True:
                cb, args = self.queue.get_nowait()
                try:
                    cb(*args)
                except Exception as e:
                    self._log(f"回调异常：{e}")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    # ------------------------------------------------------------------
    # 页面按钮动作
    # ------------------------------------------------------------------
    def _require(self, *fields: str) -> bool:
        names = {
            "procurement": "采购文件", "package": "分标/包", "biz": "商务投标文件",
            "tech": "技术投标文件", "tech_spec": "技术规范书", "asset_db": "资产库 DB",
            "asset_excel": "资产库 Excel", "asset_root": "资产目录（图片）",
        }
        missing = [names.get(f, f) for f in fields if not self.p_vars.get(f, tk.StringVar()).get().strip()]
        if missing:
            messagebox.showinfo("缺少信息", "请先填写：" + "、".join(missing), parent=self.root)
            return False
        return True

    def _action_parse(self):
        if not self._require("procurement", "package"):
            return
        ctx = self._current_context()
        self._save_project()

        def done(res):
            self._log("解析完成：")
            req = res.get("requirements", {})
            pkg = req.get("package", {})
            self.pkg_info_var.set(f"{pkg.get('lot_name','')} / {pkg.get('project_name','')}")
            if not self.p_vars["out_root"].get().strip():
                self.p_vars["out_root"].set(ctx.out_dir)
            self._log(f"  项目：{pkg.get('project_name','')}")
            ts = req.get("technical_spec") or {}
            if ts:
                self._log(f"  技术规范书：{ts.get('title','')}（{len(ts.get('sections',[]))} 节）")
            self._log(f"  输出：{ctx.out_dir}")
            for g in res.get("input_gaps", []):
                self._log(f"  [输入缺口] {g.get('item')}：{g.get('impact')}")
            self._refresh_context_labels()

        self._run_async("正在解析采购文件…",
                        lambda: service.parse_project(ctx.procurement, ctx.package,
                                                      announcement=ctx.announcement or None,
                                                      out_dir=ctx.out_dir, tech_spec=ctx.tech_spec or None),
                        on_done=done)

    def _action_check(self):
        if not self.p_vars["biz"].get().strip() and not self.p_vars["tech"].get().strip():
            messagebox.showinfo("缺少信息", "请至少选择商务或技术投标文件之一。", parent=self.root)
            return
        ctx = self._current_context()
        self._save_project()

        def work():
            if not os.path.exists(ctx.requirements_path):
                service.parse_project(ctx.procurement, ctx.package,
                                      announcement=ctx.announcement or None, out_dir=ctx.out_dir, tech_spec=ctx.tech_spec or None)
            return service.check_project(
                ctx.requirements_path, ctx.biz or None, ctx.tech or None, ctx.out_dir,
                assets_db=ctx.asset_db if ctx.asset_db and os.path.exists(ctx.asset_db) else None,
            )

        def done(res):
            s = res.get("summary", {})
            self._log(f"检查完成：{s.get('total_findings',0)} 项（高 {s.get('high',0)} / 中 {s.get('medium',0)} / 低 {s.get('low',0)}），人工核验 {s.get('manual_checks',0)} 项")
            for x in res.get("check", {}).get("findings", [])[:8]:
                if x.get("severity") == "高":
                    self._log(f"  [高] {x.get('id')} {x.get('title')}")
            self._log(f"  报告：{res.get('report_docx','')}")
            self._refresh_context_labels()

        self._run_async("正在检查投标文件…", work, on_done=done)

    def _action_fill(self):
        if not self._require("asset_db"):
            return
        ctx = self._current_context()
        self._save_project()

        def work():
            if not os.path.exists(ctx.requirements_path):
                service.parse_project(ctx.procurement, ctx.package,
                                      announcement=ctx.announcement or None, out_dir=ctx.out_dir, tech_spec=ctx.tech_spec or None)
            return service.fill_business_project(ctx.requirements_path, ctx.asset_db, ctx.business_dir,
                                                 asset_root=ctx.asset_root or None,
                                                 vision_config=self.llm_cfg)

        def done(res):
            f = res.get("filled", {})
            self._log("商务文件初稿已生成：")
            self._log(f"  业绩 {f.get('projects',0)} / 负责人 {f.get('leaders',0)} / 股东 {f.get('shareholders',0)} / 财务年度 {f.get('finance_years',0)}")
            ia = res.get("image_analysis") or {}
            self._log(f"  图片识别：共 {ia.get('images',0)} 张，OCR {ia.get('ocr_used',0)} 张，大模型视觉 {ia.get('vision_used',0)} 张，仅文件名 {ia.get('filename_only',0)} 张")
            self._log(f"  自动插入图片 {len(res.get('inserted_images',[]))} 张 / 待补 {len(res.get('placeholders',[]))} / 待确认 {len(res.get('confirmations',[]))} / 告警 {len(res.get('warnings',[]))}")
            for w in res.get("warnings", [])[:5]:
                self._log(f"  [告警] {w}")
            self._log(f"  文件：{res.get('output_docx','')}")
            self._log(f"  报告：{res.get('report_md','')}")
            self._set_editor_path(res.get("output_docx", ""))
            self._refresh_context_labels()

        self._run_async("正在生成商务文件…", work, on_done=done)

    def _action_fill_technical(self):
        if not self._require("asset_db"):
            return
        ctx = self._current_context()
        self._save_project()

        def work():
            need_parse = not os.path.exists(ctx.requirements_path)
            if not need_parse and ctx.tech_spec and os.path.exists(ctx.tech_spec):
                try:
                    with open(ctx.requirements_path, "r", encoding="utf-8") as f:
                        need_parse = not bool((json.load(f).get("technical_spec") or {}).get("sections"))
                except Exception:
                    need_parse = True
            if need_parse:
                service.parse_project(ctx.procurement, ctx.package,
                                      announcement=ctx.announcement or None,
                                      out_dir=ctx.out_dir, tech_spec=ctx.tech_spec or None)
            return service.fill_technical_project(ctx.requirements_path, ctx.asset_db, ctx.technical_dir,
                                                  asset_root=ctx.asset_root or None,
                                                  vision_config=self.llm_cfg)

        def done(res):
            f = res.get("filled", {})
            self._log("技术文件初稿已生成：")
            self._log(f"  业绩 {f.get('projects',0)} / 人员 {f.get('personnel',0)} / "
                      f"人员经历 {f.get('experiences',0)} / 证书 {f.get('certs',0)}")
            ts = res.get("technical_spec") or {}
            if ts:
                self._log(f"  技术规范书：{ts.get('title','')}（{ts.get('section_count',0)} 节），已用于 2.3～2.6")
            else:
                self._log("  技术规范书：未接入，2.3～2.6 仍为待补充框架")
            ia = res.get("image_analysis") or {}
            self._log(f"  图片识别：共 {ia.get('images',0)} 张，OCR {ia.get('ocr_used',0)} 张，大模型视觉 {ia.get('vision_used',0)} 张，仅文件名 {ia.get('filename_only',0)} 张")
            self._log(f"  自动插入图片 {len(res.get('inserted_images',[]))} 张 / 待补 {len(res.get('placeholders',[]))} / 告警 {len(res.get('warnings',[]))}")
            for w in res.get("warnings", [])[:5]:
                self._log(f"  [告警] {w}")
            self._log(f"  文件：{res.get('output_docx','')}")
            self._log(f"  报告：{res.get('report_md','')}")
            self._set_editor_path(res.get("output_docx", ""))
            self._refresh_context_labels()

        self._run_async("正在生成技术文件…", work, on_done=done)

    def _action_audit(self):
        if not self._require("asset_db"):
            return
        ctx = self._current_context()
        self._save_project()

        def done(res):
            c = res.get("counts", {})
            pe = res.get("project_evidence", {})
            p = res.get("personnel", {})
            self._log("资产库审计：")
            self._log("  " + "，".join(f"{k}={v}" for k, v in c.items()))
            self._log(f"  业绩证据齐全：{pe.get('complete',0)}/{pe.get('total',0)}")
            self._log(f"  人员：{p.get('total',0)} 人，有证书 {p.get('with_cert',0)} 人")
            for x in pe.get("missing", [])[:5]:
                self._log(f"  - {x.get('project_id')} {x.get('name')}：缺 {'、'.join(x.get('missing',[]))}")

        self._run_async("正在审计资产库…", lambda: service.asset_audit(ctx.asset_db), on_done=done)

    def _action_import_assets(self):
        if not self._require("asset_excel", "asset_db"):
            return
        ctx = self._current_context()
        self._save_project()
        excel = self.p_vars["asset_excel"].get().strip()
        db = self.p_vars["asset_db"].get().strip()

        def done(res):
            self._log("资产库导入完成：" + "，".join(f"{k}={v}" for k, v in res.get("counts", {}).items()))
            for w in res.get("warnings", []):
                self._log("  [告警] " + w)

        self._run_async("正在导入资产库 Excel…", lambda: service.import_asset_workbook(excel, db), on_done=done)

    def _action_load_packages(self):
        if not self._require("procurement"):
            return
        procurement = self.p_vars["procurement"].get().strip()
        self._save_project()

        def done(packages):
            if not packages:
                messagebox.showinfo("提示", "采购文件中没有找到“报价方式”表里的分标/包信息。", parent=self.root)
                return
            self._package_dialog = PackageDialog(self.root, packages, self._on_package_selected)

        self._run_async("正在读取分标/包列表…",
                        lambda: service.create_package_list(procurement), on_done=done)

    def _on_package_selected(self, pkg: dict[str, str]):
        self.p_vars["package"].set(pkg.get("spec", ""))
        self.pkg_info_var.set(f"{pkg.get('lot_name','')} / {pkg.get('project_name','')}")
        self._refresh_context_labels()
        self._save_project()

    def _action_open_output(self):
        ctx = self._current_context()
        path = ctx.out_dir
        if not os.path.exists(path):
            messagebox.showinfo("提示", f"输出目录尚未生成：{path}", parent=self.root)
            return
        try:
            if os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                messagebox.showinfo("输出目录", path, parent=self.root)
        except Exception as e:
            messagebox.showerror("打开失败", str(e), parent=self.root)

    # ------------------------------------------------------------------
    def _refresh_context_labels(self):
        ctx = self._current_context()
        s = context_summary(ctx)
        parsed = "是" if s.get("是否已解析") else "否"
        mode = "本地指令"
        if str(self.llm_cfg.get("base_url", "")).strip() and str(self.llm_cfg.get("model", "")).strip():
            mode = f"{provider_name(self.llm_cfg.get('provider',''))} / {self.llm_cfg.get('model','')}"
        self.chat_ctx_var.set(f"包：{s.get('分标/包') or '未选择'} ｜ 已解析：{parsed} ｜ 输出：{s.get('输出目录','')} ｜ 模式：{mode}")
        self.project_hint_var.set(
            f"采购文件：{'已选择' if s.get('采购文件') else '未选择'} ｜ "
            f"技术规范书：{'已选择' if s.get('技术规范书') else '未选择'} ｜ "
            f"包：{s.get('分标/包') or '未选择'} ｜ 已解析：{parsed} ｜ 输出：{s.get('输出目录','')}"
        )

    def _on_close(self):
        try:
            self._save_project()
        except Exception:
            pass
        self.root.destroy()


def main(smoke_test: bool = False):
    if os.name == "nt":
        try:
            ui.enable_dpi_awareness()
        except Exception:
            pass
    root = tk.Tk()
    if smoke_test:
        root.withdraw()
    BidAgentApp(root)
    root.update()
    if smoke_test:
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
