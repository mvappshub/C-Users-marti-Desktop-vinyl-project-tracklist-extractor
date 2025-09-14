# -*- coding: utf-8 -*-
# type: ignore
from __future__ import annotations

import threading
import time
import queue
import json
from collections import deque
import traceback
from pathlib import Path
import os
from typing import Any, Dict, List, Tuple
from settings_store import SettingsStore, SCHEMA_ALLOWLIST
from app import AppCore, PageResult, AggregatedResult

# Optional Windows styling library (pywinstyles): prefer installed, fallback to vendored
try:
    import pywinstyles  # type: ignore
except Exception:
    try:
        import sys

        base_dir = Path(__file__).parent
        vendored_root = base_dir / "py-window-styles-main"
        if (vendored_root / "pywinstyles").exists():
            sys.path.insert(0, str(vendored_root))
            import pywinstyles  # type: ignore
        else:
            pywinstyles = None  # type: ignore[assignment]
    except Exception:  # pragma: no cover
        pywinstyles = None  # type: ignore[assignment]

WINDOW_STYLE_CHOICES = ["mica", "acrylic", "dark", "normal"]

try:
    import customtkinter as ctk
    from tkinter import ttk

    # Collect pre-init UI messages (flushed into UI log after AppGUI init)
    PREINIT_UI_LOG: list[str] = []

    # Appearance + theme (keep CustomTkinter default theme simple & stable)
    try:
        ctk.set_appearance_mode("system")  # "system" | "light" | "dark"
        ctk.set_default_color_theme("dark-blue")
    except Exception as e:
        # If appearance initialization itself fails, keep running with defaults
        msg = f"[UI] Appearance init failed: {e}"
        print(msg)
        PREINIT_UI_LOG.append(msg)

    TK_BASE = "ctk"
except Exception:
    import tkinter as ctk  # type: ignore
    from tkinter import ttk  # type: ignore

    TK_BASE = "tk"

# načti .env hned při startu, aby byl OPENROUTER_API_KEY k dispozici
try:
    from dotenv import load_dotenv

    load_dotenv(override=True)
except Exception:
    pass

# unified padding step
P = 8

WidgetRef = Tuple[str, Any, str, Any]  # (path, widget, kind, orig_type)


