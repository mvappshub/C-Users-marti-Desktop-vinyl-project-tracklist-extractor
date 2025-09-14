# Vinyl Project – Tracklist Extractor

Desktop utility for extracting and exporting tracklists from streaming pages and images. GUI built with Tk/CustomTkinter. See `AGENTS.md` for development workflow.

## Development

- Python 3.11+
- Create venv: `python -m venv .venv`
- Install dev deps: `./.venv/Scripts/python.exe -m pip install -U pip setuptools wheel && ./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt`
- Verification: ruff, black, mypy, pytest (see `AGENTS.md`).

## Run

`./.venv/Scripts/python.exe ./gui.py`

