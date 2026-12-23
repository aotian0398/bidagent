# -*- coding: utf-8 -*-
"""Tkinter 桌面界面：配置 / 项目 / 对话 / 帮助。

线程约定：Tk 控件只在主线程访问；耗时操作放入 worker，通过 queue + after 回主线程。
"""
from __future__ import annotations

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
from typing import Any, Callable, Optional

from . import __version__ as core_version
from . import service
from .agent import BidAgent, ProjectContext, context_summary
from .appconfig import (
    load_llm_config,
    load_project_config,
    llm_config_path,
    save_llm_config,
    save_project_config,
)
from .llm import LLMConfig, OpenAICompatibleClient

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
        self.tab_chat = ttk.Frame(self.nb, padding=(16, 12))
        self.tab_config = ttk.Frame(self.nb, padding=(16, 12))
        self.tab_help = ttk.Frame(self.nb, padding=(16, 12))
        self.nb.add(self.tab_project, text="项目")
        self.nb.add(self.tab_chat, text="对话")
        self.nb.add(self.tab_config, text="大模型配置")
        self.nb.add(self.tab_help, text="帮助")
        self._build_project_tab()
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
            ctx.procurement, ctx.announcement, ctx.package, ctx.biz, ctx.tech, ctx.tech_spec,
            ctx.asset_db, ctx.asset_root, ctx.out_root,
        )

    # ------------------------------------------------------------------
    # 配置页
    # ------------------------------------------------------------------
    def _build_config_tab(self):
        t = self.tab_config
        t.columnconfigure(1, weight=1)
        ttk.Label(t, text="配置你自己的大模型（OpenAI 兼容 Chat Completions 接口）",
                  style="Muted.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 14))
        rows = [
            ("API Base URL", "base_url", "例如 https://api.openai.com/v1 或 https://api.deepseek.com"),
            ("API Key", "api_key", "本地服务可留空；Windows 下用 DPAPI 加密保存"),
            ("模型名称", "model", "例如 deepseek-chat / gpt-4o-mini / qwen-plus"),
            ("Temperature", "temperature", "0–2，默认 0.2"),
            ("Max Tokens", "max_tokens", "单次回复上限，默认 4096"),
        ]
        for i, (label, key, hint) in enumerate(rows, 1):
            ttk.Label(t, text=label).grid(row=i, column=0, sticky="w", pady=6, padx=(0, 12))
            var = self.llm_vars.setdefault(key, tk.StringVar())
            e = ttk.Entry(t, textvariable=var, show="•" if key == "api_key" else "")
            e.grid(row=i, column=1, sticky="ew", pady=6)
            ttk.Label(t, text=hint, style="Muted.TLabel").grid(row=i, column=2, sticky="w", padx=(12, 0), pady=6)
        self.llm_vars.setdefault("use_tools", tk.BooleanVar(value=True))
        ttk.Checkbutton(t, text="启用工具调用（关闭后模型只能聊天，不能解析/生成/检查文件）",
                        variable=self.llm_vars["use_tools"]).grid(row=6, column=1, sticky="w", pady=8)

        btns = ttk.Frame(t)
        btns.grid(row=7, column=0, columnspan=3, sticky="w", pady=(10, 8))
        self.test_btn = ttk.Button(btns, text="测试连接", command=self._test_connection)
        self.test_btn.pack(side="left")
        self.save_cfg_btn = ttk.Button(btns, text="保存配置", style="Primary.TButton", command=self._save_llm)
        self.save_cfg_btn.pack(side="left", padx=8)
        self.config_msg_var = tk.StringVar(value="")
        ttk.Label(t, textvariable=self.config_msg_var, style="Muted.TLabel").grid(
            row=8, column=0, columnspan=3, sticky="w")

        ttk.Separator(t, orient="horizontal").grid(row=9, column=0, columnspan=3, sticky="ew", pady=16)
        notes = (
            "说明：\n"
            "1. 程序只把当前项目路径/少量结构化摘要、工具结果和你的问题发给所配置的模型，不发送原始标书全文；\n"
            "2. API Key 不会写入日志；Windows 下用当前用户的 DPAPI 加密保存；\n"
            "3. 不同模型对 tools/function calling 的兼容性不同；不支持时程序会自动退回本地指令模式；\n"
            "4. 程序不会自动签章、自动决定报价或上传平台。\n"
            f"配置文件：{llm_config_path()}"
        )
        ttk.Label(t, text=notes, style="Muted.TLabel", wraplength=1000, justify="left").grid(
            row=10, column=0, columnspan=3, sticky="w")

    def _apply_llm(self, cfg: dict[str, Any]):
        for k in ("base_url", "api_key", "model"):
            self.llm_vars.setdefault(k, tk.StringVar()).set(str(cfg.get(k, "")))
        self.llm_vars.setdefault("temperature", tk.StringVar()).set(str(cfg.get("temperature", 0.2)))
        self.llm_vars.setdefault("max_tokens", tk.StringVar()).set(str(cfg.get("max_tokens", 4096)))
        self.llm_vars.setdefault("use_tools", tk.BooleanVar(value=True)).set(bool(cfg.get("use_tools", True)))
        self.llm_cfg = dict(cfg)
        if cfg.get("_api_key_error"):
            self.config_msg_var.set(cfg["_api_key_error"])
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
        return {
            "base_url": str(self.llm_vars["base_url"].get()).strip(),
            "api_key": str(self.llm_vars["api_key"].get()).strip(),
            "model": str(self.llm_vars["model"].get()).strip(),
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
        self.config_msg_var.set("已保存。下次对话生效。")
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
                        temperature=0, max_tokens=8, use_tools=False)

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
1. “大模型配置”页：填 Base URL、API Key、模型名称，测试连接并保存（不配置也能用本地指令按钮）。
2. “项目”页：选择采购文件、采购公告、技术规范书（可选），填写或通过“读取并选择分标/包…”选择分标/包。
3. 选择商务/技术投标文件、资产库 DB（以及可选的资产库 Excel）。
4. 选择“资产目录（图片）”：放营业执照、信用报告、审计报告、资质证书、专利等扫描件；程序会按文件名匹配并自动插入商务/技术文件。
5. 先点“解析采购文件”，再点“生成商务文件”“生成技术文件”“检查标书”“审计资产库”。
6. 或在“对话”页直接说：帮我做商务文件 / 帮我做技术文件 / 检查标书 / 看资产库缺口。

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
· 生成文件前请确认采购文件中的分标/包选择正确。

四、数据与安全
· 文件默认在本地处理；对话时只发送项目路径/摘要、工具结果和你的问题；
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
                                                 asset_root=ctx.asset_root or None)

        def done(res):
            f = res.get("filled", {})
            self._log("商务文件初稿已生成：")
            self._log(f"  业绩 {f.get('projects',0)} / 负责人 {f.get('leaders',0)} / 股东 {f.get('shareholders',0)} / 财务年度 {f.get('finance_years',0)}")
            self._log(f"  自动插入图片 {len(res.get('inserted_images',[]))} 张 / 待补 {len(res.get('placeholders',[]))} / 待确认 {len(res.get('confirmations',[]))} / 告警 {len(res.get('warnings',[]))}")
            for w in res.get("warnings", [])[:5]:
                self._log(f"  [告警] {w}")
            self._log(f"  文件：{res.get('output_docx','')}")
            self._log(f"  报告：{res.get('report_md','')}")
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
                                                  asset_root=ctx.asset_root or None)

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
            self._log(f"  自动插入图片 {len(res.get('inserted_images',[]))} 张 / 待补 {len(res.get('placeholders',[]))} / 告警 {len(res.get('warnings',[]))}")
            for w in res.get("warnings", [])[:5]:
                self._log(f"  [告警] {w}")
            self._log(f"  文件：{res.get('output_docx','')}")
            self._log(f"  报告：{res.get('report_md','')}")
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
            mode = f"模型 {self.llm_cfg.get('model','')}"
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
