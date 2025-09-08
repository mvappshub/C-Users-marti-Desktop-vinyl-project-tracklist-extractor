import json
import os
from pathlib import Path
from typing import Any, Dict

# Minimalistická single-pass konfigurace (žádné OCR, žádné layout/rows multipassy).
DEFAULT_SETTINGS: Dict[str, Any] = {
    "llm": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
        "alt_models": [],  # volitelné; může zůstat prázdné
        "temperature": 0.0,
    },
    "extract": {
        "render_dpi": 380,
        "max_side_px": 2000,
        "image_format": "jpeg",  # jpeg|png
        "jpeg_quality": 85,
        "use_unsharp": True,
        "use_autocontrast": True,
    },
    "prompts": {
        # Hlavní single-pass prompt (STRICT JSON)
        "primary": (
            "You are a tracklist extractor. Return STRICT JSON only.\n"
            'Schema: { "tracks": [ {'
            '"title": string, '
            '"side": string, '
            '"position": integer, '
            '"duration_seconds": integer, '
            '"duration_formatted": "MM:SS" } ] }.\n'
            "- Read only what is visible in the image. Do NOT invent rows.\n"
            "- Ignore headers/notes/logos/totals and words like: SIDE A/B, TOTAL, NOTES, PAUSE, SILENCE.\n"
            "- If side/position appears as a prefix (e.g., 'A1', 'B-02'), parse them into fields.\n"
            "- Normalize time to MM:SS (SS<60) and seconds. Skip rows without a reliable MM:SS.\n"
            "- Do not output comments or markdown, only valid JSON."
        ),
        # Volitelné drobné instrukce (přilepí se k primary, může být prázdné)
        "user_instructions": "",
        # Opravný průchod jsme vypnuli – necháváme prázdné; když ho později zapneš v app.py,
        # můžeš sem dopsat vlastní instrukce.
        "repair_pass": "",
    },
    "input": {
        "default_dir": str(Path.cwd()),  # GUI si může přepsat
    },
    "export": {"default_dir": "exports", "auto": True},
    "ui": {
        "window_geometry": "1200x800",
        "base_font_family": "Segoe UI",
        "base_font_size": 13,
        "heading_font_size": 12,
        "treeview_row_height": 28,
        "ui_update_interval_ms": 50,
    },
}


class SettingsStore:
    def __init__(self, path: Path | str = "settings.json") -> None:
        self.path = Path(path)

    def ensure_exists(self) -> Dict[str, Any]:
        if not self.path.exists():
            self.path.write_text(
                json.dumps(DEFAULT_SETTINGS, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return self.load()

    def load(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return self.ensure_exists()
        except Exception:
            # záloha a reset na defaulty při rozbitém JSONu
            try:
                backup = self.path.with_suffix(self.path.suffix + ".bak")
                self.path.replace(backup)
            except Exception:
                pass
            self.path.write_text(
                json.dumps(DEFAULT_SETTINGS, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            data = DEFAULT_SETTINGS
        return self._deep_merge(DEFAULT_SETTINGS, data)

    def save(self, settings: Dict[str, Any]) -> None:
        merged = self._deep_merge(DEFAULT_SETTINGS, settings)
        self.path.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _deep_merge(
        self, base: Dict[str, Any], override: Dict[str, Any]
    ) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in base.items():
            if isinstance(v, dict):
                ov = override.get(k, {}) if isinstance(override, dict) else {}
                out[k] = self._deep_merge(v, ov) if isinstance(ov, dict) else dict(v)
            else:
                out[k] = override.get(k, v) if isinstance(override, dict) else v
        if isinstance(override, dict):
            for k, v in override.items():
                if k not in out:
                    out[k] = v
        return out


def get_api_key_from_env() -> str | None:
    # používáme pouze OPENROUTER_API_KEY; .env si načítá GUI před během
    return os.getenv("OPENROUTER_API_KEY")
