# -*- coding: utf-8 -*-
import threading
import time
import queue
from pathlib import Path
from typing import Any, Dict, List

try:
    import customtkinter as ctk
    from tkinter import ttk
    TK_BASE = "ctk"
except Exception:  # pragma: no cover
    import tkinter as ctk  # type: ignore
    from tkinter import ttk  # type: ignore
    TK_BASE = "tk"

from settings_store import SettingsStore
from app import AppCore, PageResult


class AppGUI:
    def __init__(self) -> None:
        self.root = ctk.CTk() if TK_BASE == "ctk" else ctk.Tk()  # type: ignore
        self.root.title("Final Cue Sheet Checker")
        self.root.geometry("1200x800")
        try:
            # Font sizes for better readability across the app
            # Base font for most widgets (size 11)
            self.base_font = ("Segoe UI", 11)
            # Heading/bold font for table headers (size 12 bold)
            self.heading_font = ("Segoe UI", 12, "bold")
            style = ttk.Style(self.root)
            # Apply fonts: table rows use base font; headers use heading font
            style.configure("Treeview", rowheight=28, font=self.base_font)
            style.configure("Treeview.Heading", font=self.heading_font)
            # Notebook tab labels use base font as well
            style.configure("TNotebook.Tab", font=self.base_font)
        except Exception:
            pass

        self.settings_store = SettingsStore()
        self.settings = self.settings_store.ensure_exists()
        self.core = AppCore(self.settings_store, log_sink=self._log)

        # Tabs
        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True)
        # Merge Files + Settings into one tab (Settings)
        self.tab_results = ctk.CTkFrame(self.nb) if TK_BASE == "ctk" else ctk.Frame(self.nb)
        self.tab_settings = ctk.CTkFrame(self.nb) if TK_BASE == "ctk" else ctk.Frame(self.nb)
        self.tab_log = ctk.CTkFrame(self.nb) if TK_BASE == "ctk" else ctk.Frame(self.nb)
        self.nb.add(self.tab_results, text="Results")
        self.nb.add(self.tab_settings, text="Settings")
        self.nb.add(self.tab_log, text="Log")

        # Build tabs
        # Build Files controls inside Settings tab
        self._build_results_tab()
        self._build_files_tab()
        self._build_settings_tab()
        self._build_log_tab()

        # Internal state
        self.selected_files: List[Path] = []
        self.page_results: Dict[str, List[PageResult]] = {}
        self.rows_all: List[Dict[str, Any]] = []
        self.ui_queue: "queue.Queue" = queue.Queue()
        self.root.after(50, self._process_ui_queue)
        # Show Results as the main/default tab
        self.nb.select(self.tab_results)

    # ---------------- Tabs ----------------
    def _build_files_tab(self) -> None:
        # Build file selection controls inside Settings tab (merged)
        frm = self.tab_settings
        frm.grid_columnconfigure(1, weight=1)
        # Directory input (no file dialogs allowed)
        lbl_dir = ctk.CTkLabel(frm, text="Directory with PDFs:") if TK_BASE == "ctk" else ctk.Label(frm, text="Directory with PDFs:")
        lbl_dir.grid(row=0, column=0, padx=8, pady=8, sticky="w")
        self.ent_dir = ctk.CTkEntry(frm) if TK_BASE == "ctk" else ctk.Entry(frm)
        self.ent_dir.grid(row=0, column=1, padx=8, pady=8, sticky="ew")
        self.ent_dir.insert(0, str(Path.cwd()))
        # Manual add
        lbl_add = ctk.CTkLabel(frm, text="Add PDF path:") if TK_BASE == "ctk" else ctk.Label(frm, text="Add PDF path:")
        lbl_add.grid(row=1, column=0, padx=8, pady=8, sticky="w")
        self.ent_add = ctk.CTkEntry(frm) if TK_BASE == "ctk" else ctk.Entry(frm)
        self.ent_add.grid(row=1, column=1, padx=8, pady=8, sticky="ew")
        btn_add = ctk.CTkButton(frm, text="Add", command=self._add_path) if TK_BASE == "ctk" else ctk.Button(frm, text="Add", command=self._add_path)
        btn_add.grid(row=1, column=2, padx=8, pady=8)
        # Files list
        self.lst_files = ctk.CTkTextbox(frm, height=150) if TK_BASE == "ctk" else ctk.Text(frm, height=10)
        self.lst_files.grid(row=3, column=0, columnspan=3, padx=8, pady=8, sticky="nsew")
        # Actions
        btn_clear = ctk.CTkButton(frm, text="Clear", command=self._clear_files) if TK_BASE == "ctk" else ctk.Button(frm, text="Clear", command=self._clear_files)
        btn_clear.grid(row=4, column=0, padx=8, pady=8)
        # Remove Analyze here; only Results tab has the Analyze button

    def _build_results_tab(self) -> None:
        frm = self.tab_results
        frm.grid_columnconfigure(0, weight=1)
        # Toolbar
        bar = ctk.CTkFrame(frm) if TK_BASE == "ctk" else ctk.Frame(frm)
        bar.grid(row=0, column=0, sticky="ew", padx=8, pady=6)
        for i in range(6):
            bar.grid_columnconfigure(i, weight=0)
        bar.grid_columnconfigure(5, weight=1)
        lbl_filter = ctk.CTkLabel(bar, text="Filter") if TK_BASE == "ctk" else ctk.Label(bar, text="Filter")
        lbl_filter.grid(row=0, column=0, padx=(0,6))
        self.cmb_filter = ttk.Combobox(bar, values=["All", "OK", "Mismatch"], state="readonly")
        self.cmb_filter.current(0)
        self.cmb_filter.grid(row=0, column=1)
        self.cmb_filter.bind("<<ComboboxSelected>>", lambda e: self._refresh_results_tree())
        btn_run = ctk.CTkButton(bar, text="Run Analysis", command=self._run_analyze) if TK_BASE == "ctk" else ctk.Button(bar, text="Run Analysis", command=self._run_analyze)
        btn_run.grid(row=0, column=2, padx=8)
        btn_export = ctk.CTkButton(bar, text="Export JSON", command=self._export_selected) if TK_BASE == "ctk" else ctk.Button(bar, text="Export JSON", command=self._export_selected)
        btn_export.grid(row=0, column=3, padx=8)
        # Ribbon (last two log lines)
        self.txt_ribbon = ctk.CTkTextbox(frm, height=44) if TK_BASE == "ctk" else ctk.Text(frm, height=2)
        self.txt_ribbon.grid(row=1, column=0, sticky="ew", padx=8, pady=(4,6))
        self.txt_ribbon.configure(state="disabled")
        # Sides overview
        self.tree_sides = ttk.Treeview(frm, columns=("proj_side", "status", "summary"), show="headings", height=12)
        for col, txt, w in (
            ("proj_side", "Project/Side", 420),
            ("status", "Status", 100),
            ("summary", "Summary", 500),
        ):
            self.tree_sides.heading(col, text=txt)
            self.tree_sides.column(col, width=w, anchor="w")
        self.tree_sides.grid(row=2, column=0, sticky="nsew", padx=8, pady=4)
        self.tree_sides.bind("<<TreeviewSelect>>", lambda e: self._update_details_from_selection())
        frm.grid_rowconfigure(2, weight=1)
        # Details table within same tab
        lbl = ctk.CTkLabel(frm, text="Track details") if TK_BASE == "ctk" else ctk.Label(frm, text="Track details")
        lbl.grid(row=3, column=0, sticky="w", padx=8)
        self.tree_details = ttk.Treeview(frm, columns=("title", "side", "num", "dur", "secs"), show="headings")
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

    def _build_settings_tab(self) -> None:
        # Settings UI placed under file controls (row offset)
        frm = self.tab_settings
        frm.grid_columnconfigure(1, weight=1)
        row = 6
        self.ent_settings: Dict[str, Any] = {}
        for key in ("llm.base_url", "llm.model", "llm.temperature"):
            lbl = ctk.CTkLabel(frm, text=key) if TK_BASE == "ctk" else ctk.Label(frm, text=key)
            lbl.grid(row=row, column=0, padx=8, pady=6, sticky="w")
            ent = ctk.CTkEntry(frm) if TK_BASE == "ctk" else ctk.Entry(frm)
            ent.grid(row=row, column=1, padx=8, pady=6, sticky="ew")
            ent.insert(0, str(self.settings["llm"][key.split('.')[-1]]))
            self.ent_settings[key] = ent
            row += 1
        for key in ("extract.dpi", "extract.max_side_px", "extract.image_format", "extract.jpeg_quality"):
            lbl = ctk.CTkLabel(frm, text=key) if TK_BASE == "ctk" else ctk.Label(frm, text=key)
            lbl.grid(row=row, column=0, padx=8, pady=6, sticky="w")
            ent = ctk.CTkEntry(frm) if TK_BASE == "ctk" else ctk.Entry(frm)
            ent.grid(row=row, column=1, padx=8, pady=6, sticky="ew")
            section, k = key.split('.')
            ent.insert(0, str(self.settings[section].get(k, "")))
            self.ent_settings[key] = ent
            row += 1
        lbl = ctk.CTkLabel(frm, text="export.default_dir") if TK_BASE == "ctk" else ctk.Label(frm, text="export.default_dir")
        lbl.grid(row=row, column=0, padx=8, pady=6, sticky="w")
        ent = ctk.CTkEntry(frm) if TK_BASE == "ctk" else ctk.Entry(frm)
        ent.grid(row=row, column=1, padx=8, pady=6, sticky="ew")
        ent.insert(0, str(self.settings["export"]["default_dir"]))
        self.ent_settings["export.default_dir"] = ent
        row += 1
        # Prompt template
        lbl = ctk.CTkLabel(frm, text="prompt_template") if TK_BASE == "ctk" else ctk.Label(frm, text="prompt_template")
        lbl.grid(row=row, column=0, padx=8, pady=6, sticky="nw")
        txt = ctk.CTkTextbox(frm, height=150) if TK_BASE == "ctk" else ctk.Text(frm, height=10)
        txt.grid(row=row, column=1, padx=8, pady=6, sticky="nsew")
        if TK_BASE == "ctk":
            txt.insert("0.0", self.settings.get("prompt_template", ""))
        else:
            txt.insert("1.0", self.settings.get("prompt_template", ""))
        self.ent_settings["prompt_template"] = txt
        frm.grid_rowconfigure(row, weight=1)
        frm.grid_columnconfigure(1, weight=1)
        row += 1
        btn_save = ctk.CTkButton(frm, text="Save", command=self._save_settings) if TK_BASE == "ctk" else ctk.Button(frm, text="Save", command=self._save_settings)
        btn_save.grid(row=row, column=0, padx=8, pady=8, sticky="w")
        btn_reload = ctk.CTkButton(frm, text="Reload", command=self._reload_settings) if TK_BASE == "ctk" else ctk.Button(frm, text="Reload", command=self._reload_settings)
        btn_reload.grid(row=row, column=1, padx=8, pady=8, sticky="w")

    def _build_log_tab(self) -> None:
        frm = self.tab_log
        self.txt_log = ctk.CTkTextbox(frm) if TK_BASE == "ctk" else ctk.Text(frm)
        self.txt_log.pack(fill="both", expand=True, padx=8, pady=8)

    # ---------------- Actions ----------------
    def _scan_dir(self) -> None:
        path = Path(self.ent_dir.get()).expanduser()
        files = []
        if path.exists() and path.is_dir():
            files = sorted([p for p in path.glob("*.pdf")])
        self.selected_files = files
        self._refresh_files_list()
        self._log(f"Loaded {len(files)} PDFs from: {path}")

    def _add_path(self) -> None:
        p = Path(self.ent_add.get()).expanduser()
        if p.exists() and p.suffix.lower() == ".pdf":
            if p not in self.selected_files:
                self.selected_files.append(p)
                self._refresh_files_list()
                self._log(f"Added file: {p}")
        else:
            self._log("Path is not a valid PDF or does not exist.")

    def _clear_files(self) -> None:
        self.selected_files = []
        self._refresh_files_list()
        self._log("File list cleared.")

    def _refresh_files_list(self) -> None:
        if TK_BASE == "ctk":
            self.lst_files.delete("0.0", "end")
            for p in self.selected_files:
                self.lst_files.insert("end", str(p) + "\n")
        else:
            self.lst_files.delete("1.0", "end")
            for p in self.selected_files:
                self.lst_files.insert("end", str(p) + "\n")

    def _run_analyze(self) -> None:
        # Auto-scan directory on demand so users don't have to click a load button
        if not self.selected_files:
            self._scan_dir()
        if not self.selected_files:
            self._log("No PDFs to analyze.")
            return

        def worker():
            try:
                from dotenv import load_dotenv  # type: ignore
                load_dotenv()
            except Exception:
                self._log("Warning: python-dotenv is not installed; continuing.")
            self.page_results.clear()
            self.rows_all = []
            for f in self.selected_files:
                self._log(f"Processing: {f.name}")
                res = self.core.analyze_pdf(f)
                self.page_results[f.name] = res
                self.ui_queue.put(("results_update", f.name, res))
            self._log("Done.")

        threading.Thread(target=worker, daemon=True).start()

    def _update_overview_row(self, fname: str, res: List[PageResult]) -> None:
        # Populate rows for sides based on results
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
        for t in export.get("tracks", []):
            s = str(t.get("side", "")).strip()
            if s and s not in sides:
                sides.append(s)
        return sides

    def _side_status_and_summary(self, export: Dict[str, Any], side: str) -> tuple[str, str]:
        tr = [t for t in export.get("tracks", []) if str(t.get("side")) == side]
        sum_sec = sum(int(t.get("duration_seconds", 0) or 0) for t in tr)
        expect_mmss = (export.get("side_durations", {}) or {}).get(side)
        def mmss_to_sec(s: str) -> int:
            parts = str(s).split(":")
            try:
                if len(parts) == 2:
                    m, s2 = parts
                    return int(m) * 60 + int(s2)
                if len(parts) == 3:
                    h, m, s2 = parts
                    return int(h) * 3600 + int(m) * 60 + int(s2)
            except Exception:
                return 0
            return 0
        def sec_to_mmss(x: int) -> str:
            return f"{x//60:02d}:{x%60:02d}"
        if expect_mmss:
            exp_sec = mmss_to_sec(expect_mmss)
            diff = sum_sec - exp_sec
            status = "OK" if diff == 0 else "Mismatch"
        else:
            status = "OK"
        # Summary must show only the total length of the side
        summary = sec_to_mmss(sum_sec)
        return status, summary

    def _refresh_results_tree(self) -> None:
        # Clear
        for iid in getattr(self, 'tree_sides').get_children():
            self.tree_sides.delete(iid)
        # Filter
        flt = self.cmb_filter.get() if hasattr(self, 'cmb_filter') else "All"
        for row in self.rows_all:
            if flt in ("OK", "Mismatch") and row["status"] != flt:
                continue
            iid = self.tree_sides.insert("", "end", values=(row["proj_side"], row["status"], row["summary"]))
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
        for t in exp.get("tracks", []):
            if str(t.get("side")) != side:
                continue
            self.tree_details.insert("", "end", values=(t.get("title"), t.get("side"), t.get("position"), t.get("duration_formatted"), t.get("duration_seconds")))

    def _export_selected(self) -> None:
        sel = self.tree_sides.selection()
        if not sel:
            self._log("No selection to export.")
            return
        files_to_export: Dict[str, bool] = {}
        for iid in sel:
            row = next((r for r in self.rows_all if r.get("_iid") == iid), None)
            if not row:
                continue
            files_to_export.setdefault(row["file"], True)
        name_to_path = {p.name: p for p in self.selected_files}
        for fname in files_to_export.keys():
            p = name_to_path.get(fname)
            if not p:
                self._log(f"Original file for {fname} not found – skipped.")
                continue
            res = self.page_results.get(fname, [])
            written = self.core.export_results(p, res)
            for w in written:
                self._log(f"Exported: {w}")

    # ---------------- Settings actions ----------------
    def _save_settings(self) -> None:
        s = self.settings_store.load()
        s["llm"]["base_url"] = self.ent_settings["llm.base_url"].get()
        s["llm"]["model"] = self.ent_settings["llm.model"].get()
        try:
            s["llm"]["temperature"] = float(self.ent_settings["llm.temperature"].get())
        except Exception:
            self._log("Invalid llm.temperature, keeping previous.")
        try:
            s["extract"]["dpi"] = int(self.ent_settings["extract.dpi"].get())
        except Exception:
            self._log("Invalid extract.dpi, keeping previous.")
        try:
            s["extract"]["max_side_px"] = int(self.ent_settings["extract.max_side_px"].get())
        except Exception:
            self._log("Invalid extract.max_side_px, keeping previous.")
        fmt = self.ent_settings["extract.image_format"].get().strip().lower()
        if fmt:
            s["extract"]["image_format"] = fmt
        try:
            s["extract"]["jpeg_quality"] = int(self.ent_settings["extract.jpeg_quality"].get())
        except Exception:
            self._log("Invalid extract.jpeg_quality, keeping previous.")
        s["export"]["default_dir"] = self.ent_settings["export.default_dir"].get()
        if TK_BASE == "ctk":
            s["prompt_template"] = self.ent_settings["prompt_template"].get("0.0", "end").strip()
        else:
            s["prompt_template"] = self.ent_settings["prompt_template"].get("1.0", "end").strip()
        self.settings_store.save(s)
        self.settings = s
        self._log("Settings saved.")

    def _reload_settings(self) -> None:
        self.settings = self.settings_store.load()
        self.ent_settings["llm.base_url"].delete(0, "end")
        self.ent_settings["llm.base_url"].insert(0, self.settings["llm"]["base_url"])
        self.ent_settings["llm.model"].delete(0, "end")
        self.ent_settings["llm.model"].insert(0, self.settings["llm"]["model"])
        self.ent_settings["llm.temperature"].delete(0, "end")
        self.ent_settings["llm.temperature"].insert(0, str(self.settings["llm"]["temperature"]))
        for key in ("extract.dpi", "extract.max_side_px", "extract.image_format", "extract.jpeg_quality"):
            self.ent_settings[key].delete(0, "end")
            section, k = key.split('.')
            self.ent_settings[key].insert(0, str(self.settings[section].get(k, "")))
        self.ent_settings["export.default_dir"].delete(0, "end")
        self.ent_settings["export.default_dir"].insert(0, self.settings["export"]["default_dir"])
        if TK_BASE == "ctk":
            self.ent_settings["prompt_template"].delete("0.0", "end")
            self.ent_settings["prompt_template"].insert("0.0", self.settings.get("prompt_template", ""))
        else:
            self.ent_settings["prompt_template"].delete("1.0", "end")
            self.ent_settings["prompt_template"].insert("1.0", self.settings.get("prompt_template", ""))
        self._log("Settings reloaded.")

    # ---------------- Logging ----------------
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
                            self.txt_ribbon.configure(state="normal")
                            current = (self.txt_ribbon.get("1.0", "end").strip() + "\n" + line.strip()).strip()
                            lines = [l for l in current.splitlines() if l]
                            text = "\n".join(lines[-2:])
                            self.txt_ribbon.delete("1.0", "end")
                            self.txt_ribbon.insert("end", text)
                            self.txt_ribbon.see("end")
                            self.txt_ribbon.configure(state="disabled")
                    except Exception:
                        pass
                elif kind == "results_update":
                    fname, res = payload
                    self._update_overview_row(fname, res)
        except queue.Empty:
            pass
        finally:
            self.root.after(50, self._process_ui_queue)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:  # pragma: no cover
    AppGUI().run()


if __name__ == "__main__":  # pragma: no cover
    main()
