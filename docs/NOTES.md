# NOTES.md - AI Agent Instructions for Final Cue Sheet Checker

## 🎯 Project Overview

You're building **Final Cue Sheet Checker** for someone with programming experience. Please:
- Explain efficiently with best practices
- Provide working code with clear comments
- Keep Windows-only constraints, no pop-up dialogs, and OpenRouter-only LLM provider
- Balance simplicity with best practices

## 📚 What We're Building

**App:** Final Cue Sheet Checker
**Purpose:** Automatizovaný nástroj pro extrakci tracklistů z variabilních PDF (včetně skenů) do striktního JSONu, s GUI pro kontrolu, korekci a export.
**Tech Stack:** 
- **Frontend Framework:** tkinter / customtkinter — jednoduché desktop GUI na Windows, bez externího JS, rychlé dodání MVP
- **Backend/Database:** Python moduly + lokální souborové úložiště (žádná DB v MVP) — nižší složitost, okamžitý start
- **Deployment Platform:** PyInstaller onefile `.exe` pro Windows — snadné doručení bez instalace Pythonu
**Learning Goals:** PyMuPDF (render PDF→obrázky), extrakce přes OpenRouter (OpenAI SDK), validace Pydantic, řízené parsování JSON (LangChain), návrh GUI v tkinter/customtkinter

## 🛠 Setup Instructions

### Prerequisites Check
```bash
# Ensure these are installed:
python --version   # 3.12.x (Windows 10/11, x64)
pip --version      # aktuální
git --version      # libovolná novější
```

### Project Initialization
```bash
# 1) Venv (PowerShell)
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2) Závislosti
python -m pip install -U pip
pip install customtkinter pymupdf pydantic langchain openai tenacity pillow python-dotenv

# 3) Prostředí
# .env musí obsahovat POUZE: OPENROUTER_API_KEY=xxxxx
# base_url a další nastavení budou v settings.json (runtime)

# 4) Spuštění (po vytvoření souborů app.py/gui.py/settings_store.py)
python app.py
```

### Project Structure
```
final-cue-sheet-checker/
├── app.py               # orchestrátor (logika: PDF→IMG→LLM→validace→export), callbacks pro GUI
├── gui.py               # pouze GUI (tkinter/customtkinter), volá callbacky z app.py
├── settings_store.py    # správa settings.json (načti/ulož/defaulty/validace)
├── .env                 # jen OPENROUTER_API_KEY
└── (settings.json)      # runtime soubor; vytváří se/aktualizuje z GUI (záložka Nastavení)
```

## 🚀 Implementation Phases

### Phase 1: Foundation (Týden 1)
**Goal:** Základní pipeline PDF→IMG→LLM→JSON + validace + skeleton GUI a nastavení

1. **PDF ingest a render**
   - Kroky: PyMuPDF otevře PDF, každou stránku renderuj @ ~300–400 DPI do PIL Image (paměť).
   - Expected outcome: seznam obrázků pro každou stránku.

2. **LLM klient (OpenRouter-only) + prompt builder**
   - Kroky: OpenAI SDK s `base_url` ze settings.json; prompt z `settings.json`.
   - Expected outcome: surový textový výstup s JSON návrhem.

3. **JSON guard a validace (Pydantic)**
   - Kroky: LangChain JsonOutputParser (pouze parsing), Pydantic schéma, repair loop na drobné chyby.
   - Expected outcome: validní datová struktura dle schématu.

3. **Test Foundation**
   - Action: E2E na 1 PDF (digitální i sken).
   - Expected: bez pádů, vznikne validní JSON návrh.

### Phase 2: Core Features (Týden 2–3)
**Goal:** Implement the main functionality

#### Feature 1: Nahrání PDF (multi-file) + podpora digitálních i skenovaných PDF
**Learning Focus:** práce se souborovým systémem a PyMuPDF
1. **Create Module**
   ```python
   # File: app.py (část logiky)
   from pathlib import Path
   import fitz  # PyMuPDF

   def list_pdfs(input_dir: Path) -> list[Path]:
       return sorted([p for p in input_dir.glob("*.pdf") if p.is_file()])

   def render_pages(pdf_path: Path, dpi: int) -> list:
       doc = fitz.open(pdf_path)
       images = []
       for page in doc:
           pix = page.get_pixmap(dpi=dpi)
           images.append(pix.tobytes("png"))
       return images
   ```
2. **Connect to App**
   - Where: `app.py` orchestruje, `gui.py` volá callback `on_analyze(files)`.
   - How: výsledky uložit do paměťového modelu, stav poslat do GUI.
   - Why: sjednocený vstup pro další kroky.

3. **Test Feature**
   - Action: přidej 2 PDF do seznamu, spusť „Analyzovat“.
   - Expected: zobrazen průběh v záložce **Log** bez pop‑upů.