class AppGUI:
    def __init__(self) -> None:
        self.root = ctk.CTk() if TK_BASE == "ctk" else ctk.Tk()  # type: ignore
        self.root.title("Final Cue Sheet Checker")

        self.settings_store = SettingsStore()
        self.settings = self.settings_store.ensure_exists()

        # UI baselines (window style se aplikuje později po inicializaci ui_queue)
        self.root.geometry(self.settings["ui"]["window_geometry"])
        # Shared fonts for CTk widgets (ttk uses tuple fonts below)
        if TK_BASE == "ctk":
            try:
                self.font_base = ctk.CTkFont(family="Segoe UI", size=13)
                self.font_heading = ctk.CTkFont(
                    family="Segoe UI", size=16, weight="bold"
                )
            except Exception:
                self.font_base = None  # type: ignore[assignment]
                self.font_heading = None  # type: ignore[assignment]
        try:
            self.base_font = (
                self.settings["ui"]["base_font_family"],
                self.settings["ui"]["base_font_size"],
            )
            self.heading_font = (
                self.settings["ui"]["base_font_family"],
                self.settings["ui"]["heading_font_size"],
                "bold",
            )
            style = ttk.Style(self.root)
            style.configure(
                "Treeview",
                rowheight=self.settings["ui"]["treeview_row_height"],
                font=self.base_font,
            )
            style.configure("Treeview.Heading", font=self.heading_font)
            # K12.5 Úklid po Notebooku - nepoužívej už styl TNotebook.Tab v CTk větvi
            if TK_BASE != "ctk":
                style.configure("TNotebook.Tab", font=self.base_font)
        except Exception:
            pass

        self.core = AppCore(self.settings_store, log_sink=self._log)

        try:
            style = ttk.Style(self.root)
            cur = style.theme_use()
            if cur in ("vista", "xpnative", "winnative", "default", "classic"):
                style.theme_use("clam")
                self._log(
                    f"ttk theme switched {cur!r} -> 'clam' to enable color styling"
                )
            else:
                self._log(f"ttk theme: {cur!r}")
        except Exception as e:
            self._log(f"ttk theme init failed: {e}")

        # K12.2 Nahraď ttk.Notebook za CTkTabview (pouze když TK_BASE == "ctk")
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        if TK_BASE == "ctk":
            self.nb = ctk.CTkTabview(self.root)
            self.nb.grid(row=0, column=0, sticky="nsew")
            for name in ("Results", "Settings", "Log"):
                self.nb.add(name)
            self.tab_results = self.nb.tab("Results")
            self.tab_settings = self.nb.tab("Settings")
            self.tab_log = self.nb.tab("Log")
        else:
            self.nb = ttk.Notebook(self.root)
            self.nb.grid(row=0, column=0, sticky="nsew")
            self.tab_results = ctk.Frame(self.nb)
            self.tab_settings = ctk.Frame(self.nb)
            self.tab_log = ctk.Frame(self.nb)
            self.nb.add(self.tab_results, text="Results")
            self.nb.add(self.tab_settings, text="Settings")
            self.nb.add(self.tab_log, text="Log")

        self._build_results_tab()
        self._build_files_and_settings_tab()  # sjednocené + SCROLL
        self._build_log_tab()

        # K12.4 Zavolej synchronizaci barev po vytvoření tabů a stromů
        self._sync_ttk_to_ctk_colors()

        self.selected_files: List[Path] = []
        self.page_results: Dict[str, List[PageResult]] = {}
        self.rows_all: List[Dict[str, Any]] = []
        self.is_busy: bool = False
        # Keep last 1–2 ribbon messages in memory to avoid widget reads
        self.ribbon_lines = deque(maxlen=2)
        self.ui_queue: "queue.Queue" = queue.Queue()
        self.root.after(
            self.settings["ui"]["ui_update_interval_ms"], self._process_ui_queue
        )

        # K12.1 Diagnostika po startu (po inicializaci ui_queue)
        self._log(f"UI backend: {TK_BASE}")
        try:
            if TK_BASE == "ctk":
                self._log(f"CTk appearance: {ctk.get_appearance_mode()}")
        except Exception:
            pass

        # Apply native Windows window style (po inicializaci ui_queue)
        try:
            style = self.settings.get("ui", {}).get("window_style", "mica")
            self._apply_window_style(style)
        except Exception as e:
            self._log(f"Window style initialization failed: {e}")

        # Flush any pre-init UI log messages (e.g. theme fallback) into the log
        try:
            if TK_BASE == "ctk":
                for line in globals().get("PREINIT_UI_LOG", []) or []:
                    self._log(line)
        except Exception:
            pass

        # Výběr záložky podle typu UI
        try:
            if TK_BASE == "ctk":
                self.nb.set("Results")
            else:
                self.nb.select(self.tab_results)
        except Exception:
            pass

    def _apply_window_style(self, style: str) -> None:
        if pywinstyles is None:
            self._log("pywinstyles not available; keeping default window style.")
            return

        # Validace stylu
        if style not in WINDOW_STYLE_CHOICES:
            self._log(f"Invalid window style '{style}', using 'mica' as fallback")
            style = "mica"

        try:
            pywinstyles.apply_style(self.root, style)

            # Pro některé styly aplikujeme barvy pouze pokud to dává smysl
            if style in ["mica", "acrylic", "dark"]:
                try:
                    pywinstyles.change_header_color(self.root, color="#00524d")
                    pywinstyles.change_title_color(self.root, color="white")
                except Exception as color_e:
                    self._log(
                        f"Failed to apply custom colors for style '{style}': {color_e}"
                    )

            # Vynutíme refresh okna pro lepší aplikaci stylu
            try:
                self.root.update_idletasks()
                self.root.update()
            except Exception:
                pass

            self._log(f"Window style applied: {style}")
        except Exception as e:
            self._log(f"Failed to apply window style '{style}': {e}")
            import traceback

            self._log(f"Full traceback: {traceback.format_exc()}")

    # K12.4 Sladění ttk.Treeview s CTk barvami
    def _sync_ttk_to_ctk_colors(self) -> None:
        """
        Sjednotí barvy ttk.Treeview/Heading s CTk tématem a přidá state mapy,
        aby hlavičky při hover/pressed nepřeblikávaly do světlé.
        """
        try:
            style = ttk.Style(self.root)

            # CTk paleta (Dark/Light podle CTk)
            tm = ctk.ThemeManager.theme
            mode = str(ctk.get_appearance_mode()).lower()
            idx = 1 if "dark" in mode else 0
            bg = tm["CTkFrame"]["fg_color"][idx]
            txt = tm["CTkLabel"]["text_color"][idx]
            sel = tm["CTkButton"]["hover_color"][idx]
            hd = tm["CTkFrame"]["fg_color"][idx]

            # Vlastní názvy stylů (nepřepisovat globální "Treeview")
            tv = "App.Treeview"
            tvh = "App.Treeview.Heading"

            style.configure(
                tv,
                background=bg,
                fieldbackground=bg,
                foreground=txt,
                borderwidth=0,
                relief="flat",
            )
            style.map(
                tv,
                background=[("selected", sel)],
                foreground=[("selected", txt)],
            )
            style.configure(
                tvh,
                background=hd,
                foreground=txt,
                borderwidth=0,
                relief="flat",
            )
            style.map(
                tvh,
                background=[("active", hd), ("pressed", hd), ("!active", hd)],
                foreground=[("active", txt), ("pressed", txt), ("!active", txt)],
            )

            # Aplikuj styl na existující stromy, pokud už jsou vytvořené
            if hasattr(self, "tree_sides"):
                try:
                    self.tree_sides.configure(style=tv)
                except Exception:
                    pass
            if hasattr(self, "tree_details"):
                try:
                    self.tree_details.configure(style=tv)
                except Exception:
                    pass
        except Exception as e:
            self._log(f"TTK color sync failed: {e}")

    # ---------- Results ----------
    def _build_results_tab(self) -> None:
        frm = self.tab_results
        frm.grid_columnconfigure(0, weight=1)

        bar = ctk.CTkFrame(frm) if TK_BASE == "ctk" else ctk.Frame(frm)
        bar.grid(row=0, column=0, sticky="ew", padx=(P, P), pady=(P, P // 2))
        bar.grid_columnconfigure(5, weight=1)

        # K12.3 Filter v Results toolbaru - převod ttk → CTk
        if TK_BASE == "ctk":
            filter_label = ctk.CTkLabel(bar, text="Filter")
            self.cmb_filter = ctk.CTkComboBox(
                bar,
                values=["All", "OK", "Mismatch"],
                command=lambda _v: self._refresh_results_tree(),
            )
            self.cmb_filter.set("All")
        else:
            filter_label = ttk.Label(bar, text="Filter")
            self.cmb_filter = ttk.Combobox(
                bar, values=["All", "OK", "Mismatch"], state="readonly"
            )
            self.cmb_filter.current(0)
            self.cmb_filter.bind(
                "<<ComboboxSelected>>", lambda e: self._refresh_results_tree()
            )
        filter_label.grid(row=0, column=0, padx=(0, 6))
        self.cmb_filter.grid(row=0, column=1)

        self.btn_run = (
            ctk.CTkButton(bar, text="Run Analysis", command=self._run_analyze)
            if TK_BASE == "ctk"
            else ctk.Button(bar, text="Run Analysis", command=self._run_analyze)
        )
        self.btn_run.grid(row=0, column=2, padx=8)
        if TK_BASE == "ctk" and getattr(self, "font_base", None):
            try:
                self.btn_run.configure(font=self.font_base)
            except Exception:
                pass
        self.btn_export = (
            ctk.CTkButton(bar, text="Export JSON", command=self._export_selected)
            if TK_BASE == "ctk"
            else ctk.Button(bar, text="Export JSON", command=self._export_selected)
        )
        self.btn_export.grid(row=0, column=3, padx=8)
        if TK_BASE == "ctk" and getattr(self, "font_base", None):
            try:
                self.btn_export.configure(font=self.font_base)
            except Exception:
                pass

        # Status label (visible run feedback)
        try:
            self.status_var = ctk.StringVar(value="Idle")  # type: ignore[attr-defined]
        except Exception:
            self.status_var = None  # type: ignore[assignment]
        self.lbl_status = (
            (
                ctk.CTkLabel(bar, textvariable=self.status_var)
                if TK_BASE == "ctk"
                else ctk.Label(bar, textvariable=self.status_var)
            )
            if self.status_var is not None
            else (
                ctk.CTkLabel(bar, text="Idle")
                if TK_BASE == "ctk"
                else ctk.Label(bar, text="Idle")
            )
        )
        self.lbl_status.grid(row=0, column=5, padx=(8, 0), sticky="e")
        if TK_BASE == "ctk" and getattr(self, "font_base", None):
            try:
                self.lbl_status.configure(font=self.font_base)
            except Exception:
                pass

        # Content container grows with window; children use unified spacing
        content = ctk.CTkFrame(frm) if TK_BASE == "ctk" else ctk.Frame(frm)
        content.grid(row=1, column=0, sticky="nsew", padx=(P, P), pady=(P, P))
        frm.grid_rowconfigure(1, weight=1)
        content.grid_columnconfigure(0, weight=1)

        self.txt_ribbon = (
            ctk.CTkTextbox(content, height=44)
            if TK_BASE == "ctk"
            else ctk.Text(content, height=2)
        )
        self.txt_ribbon.grid(row=0, column=0, sticky="ew", padx=(P, P), pady=(P, 0))
        self.txt_ribbon.configure(state="disabled")

        self.tree_sides = ttk.Treeview(
            content,
            columns=("open", "proj_side", "status", "summary"),
            show="headings",
            height=12,
        )
        try:
            self.tree_sides.configure(style="App.Treeview")
        except Exception:
            pass
        for col, txt, w in (
            ("open", "", 34),
            ("proj_side", "Project/Side", 420),
            ("status", "Status", 100),
            ("summary", "Summary", 500),
        ):
            self.tree_sides.heading(col, text=txt)
            # Folder icon column centered, others left aligned
            anchor = "center" if col == "open" else "w"
            self.tree_sides.column(
                col, width=w, anchor=anchor, stretch=False if col == "open" else True
            )
        self.tree_sides.grid(row=1, column=0, sticky="nsew", padx=(P, P), pady=(P, 0))
        content.grid_rowconfigure(1, weight=1)
        self.tree_sides.bind(
            "<<TreeviewSelect>>", lambda e: self._update_details_from_selection()
        )
        # Click handler for the folder icon column
        self.tree_sides.bind("<Button-1>", self._on_tree_sides_click)

        # K12.3 Nápisy (Labels) - převod ttk → CTk
        track_details_label = (
            ctk.CTkLabel(content, text="Track details")
            if TK_BASE == "ctk"
            else ttk.Label(content, text="Track details")
        )
        track_details_label.grid(row=2, column=0, sticky="w", padx=(P, P), pady=(P, 0))
        self.tree_details = ttk.Treeview(
            content, columns=("title", "side", "num", "dur", "secs"), show="headings"
        )
        try:
            self.tree_details.configure(style="App.Treeview")
        except Exception:
            pass
        for col, txt, w in (
            ("title", "Track", 520),
            ("side", "Side", 80),
            ("num", "No.", 80),
            ("dur", "Length (mm:ss)", 140),
            ("secs", "Length (sec)", 120),
        ):
            self.tree_details.heading(col, text=txt)
            self.tree_details.column(col, width=w, anchor="w")
        self.tree_details.grid(row=3, column=0, sticky="nsew", padx=(P, P), pady=(P, P))
        content.grid_rowconfigure(3, weight=1)

    def _set_busy_ui(self, is_busy: bool) -> None:
        self.is_busy = is_busy
        try:
            state = "disabled" if is_busy else "normal"
            if hasattr(self, "btn_run"):
                self.btn_run.configure(state=state)
            if hasattr(self, "btn_export"):
                self.btn_export.configure(state=state)
        except Exception:
            # Best-effort; avoid crashing UI if widget type differs
            pass

    # ---------- Settings (Files + dynamic form in scroll) ----------
    def _build_files_and_settings_tab(self) -> None:
        outer = self.tab_settings
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(0, weight=1)

        # Scrollable area pro settings
        container = ctk.CTkFrame(outer) if TK_BASE == "ctk" else ctk.Frame(outer)
        container.grid(row=0, column=0, sticky="nsew", padx=(P, P), pady=(P, P))
        container.grid_columnconfigure(0, weight=1)
        container.grid_rowconfigure(0, weight=1)

        self.settings_canvas = (
            ctk.CTkCanvas(container, highlightthickness=0)
            if TK_BASE == "ctk"
            else ctk.Canvas(container, highlightthickness=0)
        )
        self.settings_canvas.grid(row=0, column=0, sticky="nsew")

        # K12.3 Scroll bar ve Settings - převod ttk → CTk
        vscroll = (
            ctk.CTkScrollbar(container, command=self.settings_canvas.yview)
            if TK_BASE == "ctk"
            else ttk.Scrollbar(
                container, orient="vertical", command=self.settings_canvas.yview
            )
        )
        vscroll.grid(row=0, column=1, sticky="ns")
        self.settings_canvas.configure(yscrollcommand=vscroll.set)
        # Scope wheel scrolling only to the settings canvas
        self.settings_canvas.bind(
            "<MouseWheel>",
            lambda e: self.settings_canvas.yview_scroll(
                -1 if e.delta > 0 else 1, "units"
            ),
        )

        self.settings_inner = (
            ctk.CTkFrame(self.settings_canvas)
            if TK_BASE == "ctk"
            else ctk.Frame(self.settings_canvas)
        )
        # Keep a handle to the inner window so we can set its width to canvas
        self._settings_inner_win = self.settings_canvas.create_window(
            (0, 0), window=self.settings_inner, anchor="nw"
        )
        self.settings_inner.bind(
            "<Configure>",
            lambda e: self.settings_canvas.configure(
                scrollregion=self.settings_canvas.bbox("all")
            ),
        )
        # Make inner frame match canvas width to avoid large white space
        self.settings_canvas.bind(
            "<Configure>",
            lambda e: self.settings_canvas.itemconfigure(
                self._settings_inner_win, width=self.settings_canvas.winfo_width()
            ),
        )

        self._build_settings_form(self.settings_inner)

    def _build_settings_form(self, host) -> None:
        host.grid_columnconfigure(1, weight=1)
        self.widgets: List[WidgetRef] = []

        def add_field(path: str, value: Any, row: int) -> int:
            # K12.3 V _build_settings_form u labelu změň
            label = (
                ctk.CTkLabel(host, text=path)
                if TK_BASE == "ctk"
                else ttk.Label(host, text=path)
            )
            label.grid(row=row, column=0, padx=(P, P), pady=(P, 0), sticky="w")
            orig_type = type(value).__name__

            # Special case: ui.window_style combobox
            if path == "ui.window_style":
                if TK_BASE == "ctk":
                    cb = ctk.CTkComboBox(host, values=WINDOW_STYLE_CHOICES)
                    cb.set(self.settings.get("ui", {}).get("window_style", "mica"))
                else:
                    cb = ttk.Combobox(
                        host, values=WINDOW_STYLE_CHOICES, state="readonly"
                    )
                    try:
                        cur = str(
                            self.settings.get("ui", {}).get("window_style", "mica")
                        )
                        if cur in WINDOW_STYLE_CHOICES:
                            cb.current(WINDOW_STYLE_CHOICES.index(cur))
                    except Exception:
                        pass
                cb.grid(row=row, column=1, padx=(P, P), pady=(P, 0), sticky="ew")
                self.widgets.append((path, cb, "combo", orig_type))
                return row + 1

            # dlouhé texty (prompts) nechť mají větší text box
            if isinstance(value, str) and (
                len(value) > 120 or "prompt" in path or "instructions" in path
            ):
                tb = (
                    ctk.CTkTextbox(host, height=180)
                    if TK_BASE == "ctk"
                    else ctk.Text(host, height=10)
                )
                tb.grid(row=row, column=1, padx=(P, P), pady=(P, 0), sticky="nsew")
                if TK_BASE == "ctk":
                    tb.insert("0.0", value)
                else:
                    tb.insert("1.0", value)
                self.widgets.append((path, tb, "text", orig_type))
                return row + 1

            if isinstance(value, (list, dict)):
                tb = (
                    ctk.CTkTextbox(host, height=120)
                    if TK_BASE == "ctk"
                    else ctk.Text(host, height=7)
                )
                tb.grid(row=row, column=1, padx=(P, P), pady=(P, 0), sticky="nsew")
                txt = json.dumps(value, ensure_ascii=False, indent=2)
                if TK_BASE == "ctk":
                    tb.insert("0.0", txt)
                else:
                    tb.insert("1.0", txt)
                self.widgets.append((path, tb, "json", orig_type))
                return row + 1

            if isinstance(value, bool):
                var = ctk.BooleanVar(value=value) if TK_BASE == "ctk" else ctk.BooleanVar(value=value)  # type: ignore
                widget = (
                    ctk.CTkCheckBox(host, text="", variable=var)
                    if TK_BASE == "ctk"
                    else ctk.Checkbutton(host, text="", variable=var)
                )
                widget.grid(row=row, column=1, padx=(P, P), pady=(P, 0), sticky="w")
                self.widgets.append((path, var, "bool", orig_type))
                return row + 1

            ent = ctk.CTkEntry(host) if TK_BASE == "ctk" else ctk.Entry(host)
            ent.grid(row=row, column=1, padx=(P, P), pady=(P, 0), sticky="ew")
            ent.insert(0, str(value))
            self.widgets.append((path, ent, "entry", orig_type))
            return row + 1

        def get_by_path(d: Dict[str, Any], path: str) -> Any:
            cur: Any = d
            for p in path.split("."):
                if not isinstance(cur, dict):
                    return None
                cur = cur.get(p)
            return cur

        # Only render allowlisted keys, grouped by known sections
        groups = ["input", "export", "extract", "llm", "prompts", "ui"]
        r = 0
        for g in groups:
            keys = [k for k in sorted(SCHEMA_ALLOWLIST) if k.startswith(f"{g}.")]
            for path in keys:
                val = get_by_path(self.settings, path)
                if val is not None:
                    r = add_field(path, val, r)

        btns = ctk.CTkFrame(host) if TK_BASE == "ctk" else ctk.Frame(host)
        btns.grid(row=r, column=0, columnspan=2, sticky="w", padx=(P, P), pady=(P, P))
        btn_save = (
            ctk.CTkButton(btns, text="Save Settings", command=self._save_settings)
            if TK_BASE == "ctk"
            else ctk.Button(btns, text="Save Settings", command=self._save_settings)
        )
        btn_save.pack(side="left", padx=6)
        if TK_BASE == "ctk" and getattr(self, "font_base", None):
            try:
                btn_save.configure(font=self.font_base)
            except Exception:
                pass
        btn_reload = (
            ctk.CTkButton(btns, text="Reload", command=self._reload_settings)
            if TK_BASE == "ctk"
            else ctk.Button(btns, text="Reload", command=self._reload_settings)
        )
        btn_reload.pack(side="left", padx=6)
        if TK_BASE == "ctk" and getattr(self, "font_base", None):
            try:
                btn_reload.configure(font=self.font_base)
            except Exception:
                pass

    # ---------- Log ----------
    def _build_log_tab(self) -> None:
        frm = self.tab_log
        frm.grid_rowconfigure(0, weight=1)
        frm.grid_columnconfigure(0, weight=1)
        self.txt_log = ctk.CTkTextbox(frm) if TK_BASE == "ctk" else ctk.Text(frm)
        self.txt_log.grid(row=0, column=0, sticky="nsew", padx=(P, P), pady=(P, P))

    # ---------- Actions ----------
    def _scan_dir(self) -> None:
        path = Path(self.settings.get("input", {}).get("default_dir", "")).expanduser()
        files = (
            sorted([p for p in path.glob("*.pdf")])
            if path.exists() and path.is_dir()
            else []
        )
        self.selected_files = files
        self._log(f"Loaded {len(files)} PDFs from: {path}")

    def _add_path(self) -> None:
        p = Path(self.ent_add.get()).expanduser()
        if p.exists() and p.suffix.lower() == ".pdf":
            if p not in self.selected_files:
                self.selected_files.append(p)
                self._log(f"Added file: {p}")
        else:
            self._log("Path is not a valid PDF or does not exist.")

    def _run_analyze(self) -> None:
        # prevent parallel runs
        if getattr(self, "is_busy", False):
            self._log("Analysis already running – ignored.")
            return

        if not self.selected_files:
            self._scan_dir()
        if not self.selected_files:
            self._log("No PDFs to analyze.")
            return

        # immediately disable controls in UI thread + show status
        self._set_busy_ui(True)
        self.ui_queue.put(("status", "Analyzing…"))

        def worker():
            try:
                self.page_results.clear()
                self.rows_all = []
                for f in self.selected_files:
                    self._log(f"Processing: {f.name}")
                    # Použijeme nové rozhraní analyze_document
                    agg_result = self.core.analyze_document(f)

                    # Pro zpětnou kompatibilitu s GUI převedeme na starý formát
                    if agg_result.success:
                        # Vytvoříme PageResult s export daty pro GUI
                        page_result = PageResult(
                            page_index=0,
                            success=True,
                            duration_s=agg_result.duration_s,
                            export={
                                "source_file": agg_result.source_file,
                                "path_id": f"{agg_result.source_file}#ALL",
                                "tracks": agg_result.tracks,
                                "side_durations": agg_result.side_durations,
                            },
                        )
                        res = [page_result]
                    else:
                        # Chyba - vytvoříme PageResult s chybou
                        res = [
                            PageResult(
                                page_index=-1,
                                success=False,
                                duration_s=agg_result.duration_s,
                                error=agg_result.error,
                            )
                        ]

                    self.page_results[f.name] = res
                    self.ui_queue.put(("results_update", f.name, res))
                    if (
                        bool(self.settings.get("export", {}).get("auto", True))
                        and agg_result.success
                    ):
                        for w in self.core.export_aggregated_results(f, agg_result):
                            self._log(f"Exported: {w}")
                self._log("Done.")
            except Exception as e:
                # Zachytíme kritické chyby a pošleme je do UI
                tb_str = traceback.format_exc()
                self._log(f"CRITICAL ERROR during analysis:\n{tb_str}")
                self.ui_queue.put(("analysis_failed", str(e), tb_str))
            finally:
                # always signal completion back to UI thread
                self.ui_queue.put(("analysis_done",))

        threading.Thread(target=worker, daemon=True).start()

    def _export_selected(self) -> None:
        if getattr(self, "is_busy", False):
            self._log("Export is disabled during analysis.")
            return
        sel = self.tree_sides.selection()
        name_to_path = {p.name: p for p in self.selected_files}

        if not sel:
            for fname, res in self.page_results.items():
                p = name_to_path.get(fname)
                if not p:
                    continue
                # Převedeme na nové rozhraní a použijeme novou export metodu
                if res and res[0].success:
                    agg_result = self._page_result_to_aggregated(res[0], fname)
                    for w in self.core.export_aggregated_results(p, agg_result):
                        self._log(f"Exported: {w}")
                else:
                    # Fallback na staré rozhraní pro neúspěšné výsledky
                    for w in self.core.export_results(p, res):
                        self._log(f"Exported: {w}")
            return

        files_to_export: Dict[str, bool] = {}
        for iid in sel:
            row = next((r for r in self.rows_all if r.get("_iid") == iid), None)
            if row:
                files_to_export.setdefault(row["file"], True)
        for fname in files_to_export:
            p = name_to_path.get(fname)
            if not p:
                self._log(f"Original file for {fname} not found – skipped.")
                continue
            res = self.page_results.get(fname, [])
            # Převedeme na nové rozhraní a použijeme novou export metodu
            if res and res[0].success:
                agg_result = self._page_result_to_aggregated(res[0], fname)
                for w in self.core.export_aggregated_results(p, agg_result):
                    self._log(f"Exported: {w}")
            else:
                # Fallback na staré rozhraní pro neúspěšné výsledky
                for w in self.core.export_results(p, res):
                    self._log(f"Exported: {w}")

    # ---------- Table pop ----------
    def _update_overview_row(self, fname: str, res: List[PageResult]) -> None:
        self._add_rows_for_file(fname, res)
        self._refresh_results_tree()

    def _add_rows_for_file(self, fname: str, res: List[PageResult]) -> None:
        for r in res:
            if not r.success or not r.export:
                continue
            exp = r.export
            sides = self._unique_sides(exp)
            for side in sides:
                status, summary = self._side_status_and_summary(exp, side)
                row = {
                    "proj_side": f"{fname} - Side {side}",
                    "status": status,
                    "summary": summary,
                    "file": fname,
                    "page_index": r.page_index,
                    "side": side,
                    "export": exp,
                }
                self.rows_all.append(row)

    def _unique_sides(self, export: Dict[str, Any]) -> List[str]:
        sides: List[str] = []
        for t in export.get("tracks", []) or []:
            s = str(t.get("side") or "").strip()
            if s and s not in sides:
                sides.append(s)
        return sides

    def _side_status_and_summary(
        self, export: Dict[str, Any], side: str
    ) -> tuple[str, str]:
        tr = [
            t
            for t in export.get("tracks", [])
            if (str(t.get("side") or "").strip()) == side
        ]
        sum_sec = sum(int(t.get("duration_seconds", 0) or 0) for t in tr)
        expect_mmss = (export.get("side_durations", {}) or {}).get(side)

        def mmss_to_sec(s: str) -> int:
            try:
                parts = [int(x) for x in str(s).split(":")]
                if len(parts) == 3:
                    return parts[0] * 3600 + parts[1] * 60 + parts[2]
                if len(parts) == 2:
                    return parts[0] * 60 + parts[1]
            except Exception:
                pass
            return 0

        def sec_to_mmss(x: int) -> str:
            return f"{x//60:02d}:{x%60:02d}"

        status = (
            "OK"
            if (expect_mmss and sum_sec == mmss_to_sec(expect_mmss)) or not expect_mmss
            else "Mismatch"
        )
        return status, sec_to_mmss(sum_sec)

    def _refresh_results_tree(self) -> None:
        for iid in getattr(self, "tree_sides").get_children():
            self.tree_sides.delete(iid)
        flt = self.cmb_filter.get() if hasattr(self, "cmb_filter") else "All"
        for row in self.rows_all:
            if flt in ("OK", "Mismatch") and row["status"] != flt:
                continue
            # Add a folder glyph to the first column to open the source PDF
            open_glyph = "📂"
            iid = self.tree_sides.insert(
                "",
                "end",
                values=(open_glyph, row["proj_side"], row["status"], row["summary"]),
            )
            row["_iid"] = iid

    def _on_tree_sides_click(self, event) -> None:
        try:
            region = self.tree_sides.identify_region(event.x, event.y)
            if region != "cell":
                return
            col = self.tree_sides.identify_column(event.x)
            # '#1' corresponds to the first defined column -> our 'open' column
            if col != "#1":
                return
            iid = self.tree_sides.identify_row(event.y)
            if not iid:
                return
            row = next((r for r in self.rows_all if r.get("_iid") == iid), None)
            if not row:
                return
            name_to_path = {p.name: p for p in self.selected_files}
            p = name_to_path.get(row.get("file", ""))
            if not p:
                self._log("Original PDF path not found for row.")
                return
            if not p.exists():
                self._log(f"PDF does not exist: {p}")
                return
            try:
                # Windows native open
                if hasattr(os, "startfile"):
                    os.startfile(str(p))  # type: ignore[attr-defined]
                    return
            except Exception as e:
                self._log(f"os.startfile failed: {e}")
            try:
                import webbrowser

                webbrowser.open(str(p))
            except Exception as e:
                self._log(f"Failed to open PDF: {e}")
        except Exception as e:
            try:
                self._log(f"Open-click handler failed: {e}\n{traceback.format_exc()}")
            except Exception:
                pass

    def _update_details_from_selection(self) -> None:
        sel = self.tree_sides.selection()
        if not sel:
            return
        iid = sel[0]
        row = next((r for r in self.rows_all if r.get("_iid") == iid), None)
        if not row:
            return
        exp = row["export"]
        side = row["side"]
        for iid2 in self.tree_details.get_children():
            self.tree_details.delete(iid2)
        for t in exp.get("tracks", []) or []:
            if (str(t.get("side") or "").strip()) == side:
                self.tree_details.insert(
                    "",
                    "end",
                    values=(
                        t.get("title"),
                        side,
                        t.get("position"),
                        t.get("duration_formatted"),
                        t.get("duration_seconds"),
                    ),
                )

    # ---------- Settings save/load ----------
    def _save_settings(self) -> None:
        s = self.settings_store.load()

        def set_by_path(d: Dict[str, Any], path: str, value: Any) -> None:
            parts = path.split(".")
            cur = d
            for p in parts[:-1]:
                cur = cur.setdefault(p, {})
            cur[parts[-1]] = value

        for path, widget, kind, orig_type in getattr(self, "widgets", []):
            try:
                if kind == "bool":
                    val = bool(widget.get())
                elif kind == "entry":
                    raw = widget.get()
                    if orig_type == "int":
                        try:
                            val = int(raw)
                        except (TypeError, ValueError) as e:
                            self._highlight_error(widget)
                            self._log(
                                f"Invalid integer for {path}: {e}\n{traceback.format_exc()}"
                            )
                            continue
                    elif orig_type == "float":
                        try:
                            val = float(raw)
                        except (TypeError, ValueError) as e:
                            self._highlight_error(widget)
                            self._log(
                                f"Invalid float for {path}: {e}\n{traceback.format_exc()}"
                            )
                            continue
                    else:
                        val = str(raw)
                elif kind == "text":
                    val = (
                        widget.get("0.0", "end").strip()
                        if TK_BASE == "ctk"
                        else widget.get("1.0", "end").strip()
                    )
                elif kind == "json":
                    raw = (
                        widget.get("0.0", "end").strip()
                        if TK_BASE == "ctk"
                        else widget.get("1.0", "end").strip()
                    )
                    try:
                        val = (
                            json.loads(raw)
                            if raw
                            else ([] if orig_type == "list" else {})
                        )
                    except json.JSONDecodeError as e:
                        self._highlight_error(widget)
                        self._log(
                            f"Invalid JSON for {path}: {e}\n{traceback.format_exc()}"
                        )
                        continue
                elif kind == "combo":
                    try:
                        val = str(widget.get())
                    except Exception:
                        self._highlight_error(widget)
                        self._log(f"Cannot read combo value for {path}")
                        continue
                else:
                    continue
                set_by_path(s, path, val)
            except Exception as e:
                # Catch-all with traceback and best-effort highlight
                if kind in ("entry", "text", "json"):
                    self._highlight_error(widget)
                self._log(
                    f"Error processing field {path}: {e}\n{traceback.format_exc()}"
                )

        self.settings_store.save(s)
        if getattr(self.settings_store, "last_removed_keys", []):
            removed = self.settings_store.last_removed_keys
            self._log(f"Removed {len(removed)} unused keys: [{', '.join(removed)}]")
        self.settings = s
        self.core.settings = s
        self._apply_ui_settings()
        try:
            new_style = self.settings.get("ui", {}).get("window_style", "mica")
            self._apply_window_style(new_style)
        except Exception as e:
            self._log(f"Failed to apply window style from settings: {e}")
        # K12.4 Zavolej synchronizaci barev po uložení nastavení
        self._sync_ttk_to_ctk_colors()
        self._log("Settings saved and applied.")

    def _reload_settings(self) -> None:
        self.settings = self.settings_store.load()
        # If load pruned anything, persist and log audit
        if getattr(self.settings_store, "last_removed_keys", []):
            self.settings_store.save(self.settings)
            removed = self.settings_store.last_removed_keys
            self._log(f"Removed {len(removed)} unused keys: [{', '.join(removed)}]")
        self._log("Settings reloaded.")

    def _apply_ui_settings(self) -> None:
        ui = self.settings["ui"]
        self.root.geometry(ui["window_geometry"])
        self.base_font = (ui["base_font_family"], ui["base_font_size"])
        self.heading_font = (ui["base_font_family"], ui["heading_font_size"], "bold")
        try:
            style = ttk.Style(self.root)
            style.configure(
                "Treeview", rowheight=ui["treeview_row_height"], font=self.base_font
            )
            style.configure("Treeview.Heading", font=self.heading_font)
            # K12.5 Úklid po Notebooku - nepoužívej už styl TNotebook.Tab v CTk větvi
            if TK_BASE != "ctk":
                style.configure("TNotebook.Tab", font=self.base_font)
        except Exception:
            pass

        # K12.4 Zavolej synchronizaci barev po nastavení fontů/rowheight
        self._sync_ttk_to_ctk_colors()

    # ---------- Log pump ----------
    def _log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        try:
            q = getattr(self, "ui_queue", None)
            if q is not None:
                q.put(("log", line))
        except Exception:
            pass
        print(line, end="")

    def _process_ui_queue(self) -> None:
        try:
            while True:
                kind, *payload = self.ui_queue.get_nowait()
                if kind == "log":
                    (line,) = payload
                    if hasattr(self, "txt_log"):
                        self.txt_log.insert("end", line)
                        self.txt_log.see("end")
                    try:
                        if hasattr(self, "txt_ribbon"):
                            # Update ribbon from in-memory deque (no full read)
                            self.ribbon_lines.append(line.strip())
                            text = "\n".join([ln for ln in self.ribbon_lines if ln])
                            self.txt_ribbon.configure(state="normal")
                            self.txt_ribbon.delete("1.0", "end")
                            self.txt_ribbon.insert("end", text)
                            self.txt_ribbon.see("end")
                            self.txt_ribbon.configure(state="disabled")
                    except Exception:
                        self._log(f"Ribbon update failed.\n{traceback.format_exc()}")
                elif kind == "results_update":
                    fname, res = payload
                    self._update_overview_row(fname, res)
                elif kind == "status":
                    (text,) = payload
                    try:
                        if hasattr(self, "status_var") and self.status_var is not None:
                            self.status_var.set(str(text))  # type: ignore[call-arg]
                    except Exception:
                        self._log(f"Status update failed.\n{traceback.format_exc()}")
                elif kind == "analysis_failed":
                    # Zpracování kritické chyby z worker vlákna
                    error_msg, tb_str = payload
                    self._log(f"CRITICAL ERROR during analysis:\n{tb_str}")
                    self._set_busy_ui(False)  # Odblokuj UI i při chybě
                    try:
                        if hasattr(self, "status_var") and self.status_var is not None:
                            self.status_var.set(f"Error: {error_msg}")  # type: ignore[call-arg]
                    except Exception:
                        self._log(
                            f"Status error update failed.\n{traceback.format_exc()}"
                        )
                    # Zobrazíme modální dialog uživateli
                    self._show_error_dialog(
                        "Analysis Failed",
                        f"A critical error occurred during analysis:\n\n{error_msg}",
                    )
                elif kind == "analysis_done":
                    # flip busy flag and re-enable controls
                    self._set_busy_ui(False)
                    try:
                        if hasattr(self, "status_var") and self.status_var is not None:
                            self.status_var.set("Idle")  # type: ignore[call-arg]
                    except Exception:
                        self._log(f"Status reset failed.\n{traceback.format_exc()}")
        except queue.Empty:
            pass
        finally:
            self.root.after(
                self.settings["ui"]["ui_update_interval_ms"], self._process_ui_queue
            )

    # ---------- UI helpers ----------
    def _highlight_error(self, widget: Any | None) -> None:
        """Visually highlight a widget with an error, then restore.

        - Tk widgets: change background color briefly.
        - CTk widgets: try border_color or fg_color, best-effort.
        """
        if widget is None:
            return
        try:
            if TK_BASE == "tk":
                try:
                    orig = widget.cget("background")
                    widget.configure(background="#ffe5e5")
                    self.root.after(1200, lambda: widget.configure(background=orig))
                except Exception:
                    pass
            else:
                restored: dict[str, Any] = {}
                try:
                    try:
                        restored["border_color"] = widget.cget("border_color")  # type: ignore[call-arg]
                    except Exception:
                        pass
                    try:
                        widget.configure(border_color="#ff6666")  # type: ignore[call-arg]
                    except Exception:
                        try:
                            restored["fg_color"] = widget.cget("fg_color")  # type: ignore[call-arg]
                        except Exception:
                            pass
                        try:
                            widget.configure(fg_color="#271111")  # type: ignore[call-arg]
                        except Exception:
                            pass

                    def _restore() -> None:
                        try:
                            if "border_color" in restored:
                                widget.configure(border_color=restored["border_color"])  # type: ignore[call-arg]
                            if "fg_color" in restored:
                                widget.configure(fg_color=restored["fg_color"])  # type: ignore[call-arg]
                        except Exception:
                            pass

                    self.root.after(1200, _restore)
                except Exception:
                    pass
            try:
                widget.focus_set()
            except Exception:
                pass
        except Exception:
            pass

    def _page_result_to_aggregated(
        self, page_result: PageResult, filename: str
    ) -> AggregatedResult:
        """Převede PageResult zpět na AggregatedResult pro nové rozhraní."""
        if not page_result.success or not page_result.export:
            return AggregatedResult(
                source_file=filename,
                tracks=[],
                side_durations={},
                success=False,
                duration_s=page_result.duration_s,
                error=page_result.error,
            )

        export = page_result.export
        return AggregatedResult(
            source_file=export.get("source_file", filename),
            tracks=export.get("tracks", []),
            side_durations=export.get("side_durations", {}),
            success=True,
            duration_s=page_result.duration_s,
        )

    def _show_error_dialog(self, title: str, message: str) -> None:
        """Zobrazí modální dialog s chybovou zprávou uživateli."""
        try:
            # Import tkinter.messagebox pro zobrazení chyby
            from tkinter import messagebox

            messagebox.showerror(title, message)
        except Exception as e:
            # Fallback - pokud se nepodaří zobrazit dialog, aspoň zalogujeme
            self._log(f"Failed to show error dialog: {e}")
            self._log(f"Original error - {title}: {message}")

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:  # pragma: no cover
    AppGUI().run()


if __name__ == "__main__":  # pragma: no cover
    main()
