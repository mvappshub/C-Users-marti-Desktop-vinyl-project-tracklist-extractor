# -*- coding: utf-8 -*-
from __future__ import annotations

import io
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, cast, DefaultDict

try:
    # Pydantic je fajn mít, ale kvůli typům a lintům necháme app běžet i bez něj
    from pydantic import BaseModel, Field, ValidationError, field_validator  # type: ignore
except Exception:  # pragma: no cover
    BaseModel = object  # type: ignore

    def Field(*_a, **_k):  # type: ignore
        return None

    ValidationError = Exception  # type: ignore

    def field_validator(*_a, **_k):  # type: ignore
        return lambda fn: fn  # type: ignore


try:
    import fitz  # type: ignore[import-untyped]  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None  # type: ignore

try:
    from PIL import Image, ImageFilter, ImageOps
except Exception:  # pragma: no cover
    Image = None  # type: ignore

try:
    from openai import OpenAI
except Exception:  # pragma: no cover
    OpenAI = None  # type: ignore

from settings_store import SettingsStore, get_api_key_from_env


# ---------- Pydantic schema (bezpečné i když Pydantic není k dispozici) ----------
class Track(BaseModel):  # type: ignore[misc]
    title: str
    side: str
    position: int = Field(ge=1)  # type: ignore[call-arg]
    duration_seconds: int = Field(ge=0)  # type: ignore[call-arg]
    duration_formatted: str

    @field_validator("duration_formatted", mode="after")  # type: ignore[misc]
    @classmethod
    def _validate_mmss(cls, v: str) -> str:
        if not isinstance(v, str) or ":" not in v:
            raise ValueError("duration must be MM:SS")
        mm, ss = v.split(":", 1)
        if not (mm.isdigit() and ss.isdigit()):
            raise ValueError("duration must be digits")
        if int(ss) >= 60:
            raise ValueError("seconds must be < 60")
        return f"{int(mm):02d}:{int(ss):02d}"


class ExportModel(BaseModel):  # type: ignore[misc]
    source_file: str
    path_id: str
    tracks: List[Track]
    side_durations: Dict[str, str]


# ---------- Utils / logging ----------
LogFn = Callable[[str], None]


def default_log_sink(msg: str) -> None:
    print(msg)


def to_data_url(pil_image: Any, fmt: str = "PNG", quality: int = 85) -> str:
    buf = io.BytesIO()
    params: Dict[str, Any] = {}
    if fmt.upper() == "JPEG":
        params["quality"] = quality
        params["optimize"] = True
    pil_image.save(buf, format=fmt.upper(), **params)
    b64 = buf.getvalue()
    import base64

    return f"data:image/{fmt.lower()};base64,{base64.b64encode(b64).decode('ascii')}"


def enhance_gray(img):
    g = img.convert("L")
    g = g.filter(ImageFilter.UnsharpMask(radius=1.2, percent=160, threshold=3))
    g = ImageOps.autocontrast(g, cutoff=1)
    return g


def norm_nfkc(s: str) -> str:
    try:
        import unicodedata as ud

        s = ud.normalize("NFKC", s)
    except Exception:
        pass
    return s.replace("\u00ad", "").strip()  # soft hyphen pryč


# ---------- Page result ----------
@dataclass
class PageResult:
    page_index: int
    success: bool
    duration_s: float
    error: Optional[str] = None
    export: Optional[Dict[str, Any]] = None


# ---------- Aggregated result ----------
@dataclass
class AggregatedResult:
    """Agregovaný výsledek analýzy celého dokumentu."""

    source_file: str
    tracks: List[Dict[str, Any]]
    side_durations: Dict[str, str]
    success: bool
    duration_s: float
    error: Optional[str] = None