#### Feature 2: Automatická extrakce tracků
**Learning Focus:** vision chat přes OpenRouter, data URL obrázků
1. **Create Module**
   ```python
   # File: app.py (část logiky)
   import os, base64
   from io import BytesIO
   from PIL import Image
   from openai import OpenAI

   def pil_from_png_bytes(b: bytes) -> Image.Image:
       return Image.open(BytesIO(b))

   def to_data_url(img: Image.Image) -> str:
       buf = BytesIO(); img.save(buf, format="PNG")
       b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
       return "data:image/png;base64," + b64

   def call_openrouter_vision(images_pil: list[Image.Image], prompt: str, base_url: str, model: str, api_key: str) -> str:
       client = OpenAI(base_url=base_url, api_key=api_key)
       parts = [{{"type": "text", "text": prompt}}]
       for im in images_pil:
           parts.append({{"type": "image_url", "image_url": {{"url": to_data_url(im)}}}})
       resp = client.chat.completions.create(
           model=model,
           messages=[{{"role": "user", "content": parts}}],
           temperature=0
       )
       return resp.choices[0].message.content
   ```
2. **Connect to App**
   - Where: `app.py` (pipeline); `gui.py` tlačítko „Analyzovat“ zavolá callback.
   - How: načti `base_url`, `model`, `prompt` ze `settings.json`; API klíč z `.env`.
   - Why: OpenRouter-only provider dle požadavku.

3. **Test Feature**
   - Action: analyzuj PDF se 2–3 stránkami.
   - Expected: text s JSON výstupem v Logu; pokračuj na parsing.

#### Feature 3: Validace a detekce nesrovnalostí
**Learning Focus:** Pydantic a pravidla domény
1. **Create Module**
   ```python
   # File: app.py (část logiky)
   from pydantic import BaseModel, Field, validator
   from typing import Dict, List

   class Track(BaseModel):
       title: str
       side: str
       position: int = Field(ge=1)
       duration_seconds: int = Field(ge=0)
       duration_formatted: str

       @validator("duration_formatted")
       def mmss(cls, v, values):
           assert ":" in v and len(v.split(":")) == 2, "Čas musí být MM:SS"
           return v

   class Export(BaseModel):
       source_file: str
       path_id: str
       tracks: List[Track]
       side_durations: Dict[str, str]
   ```
2. **Connect to App**
   - Where: `app.py` (parse → validate → repair loop).
   - How: při chybách vytvoř položky „varování/chyba“ pro GUI (inline).
   - Why: 100% validní JSON.

3. **Test Feature**
   - Action: vlož úmyslné chyby (např. „04:5“).
   - Expected: zobrazeno varování v **Detaily** + **Log**.

#### Feature 4: Manuální korekce v UI (inline, bez pop‑up)
**Learning Focus:** editace buněk v `ttk.Treeview`/custom overlay
1. **Create Component/Module**
   ```python
   # File: gui.py (UI only)
   # Vytvoř tab „Detaily“ s editovatelnými buňkami a voláním callbacku on_edit_cell(...)
   ```
2. **Connect to App**
   - Where: `app.py` registruje callbacky; po editaci revaliduj.
   - Why: rychlá oprava bez re-run celé extrakce.

3. **Test Feature**
   - Action: uprav název/čas; sleduj stav.
   - Expected: validace „OK“, export povolen.

#### Feature 5: Export striktního JSON
**Learning Focus:** serializace a součty stran
1. **Create Module**
   ```python
   # File: app.py (část logiky)
   import json
   from pathlib import Path

   def export_json(data: dict, out_path: Path):
       out_path.parent.mkdir(parents=True, exist_ok=True)
       out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
   ```
2. **Connect to App**
   - Where: GUI inline pole pro cestu + tlačítko „Export JSON“ (bez nativních dialogů).
   - Expected: soubor vytvořen; stav v **Log**.

#### Feature 6: Přehled zpracování (OK/varování/chyba) + Summary
**Learning Focus:** agregace stavů a UX
1. **Status model**
   - počítej počty varování/chyb na stranu; krátké shrnutí
2. **UI indikace**
   - barevné štítky/stavy; kliknutí na stranu otevře detaily

### Phase 3: Polish & Deploy (Týden 3)
**Goal:** Make it production-ready

1. **Add Error Handling**
   ```python
   # příklad
   try:
       ...
   except Exception as e:
       log_write(f"Chyba: {e}")  # zobraz do Log tabu, ne popup
   ```

2. **Style & Responsiveness**
   - customtkinter: jednotné téma, čitelnost tabulek, progress indikátor
   - okno 1200×800+, škálování widgetů

3. **Deploy to Windows (.exe)**
   - Step 1: `pip install pyinstaller`
   - Step 2: `pyinstaller -F -w app.py -n fcs-checker`
   - Step 3: ověř běh `.exe` (inline log, žádné popupy)

## 💡 Learning Resources

