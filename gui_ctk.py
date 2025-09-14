# -*- coding: utf-8 -*-
# type: ignore
from __future__ import annotations

import time
import threading
import queue
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional

import customtkinter as ctk
from settings_store import SettingsStore, SCHEMA_ALLOWLIST
from app import AppCore, AggregatedResult

try:
    import pywinstyles  # type: ignore
except Exception:
    pywinstyles = None  # type: ignore

try:
    from dotenv import load_dotenv

    load_dotenv(override=True)
except Exception:
    pass


class AppGUICTk:
    WINDOW_STYLE_CHOICES = ["mica", "acrylic", "dark", "normal"]

    def __init__(self) -> None:
        try:
            ctk.set_appearance_mode("system")
            ctk.set_default_color_theme("dark-blue")
        except Exception:
            pass

        self.root = ctk.CTk()
        self.root.title("Tracklist Extractor (CTk)")

        self.settings_store = SettingsStore()
        self.settings = self.settings_store.ensure_exists()
        self.core = AppCore(self.settings_store, log_sink=self._log)

        try:
            self.root.geometry(self.settings["ui"]["window_geometry"])  # type: ignore[index]
        except Exception:
            self.root.geometry("1200x800")
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        # UI tabs
        self.tabs = ctk.CTkTabview(self.root)
        self.tabs.grid(row=0, column=0, sticky="nsew")
        for name in ("Results", "Settings", "Log"):
            self.tabs.add(name)
        self.tab_results = self.tabs.tab("Results")
        self.tab_settings = self.tabs.tab("Settings")
        self.tab_log = self.tabs.tab("Log")

        # Build tabs
        self._build_results_tab()
        self._build_settings_tab()
        self._build_log_tab()

        # State + async
        self.is_busy: bool = False
        self.selected_files: List[Path] = []
        self.results_by_file: Dict[str, AggregatedResult] = {}
        self.rows: List[Dict[str, Any]] = []  # per side rows
        self.row_widgets: Dict[int, ctk.CTkFrame] = {}
        self.selected_row_id: Optional[int] = None
        self._row_id_seq: int = 0
        self.ui_queue: "queue.Queue" = queue.Queue()
        try:
            interval = int(self.settings["ui"]["ui_update_interval_ms"])  # type: ignore[index]
        except Exception:
            interval = 50
        self.root.after(interval, self._process_ui_queue)
        # Apply native Windows window style
        try:
            style = str(self.settings.get("ui", {}).get("window_style", "mica"))
            self._apply_window_style(style)
        except Exception as e:
            self._log(f"Window style initialization failed: {e}")

        self._log("CTk GUI initialized.")
        self._set_status("Idle")

    # --------------------------- UI builders ---------------------------
    def _build_results_tab(self) -> None:
        P = 10
        frm = self.tab_results
        frm.grid_rowconfigure(1, weight=1)
        frm.grid_columnconfigure(0, weight=1)

        bar = ctk.CTkFrame(frm)
        bar.grid(row=0, column=0, sticky="ew", padx=P, pady=(P, P // 2))
        for i in range(6):
            bar.grid_columnconfigure(i, weight=0)
        bar.grid_columnconfigure(5, weight=1)

        self.btn_run = ctk.CTkButton(
            bar, text="Run Analysis", command=self._run_analyze
        )
        self.btn_run.grid(row=0, column=0, padx=(0, 8))

        self.btn_export = ctk.CTkButton(bar, text="Export JSON", command=self._export)
        self.btn_export.grid(row=0, column=1, padx=(0, 8))

        ctk.CTkLabel(bar, text="Filter").grid(row=0, column=2, padx=(8, 6))
        self.filter_var = ctk.StringVar(value="All")
        self.cmb_filter = ctk.CTkOptionMenu(
            bar,
            values=["All", "OK", "Mismatch"],
            variable=self.filter_var,
            command=lambda _v: self._refresh_rows(),
        )
        self.cmb_filter.grid(row=0, column=3)

        self.status_var = ctk.StringVar(value="")
        ctk.CTkLabel(bar, textvariable=self.status_var).grid(
            row=0, column=5, padx=(8, 0), sticky="e"
        )

        content = ctk.CTkFrame(frm)
        content.grid(row=1, column=0, sticky="nsew", padx=P, pady=(P // 2, P))
        content.grid_rowconfigure(2, weight=1)
        content.grid_columnconfigure(0, weight=1)

        self.txt_ribbon = ctk.CTkTextbox(content, height=44)
        self.txt_ribbon.grid(row=0, column=0, sticky="ew")
        self._ribbon_set_text("Ready.")
        self.txt_ribbon.configure(state="disabled")

        self.rows_frame = ctk.CTkScrollableFrame(content)
        self.rows_frame.grid(row=1, column=0, sticky="nsew", pady=(P, P // 2))
        self.rows_frame.grid_columnconfigure(0, weight=1)

        self.details_box = ctk.CTkTextbox(content, height=200)
        self.details_box.grid(row=2, column=0, sticky="nsew")
        self.details_box.insert("0.0", "Track details will appear here.")
        self.details_box.configure(state="disabled")

    def _build_settings_tab(self) -> None:
        P = 10
        frm = self.tab_settings
        frm.grid_columnconfigure(0, weight=1)
        frm.grid_rowconfigure(0, weight=1)

        container = ctk.CTkFrame(frm)
        container.grid(row=0, column=0, sticky="nsew", padx=P, pady=P)
        container.grid_columnconfigure(0, weight=1)
        container.grid_rowconfigure(0, weight=1)

        self.settings_canvas = ctk.CTkCanvas(container, highlightthickness=0)
        self.settings_canvas.grid(row=0, column=0, sticky="nsew")
        vscroll = ctk.CTkScrollbar(container, command=self.settings_canvas.yview)
        vscroll.grid(row=0, column=1, sticky="ns")
        self.settings_canvas.configure(yscrollcommand=vscroll.set)

        self.settings_inner = ctk.CTkFrame(self.settings_canvas)
        self._settings_inner_win = self.settings_canvas.create_window(
            (0, 0), window=self.settings_inner, anchor="nw"
        )
        self.settings_inner.bind(
            "<Configure>",
            lambda _e: self.settings_canvas.configure(
                scrollregion=self.settings_canvas.bbox("all")
            ),
        )
        self.settings_canvas.bind(
            "<Configure>",
            lambda _e: self.settings_canvas.itemconfigure(
                self._settings_inner_win, width=self.settings_canvas.winfo_width()
            ),
        )

        next_row = self._build_settings_form(self.settings_inner)

        actions = ctk.CTkFrame(self.settings_inner)
        actions.grid(row=next_row, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ctk.CTkButton(actions, text="Save", command=self._save_settings).pack(
            side="left", padx=6
        )
        ctk.CTkButton(actions, text="Reload", command=self._reload_settings).pack(
            side="left", padx=6
        )
        ctk.CTkButton(
            actions, text="Open settings.json", command=self._open_settings_file
        ).pack(side="left", padx=6)

    def _build_settings_form(self, host) -> int:
        host.grid_columnconfigure(1, weight=1)
        self._settings_widgets: list[tuple[str, object, str, str]] = []

        def add_field(path: str, value: object, row: int) -> int:
            label = ctk.CTkLabel(host, text=path)
            label.grid(row=row, column=0, padx=10, pady=(6, 0), sticky="w")
            orig_type = type(value).__name__

            if path == "ui.window_style":
                cb = ctk.CTkOptionMenu(host, values=self.WINDOW_STYLE_CHOICES)
                cur = str(self.settings.get("ui", {}).get("window_style", "mica"))
                if cur not in self.WINDOW_STYLE_CHOICES:
                    cur = "mica"
                cb.set(cur)
                cb.grid(row=row, column=1, padx=10, pady=(6, 0), sticky="ew")
                self._settings_widgets.append((path, cb, "combo", orig_type))
                return row + 1

            if isinstance(value, str) and (
                len(value) > 120 or ("prompt" in path or "instructions" in path)
            ):
                tb = ctk.CTkTextbox(host, height=180)
                tb.grid(row=row, column=1, padx=10, pady=(6, 0), sticky="nsew")
                tb.insert("0.0", value)
                self._settings_widgets.append((path, tb, "text", orig_type))
                return row + 1

            if isinstance(value, (list, dict)):
                import json as _json

                tb = ctk.CTkTextbox(host, height=120)
                tb.grid(row=row, column=1, padx=10, pady=(6, 0), sticky="nsew")
                tb.insert("0.0", _json.dumps(value, ensure_ascii=False, indent=2))
                self._settings_widgets.append((path, tb, "json", orig_type))
                return row + 1

            if isinstance(value, bool):
                var = ctk.BooleanVar(value=value)
                widget = ctk.CTkCheckBox(host, text="", variable=var)
                widget.grid(row=row, column=1, padx=10, pady=(6, 0), sticky="w")
                self._settings_widgets.append((path, var, "bool", orig_type))
                return row + 1

            ent = ctk.CTkEntry(host)
            ent.grid(row=row, column=1, padx=10, pady=(6, 0), sticky="ew")
            ent.insert(0, str(value))
            self._settings_widgets.append((path, ent, "entry", orig_type))
            return row + 1

        def get_by_path(d: dict, path: str):
            cur: object = d
            for p in path.split("."):
                if not isinstance(cur, dict):
                    return None
                cur = cur.get(p)  # type: ignore[attr-defined]
            return cur

        groups = ["input", "export", "extract", "llm", "prompts", "ui"]
        r = 0
        for g in groups:
            keys = [k for k in sorted(SCHEMA_ALLOWLIST) if k.startswith(f"{g}.")]
            for path in keys:
                val = get_by_path(self.settings, path)
                if val is not None:
                    r = add_field(path, val, r)

        return r

    def _build_log_tab(self) -> None:
        P = 10
        frm = self.tab_log
        frm.grid_rowconfigure(0, weight=1)
        frm.grid_columnconfigure(0, weight=1)
        self.txt_log = ctk.CTkTextbox(frm)
        self.txt_log.grid(row=0, column=0, sticky="nsew", padx=P, pady=P)

    # ------------------------------- Actions -------------------------------
    def _scan_dir(self) -> None:
        try:
            base = str(self.settings.get("input", {}).get("default_dir", ""))
            path = Path(base).expanduser()
            files = (
                sorted([p for p in path.glob("*.pdf")])
                if path.exists() and path.is_dir()
                else []
            )
        except Exception:
            files = []
            path = Path(".")
        self.selected_files = files
        self._log(f"Loaded {len(files)} PDFs from: {path}")

    def _set_busy_ui(self, is_busy: bool) -> None:
        self.is_busy = is_busy
        state = "disabled" if is_busy else "normal"
        try:
            self.btn_run.configure(state=state)
            self.btn_export.configure(state=state)
        except Exception:
            pass

    def _run_analyze(self) -> None:
        if self.is_busy:
            self._log("Analysis already running – ignored.")
            return
        if not self.selected_files:
            self._scan_dir()
        if not self.selected_files:
            self._log("No PDFs to analyze.")
            return

        self._set_busy_ui(True)
        self.ui_queue.put(("status", "Analyzing…"))

        def worker() -> None:
            try:
                for f in self.selected_files:
                    self._log(f"Processing: {f.name}")
                    agg: AggregatedResult = self.core.analyze_document(f)
                    self.ui_queue.put(("result", f.name, agg))
                    if agg.success and bool(
                        self.settings.get("export", {}).get("auto", True)
                    ):
                        for w in self.core.export_aggregated_results(f, agg):
                            self._log(f"Exported: {w}")
                    if not agg.success:
                        self._log(f"Failed: {f.name} – {agg.error}")
                self._log("Done.")
            except Exception as e:
                tb_str = traceback.format_exc()
                self.ui_queue.put(("analysis_failed", str(e), tb_str))
            finally:
                self.ui_queue.put(("analysis_done",))

        threading.Thread(target=worker, daemon=True).start()

    def _export(self) -> None:
        if self.is_busy:
            self._log("Export is disabled during analysis.")
            return
        self._log("Export pressed (wire into selections in K5).")

    def _open_settings_file(self) -> None:
        try:
            p = self.settings_store.path
            if hasattr(p, "exists") and p.exists():
                import os

                if hasattr(os, "startfile"):
                    os.startfile(str(p))
                    return
        except Exception:
            pass
        try:
            import webbrowser

            webbrowser.open(str(self.settings_store.path))
        except Exception:
            self._log("Cannot open settings.json.")

    def _apply_window_style(self, style: str) -> None:
        if "pywinstyles" not in globals() or pywinstyles is None:  # type: ignore[name-defined]
            self._log("pywinstyles not available; keeping default window style.")
            return
        if style not in self.WINDOW_STYLE_CHOICES:
            self._log(f"Invalid window style '{style}', using 'mica' as fallback")
            style = "mica"
        try:
            pywinstyles.apply_style(self.root, style)  # type: ignore[attr-defined]
            if style in ["mica", "acrylic", "dark"]:
                try:
                    pywinstyles.change_header_color(self.root, color="#00524d")  # type: ignore[attr-defined]
                    pywinstyles.change_title_color(self.root, color="white")  # type: ignore[attr-defined]
                except Exception as color_e:
                    self._log(
                        f"Failed to apply custom colors for style '{style}': {color_e}"
                    )
            try:
                self.root.update_idletasks()
                self.root.update()
            except Exception:
                pass
            self._log(f"Window style applied: {style}")
        except Exception as e:
            self._log(f"Failed to apply window style '{style}': {e}")

    # --------------------------- Results rendering ---------------------------
    def _mmss_to_sec(self, s: Optional[str]) -> int:
        if not s:
            return 0
        try:
            parts = [int(x) for x in str(s).split(":")]
            if len(parts) == 3:
                return parts[0] * 3600 + parts[1] * 60 + parts[2]
            if len(parts) == 2:
                return parts[0] * 60 + parts[1]
        except Exception:
            return 0
        return 0

    def _sec_to_mmss(self, x: int) -> str:
        return f"{x//60:02d}:{x%60:02d}"

    def _unique_sides(self, agg: AggregatedResult) -> List[str]:
        sides: List[str] = []
        try:
            for t in agg.tracks:
                s = str(t.get("side") or "").strip()
                if s and s not in sides:
                    sides.append(s)
        except Exception:
            pass
        try:
            for s in (agg.side_durations or {}).keys():
                if s and s not in sides:
                    sides.append(s)
        except Exception:
            pass
        return sides

    def _status_and_summary(self, agg: AggregatedResult, side: str) -> Dict[str, str]:
        tracks = [
            t for t in (agg.tracks or []) if (str(t.get("side") or "").strip()) == side
        ]
        sum_sec = sum(int(t.get("duration_seconds", 0) or 0) for t in tracks)
        expect = (agg.side_durations or {}).get(side)
        status = (
            "OK"
            if (expect and sum_sec == self._mmss_to_sec(expect)) or not expect
            else "Mismatch"
        )
        return {"status": status, "summary": self._sec_to_mmss(sum_sec)}

    def _update_rows_for_file(self, fname: str, agg: AggregatedResult) -> None:
        self.rows = [r for r in self.rows if r.get("file") != fname]
        self.results_by_file[fname] = agg
        for side in self._unique_sides(agg):
            info = self._status_and_summary(agg, side)
            self._row_id_seq += 1
            self.rows.append(
                {
                    "id": self._row_id_seq,
                    "file": fname,
                    "side": side,
                    "status": info["status"],
                    "summary": info["summary"],
                }
            )
        self._refresh_rows()

    def _refresh_rows(self) -> None:
        for child in self.rows_frame.winfo_children():
            try:
                child.destroy()
            except Exception:
                pass
        self.row_widgets.clear()

        flt = self.filter_var.get() if hasattr(self, "filter_var") else "All"
        for row in self.rows:
            if flt in ("OK", "Mismatch") and row.get("status") != flt:
                continue
            frame = ctk.CTkFrame(self.rows_frame)
            frame.grid_columnconfigure(1, weight=1)
            frame.pack(fill="x", padx=6, pady=4)

            btn = ctk.CTkButton(
                frame,
                width=38,
                text="📂",
                command=lambda r=row: self._open_pdf_for_row(r),
            )
            btn.grid(row=0, column=0, padx=(8, 8), pady=6)

            lbl = ctk.CTkLabel(frame, text=f"{row['file']} - Side {row['side']}")
            lbl.grid(row=0, column=1, sticky="w")

            ctk.CTkLabel(frame, text=row["status"]).grid(row=0, column=2, padx=8)
            ctk.CTkLabel(frame, text=row["summary"]).grid(row=0, column=3, padx=(8, 12))

            rid = int(row["id"])  # stable id
            self.row_widgets[rid] = frame

            def bind_click(widget: ctk.CTkBaseClass, rid=rid):  # type: ignore[name-defined]
                try:
                    widget.bind(
                        "<Button-1>", lambda _e, rid=rid: self._on_row_click(rid)
                    )
                except Exception:
                    pass

            for w in (frame, lbl):
                bind_click(w, rid)

            if self.selected_row_id == rid:
                try:
                    frame.configure(fg_color=("#e6f2ff", "#203040"))
                except Exception:
                    pass

    def _on_row_click(self, rid: int) -> None:
        prev = self.row_widgets.get(self.selected_row_id or -1)
        if prev is not None:
            try:
                prev.configure(fg_color=None)
            except Exception:
                pass
        self.selected_row_id = rid
        cur = self.row_widgets.get(rid)
        if cur is not None:
            try:
                cur.configure(fg_color=("#e6f2ff", "#203040"))
            except Exception:
                pass
        row = next((r for r in self.rows if r.get("id") == rid), None)
        if not row:
            return
        self._render_details(row)

    def _render_details(self, row: Dict[str, Any]) -> None:
        fname = str(row.get("file", ""))
        side = str(row.get("side", ""))
        agg = self.results_by_file.get(fname)
        if not agg:
            return
        lines: List[str] = []
        for t in agg.tracks or []:
            if (str(t.get("side") or "").strip()) == side:
                lines.append(
                    f"{int(t.get('position', 0) or 0):02d}. {t.get('title','')} — {t.get('duration_formatted','')}"
                )
        text = "\n".join(lines) if lines else "No tracks for selected side."
        try:
            self.details_box.configure(state="normal")
            self.details_box.delete("1.0", "end")
            self.details_box.insert("end", text)
            self.details_box.configure(state="disabled")
        except Exception:
            pass

    def _open_pdf_for_row(self, row: Dict[str, Any]) -> None:
        name_to_path = {p.name: p for p in self.selected_files}
        p = name_to_path.get(str(row.get("file", "")))
        if not p:
            self._log("Original PDF path not found for row.")
            return
        if not p.exists():
            self._log(f"PDF does not exist: {p}")
            return
        try:
            import os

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

    # ------------------------------ Logging & pump ------------------------------
    def _log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        try:
            self.txt_log.insert("end", line)
            self.txt_log.see("end")
        except Exception:
            pass
        try:
            self.txt_ribbon.configure(state="normal")
            self._ribbon_set_text(msg)
            self.txt_ribbon.configure(state="disabled")
        except Exception:
            pass

    def _ribbon_set_text(self, text: str) -> None:
        try:
            self.txt_ribbon.delete("1.0", "end")
            self.txt_ribbon.insert("end", text)
            self.txt_ribbon.see("end")
        except Exception:
            pass

    def _set_status(self, text: str) -> None:
        try:
            self.status_var.set(text)
        except Exception:
            pass

    def _process_ui_queue(self) -> None:
        try:
            while True:
                kind, *payload = self.ui_queue.get_nowait()
                if kind == "log":
                    (line,) = payload
                    self._log(str(line))
                elif kind == "status":
                    (text,) = payload
                    self._set_status(str(text))
                elif kind == "result":
                    fname, agg = payload
                    try:
                        assert isinstance(agg, AggregatedResult)
                        self._update_rows_for_file(str(fname), agg)
                    except Exception:
                        self._log("Invalid result payload – skipped.")
                elif kind == "analysis_failed":
                    error_msg, tb_str = payload
                    self._log(f"CRITICAL ERROR during analysis:\n{tb_str}")
                    self._set_busy_ui(False)
                    self._set_status(f"Error: {error_msg}")
                elif kind == "analysis_done":
                    self._set_busy_ui(False)
                    self._set_status("Idle")
        except queue.Empty:
            pass
        finally:
            try:
                interval = int(self.settings["ui"]["ui_update_interval_ms"])  # type: ignore[index]
            except Exception:
                interval = 50
            self.root.after(interval, self._process_ui_queue)

    # ------------------------- Settings save/reload -------------------------
    def _highlight_error(self, widget: object | None) -> None:
        if widget is None:
            return
        try:
            restored: dict[str, object] = {}
            try:
                restored["border_color"] = widget.cget("border_color")  # type: ignore[attr-defined]
            except Exception:
                pass
            try:
                widget.configure(border_color="#ff6666")  # type: ignore[attr-defined]
            except Exception:
                try:
                    restored["fg_color"] = widget.cget("fg_color")  # type: ignore[attr-defined]
                except Exception:
                    pass
                try:
                    widget.configure(fg_color="#271111")  # type: ignore[attr-defined]
                except Exception:
                    pass

            def _restore() -> None:
                try:
                    if "border_color" in restored:
                        widget.configure(border_color=restored["border_color"])  # type: ignore[attr-defined]
                    if "fg_color" in restored:
                        widget.configure(fg_color=restored["fg_color"])  # type: ignore[attr-defined]
                except Exception:
                    pass

            self.root.after(1200, _restore)
        except Exception:
            pass

    def _save_settings(self) -> None:
        import json as _json

        s = self.settings_store.load()

        def set_by_path(d: dict, path: str, value: object) -> None:
            parts = path.split(".")
            cur = d
            for p in parts[:-1]:
                cur = cur.setdefault(p, {})
            cur[parts[-1]] = value

        for path, widget, kind, orig_type in getattr(self, "_settings_widgets", []):
            try:
                if kind == "bool":
                    val = bool(widget.get())  # type: ignore[attr-defined]
                elif kind == "entry":
                    raw = widget.get()  # type: ignore[attr-defined]
                    if orig_type == "int":
                        try:
                            val = int(raw)
                        except (TypeError, ValueError) as e:
                            self._highlight_error(widget)
                            self._log(f"Invalid integer for {path}: {e}")
                            continue
                    elif orig_type == "float":
                        try:
                            val = float(raw)
                        except (TypeError, ValueError) as e:
                            self._highlight_error(widget)
                            self._log(f"Invalid float for {path}: {e}")
                            continue
                    else:
                        val = str(raw)
                elif kind == "text":
                    val = widget.get("0.0", "end").strip()  # type: ignore[attr-defined]
                elif kind == "json":
                    raw = widget.get("0.0", "end").strip()  # type: ignore[attr-defined]
                    try:
                        val = (
                            _json.loads(raw)
                            if raw
                            else ([] if orig_type == "list" else {})
                        )
                    except _json.JSONDecodeError as e:
                        self._highlight_error(widget)
                        self._log(f"Invalid JSON for {path}: {e}")
                        continue
                elif kind == "combo":
                    try:
                        val = str(widget.get())  # type: ignore[attr-defined]
                    except Exception:
                        self._highlight_error(widget)
                        self._log(f"Cannot read combo value for {path}")
                        continue
                else:
                    continue
                set_by_path(s, path, val)
            except Exception as e:
                if kind in ("entry", "text", "json"):
                    self._highlight_error(widget)
                self._log(f"Error processing field {path}: {e}")
        self.settings_store.save(s)
        self.settings = s
        self.core.settings = s
        try:
            new_style = str(self.settings.get("ui", {}).get("window_style", "mica"))
            self._apply_window_style(new_style)
        except Exception as e:
            self._log(f"Failed to apply window style from settings: {e}")
        self._log("Settings saved and applied.")

    def _reload_settings(self) -> None:
        self.settings = self.settings_store.load()
        self.core.settings = self.settings
        self._log("Settings reloaded.")

    # ------------------------------ Run loop ------------------------------
    def run(self) -> None:
        self.root.mainloop()


def main() -> None:  # pragma: no cover
    AppGUICTk().run()


if __name__ == "__main__":  # pragma: no cover
    main()