# ---------- Core (single-pass extractor) ----------
class AppCore:
    def __init__(
        self,
        settings_store: Optional[SettingsStore] = None,
        log_sink: LogFn = default_log_sink,
    ) -> None:
        self.settings_store = settings_store or SettingsStore()
        self.settings = self.settings_store.ensure_exists()
        self.log = log_sink

    # --- helpers na čtení settings s defaulty (fix pro Pylance Any|None) ---
    def _s_int(self, path: str, default: int) -> int:
        cur: Any = self.settings
        for p in path.split("."):
            cur = (cur or {}).get(p) if isinstance(cur, dict) else None
        try:
            return int(cur) if cur is not None else default
        except Exception:
            return default

    def _s_str(self, path: str, default: str) -> str:
        cur: Any = self.settings
        for p in path.split("."):
            cur = (cur or {}).get(p) if isinstance(cur, dict) else None
        return str(cur) if cur not in (None, "") else default

    def _s_bool(self, path: str, default: bool) -> bool:
        cur: Any = self.settings
        for p in path.split("."):
            cur = (cur or {}).get(p) if isinstance(cur, dict) else None
        return bool(cur) if cur is not None else default

    # ---- PDF → image (single render) ----
    def _limit_image_size(self, img: Any, max_side: int) -> Any:
        w, h = img.size
        scale = min(1.0, float(max_side) / float(max(w, h)))
        if scale < 1.0:
            img = img.resize((int(w * scale), int(h * scale)))
        return img

    def render_pdf_images(self, pdf_path: Path) -> List[Any]:
        if fitz is None:
            raise RuntimeError("PyMuPDF (fitz) is not installed")
        if Image is None:
            raise RuntimeError("Pillow is not installed")

        dpi = self._s_int("extract.render_dpi", 380)
        max_side = self._s_int("extract.max_side_px", 2000)
        use_unsharp = self._s_bool("extract.use_unsharp", True)
        use_autocontrast = self._s_bool("extract.use_autocontrast", True)

        doc = fitz.open(str(pdf_path))
        out: List[Any] = []
        for page in doc:
            # Pylance někdy nezná get_pixmap → ignorujeme typy (runtime OK)
            pix = page.get_pixmap(dpi=dpi)  # type: ignore[attr-defined]
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            img = self._limit_image_size(img, max_side)
            if use_unsharp or use_autocontrast:
                img = enhance_gray(img)
            out.append(img)
        return out

    # ---- VLM call (STRICT JSON) ----
    def _call_vlm_raw(self, prompt: str, images: List[Any]) -> str:
        if OpenAI is None:
            raise RuntimeError("openai SDK is not installed")
        api_key = get_api_key_from_env()
        if not api_key:
            raise RuntimeError("Missing OPENROUTER_API_KEY in environment/.env")

        base_url = self._s_str("llm.base_url", "https://openrouter.ai/api/v1")
        model = self._s_str("llm.model", "openai/gpt-4o-mini")
        temperature = float(self._s_str("llm.temperature", "0.0"))
        fmt = self._s_str("extract.image_format", "jpeg").upper()
        jpeg_q = self._s_int("extract.jpeg_quality", 85)

        parts: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
        for im in images:
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": to_data_url(im, fmt=fmt, quality=jpeg_q)},
                }
            )

        client: Any = OpenAI(base_url=base_url, api_key=api_key)
        messages: Any = [{"role": "user", "content": parts}]
        resp: Any = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
        )
        return resp.choices[0].message.content or ""

    def _try_parse_json(
        self, text: str
    ) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        try:
            return json.loads(text), None
        except Exception as e:
            start, end = text.find("{"), text.rfind("}")
            if 0 <= start < end:
                try:
                    return json.loads(text[start : end + 1]), None
                except Exception as e2:
                    return None, str(e2)
            return None, str(e)

    def _json_repair(self, text: str) -> str:
        t = text.strip().lstrip("`").rstrip("`").replace("\r", "")
        return t.replace(",}\n", "}\n").replace(",}", "}").replace(",]", "]")

    def call_vlm_json(self, prompt: str, images: List[Any]) -> Dict[str, Any]:
        raw = self._call_vlm_raw(prompt, images)
        data, err = self._try_parse_json(raw)
        if err:
            data, err = self._try_parse_json(self._json_repair(raw))
        if err or not isinstance(data, dict):
            raise ValueError(f"VLM JSON parse failed: {err or 'invalid structure'}")
        return data

    # ---- Consolidation / validation ----
    def _mmss_pair(self, s: str | None) -> Optional[Tuple[str, int]]:
        if not s:
            return None
        s = norm_nfkc(s)
        m = re.search(r"(\d{1,2})\s*[:m]\s*([0-5]\d)", s)
        if not m:
            return None
        mm, ss = int(m.group(1)), int(m.group(2))
        return (f"{mm:02d}:{ss:02d}", mm * 60 + ss)

    def _consolidate(self, raw: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        seen = set()
        for t in raw:
            title = norm_nfkc(str(t.get("title", "")))
            if not title:
                continue
            side = str(t.get("side", "")).strip().upper()
            pos = t.get("position")

            # umíme vytáhnout "A1" z úvodu titulku
            if not side or not pos:
                m = re.match(r"^\s*([A-D])\s*[-\.]?\s*(\d{1,2})\b", title, flags=re.I)
                if m:
                    side = side or m.group(1).upper()
                    if not pos:
                        try:
                            pos = int(m.group(2))
                        except Exception:
                            pass

            # čas
            d = self._mmss_pair(
                str(t.get("duration_formatted") or t.get("duration") or "")
            )
            if not d:
                continue
            d_fmt, d_sec = d

            # typy/renumerace
            if isinstance(pos, str) and pos.isdigit():
                pos = int(pos)
            pos = pos if isinstance(pos, int) and pos > 0 else 0

            key = (title.lower(), side, d_fmt)
            if key in seen:
                continue
            seen.add(key)

            out.append(
                {
                    "title": title,
                    "side": side or "",
                    "position": pos,
                    "duration_seconds": int(d_sec),
                    "duration_formatted": d_fmt,
                }
            )

        # per-side pořadí 1..n
        by_side: Dict[str, List[Dict[str, Any]]] = {}
        for t in out:
            by_side.setdefault(t["side"], []).append(t)

        final: List[Dict[str, Any]] = []
        for s, tr in by_side.items():
            tr = sorted(
                tr,
                key=lambda x: (x["position"] if x["position"] > 0 else 999, x["title"]),
            )
            need_fix = (len([x for x in tr if x["position"] > 0]) != len(tr)) or (
                len({x["position"] for x in tr if x["position"] > 0})
                != len([x for x in tr if x["position"] > 0])
            )
            if need_fix:
                for i, x in enumerate(tr, start=1):
                    x["position"] = i
            final.extend(tr)
        return final

    def _side_totals(self, tracks: List[Dict[str, Any]]) -> Dict[str, str]:
        from collections import defaultdict

        acc: DefaultDict[str, int] = defaultdict(int)
        for t in tracks:
            s = (t.get("side") or "").strip()
            if s:
                acc[s] += int(t.get("duration_seconds", 0) or 0)
        return {s: f"{sec//60:02d}:{sec%60:02d}" for s, sec in acc.items()}

    # ---- Public pipeline (SINGLE PASS per PAGE → agregace do jednoho výsledku za soubor) ----
    def analyze_pdf(self, pdf_path: Path) -> List[PageResult]:
        t_all = time.perf_counter()
        try:
            images = self.render_pdf_images(pdf_path)
        except Exception as e:
            return [
                PageResult(
                    page_index=-1,
                    success=False,
                    duration_s=0.0,
                    error=f"render error: {e}",
                )
            ]

        primary_prompt = self._s_str("prompts.primary", "")
        extra = self._s_str("prompts.user_instructions", "")
        if extra:
            primary_prompt = primary_prompt.rstrip() + "\n" + extra

        all_tracks: List[Dict[str, Any]] = []
        pages_ok = 0
        page_results: List[PageResult] = []

        for i, im in enumerate(images):
            t0 = time.perf_counter()
            try:
                jd = self.call_vlm_json(primary_prompt, [im])
                raw = list(jd.get("tracks", []) or [])
                cons = self._consolidate(raw)
                payload = {
                    "source_file": pdf_path.name,
                    "path_id": f"{pdf_path.name}#page{i+1}",
                    "tracks": cons,
                    "side_durations": self._side_totals(cons),
                }
                # validace pydanticem (pokud k dispozici)
                try:
                    valid = cast(Any, ExportModel)(**cast(Dict[str, Any], payload))
                    payload = json.loads(cast(Any, valid).model_dump_json())  # type: ignore
                except Exception:
                    pass

                dur = time.perf_counter() - t0
                page_results.append(
                    PageResult(
                        page_index=i, success=True, duration_s=dur, export=payload
                    )
                )
                all_tracks.extend(cons)
                pages_ok += 1
            except Exception as e:
                dur = time.perf_counter() - t0
                page_results.append(
                    PageResult(
                        page_index=i, success=False, duration_s=dur, error=str(e)
                    )
                )

        # agregovaný výsledek za celé PDF (to používá GUI + export)
        agg_tracks = self._consolidate(all_tracks)
        final_payload = {
            "source_file": pdf_path.name,
            "path_id": f"{pdf_path.name}#ALL",
            "tracks": agg_tracks,
            "side_durations": self._side_totals(agg_tracks),
        }
        try:
            valid = cast(Any, ExportModel)(**cast(Dict[str, Any], final_payload))
            final_payload = json.loads(cast(Any, valid).model_dump_json())  # type: ignore
        except Exception:
            pass

        self.log(
            f"Processed {pdf_path.name} in {time.perf_counter()-t_all:.1f}s, sides={sorted(set((t.get('side') or '').strip() for t in agg_tracks if (t.get('side') or '').strip()))}, tracks={len(agg_tracks)}"
        )

        # vrátíme jediný PageResult, aby GUI dělalo 1 řádek na stranu desky (ne na stránku PDF)
        return [
            PageResult(
                page_index=0,
                success=True,
                duration_s=time.perf_counter() - t_all,
                export=final_payload,
            )
        ]

    def analyze_document(self, pdf_path: Path) -> AggregatedResult:
        """
        Analyzuje celý dokument a vrátí agregovaný výsledek.

        Tato metoda nahrazuje analyze_pdf s jasnějším kontraktem:
        - Vrací jeden AggregatedResult místo List[PageResult] s jediným prvkem
        - Jasně odděluje logiku analýzy od agregace
        - Lepší error handling
        """
        t_all = time.perf_counter()

        try:
            images = self.render_pdf_images(pdf_path)
        except Exception as e:
            return AggregatedResult(
                source_file=pdf_path.name,
                tracks=[],
                side_durations={},
                success=False,
                duration_s=time.perf_counter() - t_all,
                error=f"render error: {e}",
            )

        primary_prompt = self._s_str("prompts.primary", "")
        extra = self._s_str("prompts.user_instructions", "")
        if extra:
            primary_prompt = primary_prompt.rstrip() + "\n" + extra

        all_tracks: List[Dict[str, Any]] = []
        pages_ok = 0

        for i, im in enumerate(images):
            try:
                jd = self.call_vlm_json(primary_prompt, [im])
                raw = list(jd.get("tracks", []) or [])
                cons = self._consolidate(raw)
                all_tracks.extend(cons)
                pages_ok += 1
            except Exception as e:
                self.log(f"Error processing page {i+1} of {pdf_path.name}: {e}")
                # Pokračujeme s dalšími stránkami i při chybě na jedné stránce

        if pages_ok == 0:
            return AggregatedResult(
                source_file=pdf_path.name,
                tracks=[],
                side_durations={},
                success=False,
                duration_s=time.perf_counter() - t_all,
                error="No pages processed successfully",
            )

        # Agregace všech tracků
        agg_tracks = self._consolidate(all_tracks)
        side_durations = self._side_totals(agg_tracks)

        duration = time.perf_counter() - t_all
        self.log(
            f"Processed {pdf_path.name} in {duration:.1f}s, "
            f"sides={sorted(set((t.get('side') or '').strip() for t in agg_tracks if (t.get('side') or '').strip()))}, "
            f"tracks={len(agg_tracks)}"
        )

        return AggregatedResult(
            source_file=pdf_path.name,
            tracks=agg_tracks,
            side_durations=side_durations,
            success=True,
            duration_s=duration,
        )

    # ---- Export helpers (po stranách desky) ----
    def export_results(self, pdf_path: Path, results: List[PageResult]) -> List[Path]:
        out_dir = Path(self.settings["export"]["default_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        written: List[Path] = []

        # čekáme jediný agregát
        agg = next((r for r in results if r.success and r.export), None)
        if not agg or not agg.export:
            return written

        export = agg.export
        tracks = export.get("tracks", []) or []
        by_side: Dict[str, List[Dict[str, Any]]] = {}
        for t in tracks:
            s = (t.get("side") or "").strip() or "?"
            by_side.setdefault(s, []).append(t)

        for side, items in by_side.items():
            payload = {
                "source_file": pdf_path.name,
                "path_id": f"{pdf_path.name}#Side_{side}",
                "tracks": items,
                "side_durations": {side: self._side_totals(items).get(side, "00:00")},
            }
            p = out_dir / f"{pdf_path.stem}_Side_{side}.json"
            p.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            written.append(p)

        return written

    def export_aggregated_results(
        self, pdf_path: Path, result: AggregatedResult
    ) -> List[Path]:
        """Export výsledků z AggregatedResult (nové rozhraní)."""
        out_dir = Path(self.settings["export"]["default_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        written: List[Path] = []

        if not result.success or not result.tracks:
            return written

        tracks = result.tracks
        by_side: Dict[str, List[Dict[str, Any]]] = {}
        for t in tracks:
            s = (t.get("side") or "").strip() or "?"
            by_side.setdefault(s, []).append(t)

        for side, items in by_side.items():
            payload = {
                "source_file": result.source_file,
                "path_id": f"{result.source_file}#Side_{side}",
                "tracks": items,
                "side_durations": {side: self._side_totals(items).get(side, "00:00")},
            }
            p = out_dir / f"{pdf_path.stem}_Side_{side}.json"
            p.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            written.append(p)

        return written