### Pro tkinter/customtkinter:
- **Quick Start:** tkinter (oficiální dokumentace), customtkinter (GitHub)
- **Deep Dive:** widgety, Treeview, vlastní cell editor
- **Common Patterns:** tably, layout grid/pack

### Pro PyMuPDF:
- **Quick Start:** pymupdf docs
- **Deep Dive:** render stránek, Pixmap, DPI
- **Common Patterns:** práce s velkými PDF

### Pro OpenRouter (OpenAI SDK):
- **Setup:** base_url + API key v .env
- **Vision input:** `image_url` s data URL
- **Parsing:** LangChain JsonOutputParser

### When Stuck:
1. **Community:** GitHub Issues (customtkinter, PyMuPDF, OpenAI)
2. **Documentation:** výše uvedené
3. **AI Help:** „Vysvětli krok X a navrhni minimální příklad v Pythonu“

## 🐛 Common Issues & Solutions

### "Model vrátil nevalidní JSON"
**Why it happens:** halucinace, drobné syntaktické chyby  
**Fix:** 
```bash
# použij repair loop + Pydantic; zpřesni prompt v settings.json
```

### "Pomalé zpracování PDF"
**Check these:**
1. Příliš vysoké DPI (zkus 300–350)
2. Nedostatečné dávkování stran
3. Velké obrázky bez komprese

### "UI nezobrazuje nové hodnoty"
- Ujisti se, že po změně dat provedeš re-render tabulky a přepočet stavů

## 📝 Code Patterns to Use

### „Component Structure“ pro GUI
```python
# gui.py: tvoř malé komponenty (toolbar, přehled, detaily, nastavení, log)
```

### „API Calls“ (OpenRouter wrapper)
```python
def run_extraction(images, settings, api_key):
    return call_openrouter_vision(images, settings["prompt_template"], settings["llm"]["base_url"], settings["llm"]["model"], api_key)
```

### „State Management“
```python
# app.py: centrální ProjectState + callbacky pro GUI
```

## 🧪 Testing Your Features

### Manual Testing Checklist:
- [ ] **Nahrání PDF:** PDF se objeví v přehledu
- [ ] **Extrakce:** vznikne návrh JSON (v Log)
- [ ] **Validace:** chyby/varování se zobrazí inline
- [ ] **Editace:** změna hodnot re-validuje záznam
- [ ] **Export:** uloží se validní JSON do cílové cesty
- [ ] **Error cases:** špatný formát PDF, dlouhé časy
- [ ] **No pop-ups:** vše inline v jednom okně

### Simple Automated Test:
```python
# příklad ověření formátu času
def mmss_to_seconds(s: str) -> int:
    m, s = map(int, s.split(":"))
    return m*60 + s
assert mmss_to_seconds("04:05") == 245
```

## 📊 Understanding the Architecture

### Data Flow:
```
[Uživatel] → [GUI/Callbacks] → [PDF ingest/render] → [OpenRouter extrakce] → [Parser/Validace]
→ [Stav+Varování] → [Editace v UI] → [Export JSON]
```

### Key Concepts Explained:
1. **PDF→IMG render:** sjednocení vstupu pro vizuální extrakci
2. **Vision extrakce:** čte rozvržení+text a vrací sémantická pole
3. **JSON guard:** vynutí striktní strukturu a opraví drobné chyby

## 🚀 Deployment Guide

### Pre-deployment:
- [ ] Vyčisti logy a debug výpisy
- [ ] Otestuj P0 funkce
- [ ] Aktualizuj README a settings.json defaulty
- [ ] Změř p50/p95 čas

### Deploy to Windows (.exe):
1. **Build**
   ```bash
   pyinstaller -F -w app.py -n fcs-checker
   ```
2. **Ověření**
   - Spusť binárku; projdi core cestu
3. **Distribuce**
   - Předej `.exe` + krátký návod

### Post-deployment:
- [ ] Ověř běh na cílovém OS
- [ ] Projdi hlavní uživatelskou cestu
- [ ] Nasbírej zpětnou vazbu

## 🎯 Definition of Done

Your MVP is complete when:
- [ ] All PRD features work: nahrání PDF, extrakce, validace, inline korekce, export, přehled stavů
- [ ] Code has helpful comments explaining the "why"
- [ ] README.md includes setup instructions
- [ ] Windows `.exe` je postavitelný a běží
- [ ] Rozumíš, jak jednotlivé části spolupracují

## 📁 Reference Documents

- **Requirements:** `part2-prd-mvp.md`
- **Technical Plan:** `part3-tech-design-mvp.md`
- **Research:** (pokud existuje)

## 💬 Final Notes

Remember:
- Vol jednoduchá řešení, která fungují
- Postupuj inkrementálně a testuj
- Cíl je funkční MVP, ne perfektní kód
- Žádné pop‑up okna; všechna nastavení (vč. promptu) v `settings.json` upravitelná v GUI; API klíč pouze v `.env`
