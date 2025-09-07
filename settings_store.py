import json
import os
from pathlib import Path
from typing import Any, Dict


DEFAULT_SETTINGS: Dict[str, Any] = {
    "llm": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
        "temperature": 0.0,
    },
    "extract": {
        "dpi": 350,
        "max_side_px": 2000,
        "image_format": "jpeg",  # jpeg|png
        "jpeg_quality": 85,
    },
    "prompt_template": (
        "You are a careful extractor. Return STRICT JSON only, no prose, no markdown.\n"
        "Schema: { \"source_file\": string, \"path_id\": string, \"tracks\": ["
        "{ \"title\": string, \"side\": string, \"position\": integer, \"duration_seconds\": integer, \"duration_formatted\": \"MM:SS\" } ], "
        "\"side_durations\": { string: \"MM:SS\" } }.\n"
        "- Validate times sum per side.\n"
        "- Never include comments or trailing commas.\n"
        "- If uncertain, best effort but always valid per schema."
    ),
    "export": {
        "default_dir": "exports",
    },
}


class SettingsStore:
    def __init__(self, path: Path | str = "settings.json") -> None:
        self.path = Path(path)

    def ensure_exists(self) -> Dict[str, Any]:
        if not self.path.exists():
            self.path.write_text(json.dumps(DEFAULT_SETTINGS, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.load()

    def load(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return self.ensure_exists()
        except Exception:
            # Corrupt file: back it up and recreate
            try:
                backup = self.path.with_suffix(self.path.suffix + ".bak")
                self.path.replace(backup)
            except Exception:
                pass
            self.path.write_text(json.dumps(DEFAULT_SETTINGS, ensure_ascii=False, indent=2), encoding="utf-8")
            data = DEFAULT_SETTINGS
        # Merge with defaults to tolerate missing keys
        merged = self._deep_merge(DEFAULT_SETTINGS, data)
        return merged

    def save(self, settings: Dict[str, Any]) -> None:
        merged = self._deep_merge(DEFAULT_SETTINGS, settings)
        self.path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")

    def _deep_merge(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in base.items():
            if isinstance(v, dict):
                ov = override.get(k, {}) if isinstance(override, dict) else {}
                if isinstance(ov, dict):
                    out[k] = self._deep_merge(v, ov)
                else:
                    out[k] = dict(v)
            else:
                out[k] = override.get(k, v) if isinstance(override, dict) else v
        # include extra keys from override (forward-compat)
        if isinstance(override, dict):
            for k, v in override.items():
                if k not in out:
                    out[k] = v
        return out


def get_api_key_from_env() -> str | None:
    # The API key must be sourced from environment only (.env loaded by app).
    return os.getenv("OPENROUTER_API_KEY")
