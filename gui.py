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
from typing import Any, Dict, List, Tuple

try:
    import customtkinter as ctk
    from tkinter import ttk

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

from settings_store import SettingsStore
from app import AppCore, PageResult

WidgetRef = Tuple[str, Any, str, Any]  # (path, widget, kind, orig_type)


class AppGUI:
    def __init__(self) -> None:
        self.root = ctk.CTk() if TK_BASE == "ctk" else ctk.Tk()  # type: ignore
        self.root.title("Final Cue Sheet Checker")

        self.settings_store = SettingsStore()
        self.settings = self.settings_store.ensure_exists()

        # UI baselines
        self.root.geometry(self.settings["ui"]["window_geometry"])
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
            style.configure("TNotebook.Tab", font=self.base_font)
        except Exception:
            pass

        self.core = AppCore(self.settings_store, log_sink=self._log)

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True)
        self.tab_results = (
            ctk.CTkFrame(self.nb) if TK_BASE == "ctk" else ctk.Frame(self.nb)
        )
        self.tab_settings = (
            ctk.CTkFrame(self.nb) if TK_BASE == "ctk" else ctk.Frame(self.nb)
        )
        self.tab_log = ctk.CTkFrame(self.nb) if TK_BASE == "ctk" else ctk.Frame(self.nb)
        self.nb.add(self.tab_results, text="Results")
        self.nb.add(self.tab_settings, text="Settings")
        self.nb.add(self.tab_log, text="Log")

        self._build_results_tab()
        self._build_files_and_settings_tab()  # sjednocené + SCROLL
        self._build_log_tab()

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
        self.nb.select(self.tab_results)

    # ---------- Results ----------
    def _build_results_tab(self) -> None:
        frm = self.tab_results
        frm.grid_columnconfigure(0, weight=1)

        bar = ctk.CTkFrame(frm) if TK_BASE == "ctk" else ctk.Frame(frm)
        bar.grid(row=0, column=0, sticky="ew", padx=8, pady=6)
        bar.grid_columnconfigure(5, weight=1)

        self.cmb_filter = ttk.Combobox(
            bar, values=["All", "OK", "Mismatch"], state="readonly"
        )
        self.cmb_filter.current(0)
        ttk.Label(bar, text="Filter").grid(row=0, column=0, padx=(0, 6))
        self.cmb_filter.grid(row=0, column=1)
        self.cmb_filter.bind(
            "<<ComboboxSelected>>", lambda e: self._refresh_results_tree()
        )

        self.btn_run = (
            ctk.CTkButton(bar, text="Run Analysis", command=self._run_analyze)
            if TK_BASE == "ctk"
            else ctk.Button(bar, text="Run Analysis", command=self._run_analyze)
        )
        self.btn_run.grid(row=0, column=2, padx=8)
        self.btn_export = (
            ctk.CTkButton(bar, text="Export JSON", command=self._export_selected)
            if TK_BASE == "ctk"
            else ctk.Button(bar, text="Export JSON", command=self._export_selected)
        )
        self.btn_export.grid(row=0, column=3, padx=8)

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

        self.txt_ribbon = (
            ctk.CTkTextbox(frm, height=44)
            if TK_BASE == "ctk"
            else ctk.Text(frm, height=2)
        )
        self.txt_ribbon.grid(row=1, column=0, sticky="ew", padx=8, pady=(4, 6))
        self.txt_ribbon.configure(state="disabled")

        self.tree_sides = ttk.Treeview(
            frm, columns=("proj_side", "status", "summary"), show="headings", height=12
        )
        for col, txt, w in (
            ("proj_side", "Project/Side", 420),
            ("status", "Status", 100),
            ("summary", "Summary", 500),
        ):
            self.tree_sides.heading(col, text=txt)
            self.tree_sides.column(col, width=w, anchor="w")
        self.tree_sides.grid(row=2, column=0, sticky="nsew", padx=8, pady=4)
        frm.grid_rowconfigure(2, weight=1)
        self.tree_sides.bind(
            "<<TreeviewSelect>>", lambda e: self._update_details_from_selection()
        )

        ttk.Label(frm, text="Track details").grid(row=3, column=0, sticky="w", padx=8)
        self.tree_details = ttk.Treeview(
            frm, columns=("title", "side", "num", "dur", "secs"), show="headings"
        )
        for col, txt, w in (
            ("title", "Track", 520),
            ("side", "Side", 80),
            ("num", "No.", 80),
            ("dur", "Length (mm:ss)", 140),
            ("secs", "Length (sec)", 120),
        ):
            self.tree_details.heading(col, text=txt)
            self.tree_details.column(col, width=w, anchor="w")
        self.tree_details.grid(row=4, column=0, sticky="nsew", padx=8, pady=6)
        frm.grid_rowconfigure(4, weight=1)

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
        outer.grid_rowconfigure(1, weight=1)

        # Files: minimalistické (bez velkého textboxu)
        files_bar = ctk.CTkFrame(outer) if TK_BASE == "ctk" else ctk.Frame(outer)
        files_bar.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        files_bar.grid_columnconfigure(1, weight=1)

        ttk.Label(files_bar, text="Directory with PDFs:").grid(
            row=0, column=0, padx=6, pady=4, sticky="w"
        )
        self.ent_dir = (
            ctk.CTkEntry(files_bar) if TK_BASE == "ctk" else ctk.Entry(files_bar)
        )
        self.ent_dir.grid(row=0, column=1, padx=6, pady=4, sticky="ew")
        self.ent_dir.insert(0, str(self.settings["input"]["default_dir"]))

        ttk.Label(files_bar, text="Add PDF path:").grid(
            row=1, column=0, padx=6, pady=4, sticky="w"
        )
        self.ent_add = (
            ctk.CTkEntry(files_bar) if TK_BASE == "ctk" else ctk.Entry(files_bar)
        )
        self.ent_add.grid(row=1, column=1, padx=6, pady=4, sticky="ew")
        btn_add = (
            ctk.CTkButton(files_bar, text="Add", command=self._add_path)
            if TK_BASE == "ctk"
            else ctk.Button(files_bar, text="Add", command=self._add_path)
        )
        btn_add.grid(row=1, column=2, padx=6, pady=4)

        # Scrollable area pro settings
        container = ctk.CTkFrame(outer) if TK_BASE == "ctk" else ctk.Frame(outer)
        container.grid(row=1, column=0, sticky="nsew", padx=8, pady=8)
        container.grid_columnconfigure(0, weight=1)
        container.grid_rowconfigure(0, weight=1)

        self.settings_canvas = (
            ctk.CTkCanvas(container, highlightthickness=0)
            if TK_BASE == "ctk"
            else ctk.Canvas(container, highlightthickness=0)
        )
        self.settings_canvas.grid(row=0, column=0, sticky="nsew")

        vscroll = ttk.Scrollbar(
            container, orient="vertical", command=self.settings_canvas.yview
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
            ttk.Label(host, text=path).grid(
                row=row, column=0, padx=8, pady=6, sticky="w"
            )
            orig_type = type(value).__name__

            # dlouhé texty (prompts) nechť mají větší text box
            if isinstance(value, str) and (
                len(value) > 120 or "prompt" in path or "instructions" in path
            ):
                tb = (
                    ctk.CTkTextbox(host, height=180)
                    if TK_BASE == "ctk"
                    else ctk.Text(host, height=10)
                )
                tb.grid(row=row, column=1, padx=8, pady=6, sticky="nsew")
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
                tb.grid(row=row, column=1, padx=8, pady=6, sticky="nsew")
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
                widget.grid(row=row, column=1, padx=8, pady=6, sticky="w")
                self.widgets.append((path, var, "bool", orig_type))
                return row + 1

            ent = ctk.CTkEntry(host) if TK_BASE == "ctk" else ctk.Entry(host)
            ent.grid(row=row, column=1, padx=8, pady=6, sticky="ew")
            ent.insert(0, str(value))
            self.widgets.append((path, ent, "entry", orig_type))
            return row + 1

        def walk(prefix: str, obj: Any, row: int) -> int:
            if isinstance(obj, dict):
                for k in sorted(obj.keys()):
                    row = walk(f"{prefix}.{k}" if prefix else k, obj[k], row)
                return row
            else:
                return add_field(prefix, obj, row)

        r = 0
        r = walk("", self.settings, r)

        btns = ctk.CTkFrame(host) if TK_BASE == "ctk" else ctk.Frame(host)
        btns.grid(row=r, column=0, columnspan=2, sticky="w", padx=8, pady=8)
        btn_save = (
            ctk.CTkButton(btns, text="Save Settings", command=self._save_settings)
            if TK_BASE == "ctk"
            else ctk.Button(btns, text="Save Settings", command=self._save_settings)
        )
        btn_save.pack(side="left", padx=6)
        btn_reload = (
            ctk.CTkButton(btns, text="Reload", command=self._reload_settings)
            if TK_BASE == "ctk"
            else ctk.Button(btns, text="Reload", command=self._reload_settings)
        )
        btn_reload.pack(side="left", padx=6)

    # ---------- Log ----------
    def _build_log_tab(self) -> None:
        frm = self.tab_log
        self.txt_log = ctk.CTkTextbox(frm) if TK_BASE == "ctk" else ctk.Text(frm)
        self.txt_log.pack(fill="both", expand=True, padx=8, pady=8)

    # ---------- Actions ----------
    def _scan_dir(self) -> None:
        path = Path(self.ent_dir.get()).expanduser()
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
                    res = self.core.analyze_pdf(f)  # 1 agregovaný výsledek / PDF
                    self.page_results[f.name] = res
                    self.ui_queue.put(("results_update", f.name, res))
                    if bool(self.settings.get("export", {}).get("auto", True)):
                        for w in self.core.export_results(f, res):
                            self._log(f"Exported: {w}")
                self._log("Done.")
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
            for w in self.core.export_results(p, self.page_results.get(fname, [])):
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
            iid = self.tree_sides.insert(
                "", "end", values=(row["proj_side"], row["status"], row["summary"])
            )
            row["_iid"] = iid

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

        s["input"]["default_dir"] = self.ent_dir.get()

        self.settings_store.save(s)
        self.settings = s
        self.core.settings = s
        self._apply_ui_settings()
        self._log("Settings saved and applied.")

    def _reload_settings(self) -> None:
        self.settings = self.settings_store.load()
        try:
            self.ent_dir.delete(0, "end")
            self.ent_dir.insert(0, self.settings["input"]["default_dir"])
        except Exception:
            self._log(
                f"Failed to reload input directory into UI.\n{traceback.format_exc()}"
            )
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
            style.configure("TNotebook.Tab", font=self.base_font)
        except Exception:
            pass

    # ---------- Log pump ----------
    def _log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        self.ui_queue.put(("log", line))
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

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:  # pragma: no cover
    AppGUI().run()


if __name__ == "__main__":  # pragma: no cover
    main()
