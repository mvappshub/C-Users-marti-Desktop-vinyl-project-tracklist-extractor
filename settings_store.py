import json
import os
from pathlib import Path
from typing import Any, Dict, Set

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
        "window_style": "mica",  # mica|acrylic|dark|normal
    },
}


# Only keys actually used by the app/UI (dot-paths)
SCHEMA_ALLOWLIST: set[str] = {
    # input
    "input.default_dir",
    # export
    "export.default_dir",
    "export.auto",
    # extract
    "extract.render_dpi",
    "extract.max_side_px",
    "extract.image_format",
    "extract.jpeg_quality",
    "extract.use_unsharp",
    "extract.use_autocontrast",
    # llm
    "llm.base_url",
    "llm.model",
    "llm.temperature",
    # prompts
    "prompts.primary",
    "prompts.user_instructions",
    # ui
    "ui.window_geometry",
    "ui.base_font_family",
    "ui.base_font_size",
    "ui.heading_font_size",
    "ui.treeview_row_height",
    "ui.ui_update_interval_ms",
    "ui.window_style",
}


def _flatten_keys(d: Dict[str, Any], prefix: str = "") -> Set[str]:
    out: Set[str] = set()
    for k, v in d.items():
        p = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out |= _flatten_keys(v, p)
        else:
            out.add(p)
    return out


def prune_unknown(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Return copy of settings pruned to SCHEMA_ALLOWLIST.

    Keeps section structure; removes unknown leaves.
    """

    def _pr(d: Dict[str, Any], prefix: str = "") -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in d.items():
            p = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                sub = _pr(v, p)
                if sub:  # keep non-empty sections
                    out[k] = sub
            else:
                if p in SCHEMA_ALLOWLIST:
                    out[k] = v
        return out

    return _pr(settings)


class SettingsStore:
    def __init__(self, path: Path | str = "settings.json") -> None:
        self.path = Path(path)
        # captured on last load/save for GUI audit logging
        self.last_removed_keys: list[str] = []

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
        merged = self._deep_merge(DEFAULT_SETTINGS, data)
        before = _flatten_keys(merged)
        pruned = prune_unknown(merged)
        after = _flatten_keys(pruned)
        removed = sorted(x for x in before - after)
        self.last_removed_keys = removed
        return pruned

    def save(self, settings: Dict[str, Any]) -> None:
        # compare against current on-disk keys to report removed ones
        try:
            current = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            current = {}
        prev_keys = _flatten_keys(current) if isinstance(current, dict) else set()

        merged = self._deep_merge(DEFAULT_SETTINGS, settings)
        pruned = prune_unknown(merged)
        new_keys = _flatten_keys(pruned)
        self.last_removed_keys = sorted(x for x in prev_keys - new_keys)

        self.path.write_text(
            json.dumps(pruned, ensure_ascii=False, indent=2), encoding="utf-8"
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
