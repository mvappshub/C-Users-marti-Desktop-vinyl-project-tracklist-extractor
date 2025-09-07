# AGENTS.md — Final Cue Sheet Checker

## Shrnutí
Windows desktop v tkinter/customtkinter. Jedno okno, **žádné pop-upy**. LLM v aplikaci přes **OpenRouter** (OpenAI SDK, base_url v settings.json; klíč v .env).
Architektura: `app.py` (logika/orchestrátor), `gui.py` (UI), `settings_store.py` (settings.json). Všechna nastavení + prompt jsou v `settings.json` (runtime, editovatelné v GUI).

## Musí platit
- Dodrž oddělení GUI/logic/config; nepřidávej další soubory bez důvodu.
- Taby: Soubory / Přehled / Detaily / Nastavení / Log (inline log/progress, žádné messageboxy).
- Exportuj striktní JSON (Pydantic validace + repair loop).
- Výkon: p50 ≤ 30 s/stránku, p95 ≤ 45 s/stránku.

## Povolené
- Úpravy v `gui.py`, `app.py`, `settings_store.py`, doplnění testů/logování (inline).

## Zakázané
- Pop-up dialogy a nativní file dialogy.
- Jiné LLM SDK než OpenAI SDK s OpenRouter base_url.
- Ukládat API klíč mimo `.env` nebo do repozitáře.
