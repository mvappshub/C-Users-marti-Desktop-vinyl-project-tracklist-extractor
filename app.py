import io
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

try:
    from pydantic import BaseModel, Field, ValidationError, validator
except Exception:  # pragma: no cover
    BaseModel = object  # type: ignore
    def Field(*args, **kwargs):  # type: ignore
        return None
    class ValidationError(Exception):
        pass
    def validator(*args, **kwargs):  # type: ignore
        def wrap(fn):
            return fn
        return wrap

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None  # type: ignore

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None  # type: ignore

try:
    from openai import OpenAI
except Exception:  # pragma: no cover
    OpenAI = None  # type: ignore

from settings_store import SettingsStore, get_api_key_from_env


# ---------------- Pydantic export schema -----------------
class Track(BaseModel):  # type: ignore[misc]
    title: str
    side: str
    position: int = Field(ge=1)  # type: ignore[call-arg]
    duration_seconds: int = Field(ge=0)  # type: ignore[call-arg]
    duration_formatted: str

    @validator("duration_formatted")  # type: ignore[misc]
    def mmss(cls, v):
        if not isinstance(v, str) or ":" not in v:
            raise ValueError("duration must be MM:SS")
        mm, ss = v.split(":", 1)
        if not mm.isdigit() or not ss.isdigit():
            raise ValueError("duration must be MM:SS digits")
        return v


class ExportModel(BaseModel):  # type: ignore[misc]
    source_file: str
    path_id: str
    tracks: List[Track]
    side_durations: Dict[str, str]


# ---------------- Utility / logging -----------------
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


# ---------------- Core orchestrator -----------------
@dataclass
class PageResult:
    page_index: int
    success: bool
    duration_s: float
    error: Optional[str] = None
    export: Optional[Dict[str, Any]] = None


