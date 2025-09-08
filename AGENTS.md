# AGENTS.md

## Cíl
Codex pracuje stylem „PLÁN → malý krok → verifikace → commit/PR“, změny vždy reversibilní.

## Prostředí (Windows)
- OS: Windows 10/11, shell: PowerShell
- Python: 3.11+
- Venv (volitelné aktivovat, příkazy níže volají interpreter přímo):
  - `python -m venv .venv`
  - `.\.venv\Scripts\Activate.ps1`

## Instalace (dev)
- `.\.venv\Scripts\python.exe -m pip install -U pip setuptools wheel`
- `.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt`

## Instalace (runtime)
- `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`

## Verifikace (spouštěj po každé úpravě)
- Lint: `.\.venv\Scripts\python.exe -m ruff check .`
- Format check: `.\.venv\Scripts\python.exe -m black --check .`
- Types: `.\.venv\Scripts\python.exe -m mypy .`
- Tests: `.\.venv\Scripts\python.exe -m pytest -q`

## Spuštění aplikace
- `.\.venv\Scripts\python.exe .\gui.py`

## Pravidla pro Codex
1) Nejprve vyrob **PLAN** (K1..Kn: cíl, dotčené soubory, verifikace, riziko).  
2) Po mém schválení proveď **jen K1**: ukaž diff → spusť „Verifikace“.  
3) Při chybě oprav a opakuj; teprve pak commit/PR.  
4) Žádný síťový přístup a zásahy mimo workspace bez povolení.  
5) Změny < ~150 řádků; bez mazání bez náhrady (nejdřív deprecate, pak úklid).

## Poznámky k projektu
- Primární soubory: `app.py`, `gui.py` (entrypoint), `settings_store.py`.
- GUI: Tk/CustomTkinter → hlídat thread-safety a disable/enable tlačítek při běhu.