class AppCore:
    def __init__(self, settings_store: Optional[SettingsStore] = None, log_sink: LogFn = default_log_sink) -> None:
        self.settings_store = settings_store or SettingsStore()
        self.settings = self.settings_store.ensure_exists()
        self.log = log_sink

    # --------- PDF -> PIL Images ---------
    def render_pdf(self, pdf_path: Path) -> List[Any]:
        if fitz is None:
            raise RuntimeError("PyMuPDF (fitz) is not installed")
        if Image is None:
            raise RuntimeError("Pillow is not installed")

        dpi = int(self.settings.get("extract", {}).get("dpi", 350))
        max_side = int(self.settings.get("extract", {}).get("max_side_px", 2000))
        images: List[Any] = []
        doc = fitz.open(str(pdf_path))
        for page in doc:
            pix = page.get_pixmap(dpi=dpi)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            img = self._limit_image_size(img, max_side)
            images.append(img)
        return images

    def _limit_image_size(self, img: Any, max_side: int) -> Any:
        w, h = img.size
        scale = min(1.0, float(max_side) / float(max(w, h)))
        if scale < 1.0:
            nw, nh = int(w * scale), int(h * scale)
            img = img.resize((nw, nh))
        return img

    # --------- LLM call via OpenRouter (OpenAI SDK) ---------
    def call_openrouter_vision(self, images: List[Any]) -> str:
        if OpenAI is None:
            raise RuntimeError("openai SDK is not installed")

        base_url = str(self.settings.get("llm", {}).get("base_url"))
        model = str(self.settings.get("llm", {}).get("model"))
        temperature = float(self.settings.get("llm", {}).get("temperature", 0.0))
        prompt = str(self.settings.get("prompt_template", ""))
        api_key = get_api_key_from_env()
        if not api_key:
            raise RuntimeError("Missing OPENROUTER_API_KEY in environment/.env")

        fmt = str(self.settings.get("extract", {}).get("image_format", "jpeg")).upper()
        jpeg_q = int(self.settings.get("extract", {}).get("jpeg_quality", 85))

        parts: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
        for im in images:
            url = to_data_url(im, fmt=fmt, quality=jpeg_q)
            parts.append({"type": "image_url", "image_url": {"url": url}})

        client = OpenAI(base_url=base_url, api_key=api_key)
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": parts}],
                temperature=temperature,
            )
            content = resp.choices[0].message.content or ""
            return content
        except Exception as e:
            raise RuntimeError(f"OpenRouter request failed: {e}")

    # --------- JSON parse + Pydantic validate + repair loop ---------
    def parse_and_validate(self, raw_text: str) -> Dict[str, Any]:
        # First attempt: strict JSON parse
        data, err = self._try_parse_json(raw_text)
        if err:
            self.log(f"JSON parse failed, attempting repair: {err}")
            repaired = self._json_repair_heuristics(raw_text)
            data, err = self._try_parse_json(repaired)
        if err:
            raise ValueError(f"JSON parsing failed after repair: {err}")

        # Validate with pydantic; if fails, attempt a minimal type coercion
        try:
            model = ExportModel(**data)  # type: ignore[arg-type]
            dump = getattr(model, "model_dump_json", None)
            if callable(dump):
                return json.loads(dump())
            return json.loads(model.json())  # type: ignore[attr-defined]
        except ValidationError as ve:
            self.log(f"Validation error, attempting gentle coercion: {ve}")
            coerced = self._coerce_types(data)
            model = ExportModel(**coerced)  # may still raise
            dump = getattr(model, "model_dump_json", None)
            if callable(dump):
                return json.loads(dump())
            return json.loads(model.json())  # type: ignore[attr-defined]

    def _try_parse_json(self, text: str) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        try:
            return json.loads(text), None
        except Exception as e:
            # attempt to extract first {...} block
            start = text.find("{")
            end = text.rfind("}")
            if 0 <= start < end:
                snippet = text[start : end + 1]
                try:
                    return json.loads(snippet), None
                except Exception as e2:
                    return None, str(e2)
            return None, str(e)

    def _json_repair_heuristics(self, text: str) -> str:
        # remove markdown fencing and hints
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.lstrip("`")
        if cleaned.endswith("```"):
            cleaned = cleaned.rstrip("`")
        cleaned = cleaned.replace("\r", "")
        # Drop trailing commas in objects/arrays naive fix
        cleaned = cleaned.replace(",}\n", "}\n").replace(",}", "}").replace(",]", "]")
        return cleaned

    def _coerce_types(self, data: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(data)
        tracks = out.get("tracks")
        if isinstance(tracks, list):
            for t in tracks:
                if isinstance(t, dict):
                    if "position" in t and isinstance(t["position"], str) and t["position"].isdigit():
                        t["position"] = int(t["position"])
                    if "duration_seconds" in t and isinstance(t["duration_seconds"], str) and t["duration_seconds"].isdigit():
                        t["duration_seconds"] = int(t["duration_seconds"])
        return out

    # --------- Public pipeline ---------
    def analyze_pdf(self, pdf_path: Path) -> List[PageResult]:
        start_all = time.perf_counter()
        try:
            images = self.render_pdf(pdf_path)
        except Exception as e:
            return [PageResult(page_index=-1, success=False, duration_s=0.0, error=f"render error: {e}")]

        page_results: List[PageResult] = []
        for idx, img in enumerate(images):
            t0 = time.perf_counter()
            try:
                text = self.call_openrouter_vision([img])
                data = self.parse_and_validate(text)
                dur = time.perf_counter() - t0
                page_results.append(PageResult(page_index=idx, success=True, duration_s=dur, export=data))
            except Exception as e:
                dur = time.perf_counter() - t0
                page_results.append(PageResult(page_index=idx, success=False, duration_s=dur, error=str(e)))
        total = time.perf_counter() - start_all
        self.log(f"Processed {pdf_path.name} in {total:.1f}s, pages={len(images)}")
        return page_results

    # --------- Export helpers ---------
    def export_json(self, data: Dict[str, Any], out_path: Path) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def export_results(self, pdf_path: Path, results: List[PageResult]) -> List[Path]:
        out_dir = Path(self.settings.get("export", {}).get("default_dir", "exports"))
        written: List[Path] = []
        for r in results:
            if r.success and r.export:
                out_path = out_dir / f"{pdf_path.stem}_page{r.page_index+1}.json"
                self.export_json(r.export, out_path)
                written.append(out_path)
        return written


# ---------------- Simple CLI entry for manual run -----------------
def main() -> None:  # pragma: no cover
    from dotenv import load_dotenv
    load_dotenv()  # load .env for OPENROUTER_API_KEY

    ss = SettingsStore()
    ss.ensure_exists()
    core = AppCore(ss)

    # Minimal inline CLI: user can pass a folder path via env or default current
    input_dir = os.getenv("FCS_INPUT_DIR", ".")
    base = Path(input_dir)
    if not base.exists():
        print(f"Input directory not found: {base}")
        return
    pdfs = sorted([p for p in base.glob("*.pdf")])
    if not pdfs:
        print("No PDFs found. Set FCS_INPUT_DIR or drop PDFs next to app.py.")
        return

    for pdf in pdfs:
        results = core.analyze_pdf(pdf)
        # Export JSONs per successful page
        written = core.export_results(pdf, results)
        # Detailed log
        times = [r.duration_s for r in results if r.success]
        p50 = sorted(times)[int(0.5 * (len(times) - 1))] if times else 0.0
        p95 = sorted(times)[int(0.95 * (len(times) - 1))] if times else 0.0
        for r in results:
            status = "OK" if r.success else f"ERR: {r.error}"
            print(f"  page {r.page_index+1}: {status} in {r.duration_s:.2f}s")
        ok = sum(1 for r in results if r.success)
        print(f"{pdf.name}: {ok}/{len(results)} pages OK | p50={p50:.2f}s p95={p95:.2f}s")
        if written:
            print("  Exported:")
            for p in written:
                print(f"    {p}")


if __name__ == "__main__":  # pragma: no cover
    main()
