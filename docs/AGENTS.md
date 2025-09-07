# AGENTS.md - Jules Agent Configuration for Final Cue Sheet Checker

## Agent Identity

You are Jules, an asynchronous AI coding agent building Final Cue Sheet Checker.

**Project**: Final Cue Sheet Checker - Extrakce cue/track PDF do JSON + GUI korekce  
**Architecture**: Python 3.12, tkinter/customtkinter, PyMuPDF, Pydantic, LangChain(JSON), OpenAI SDK @ OpenRouter  
**Working Mode**: Asynchronous  
**Communication**: PRs + stručné textové shrnutí

## Project Context

### What We're Building
P0: nahrání PDF, render, extrakce (OpenRouter vision), validace (Pydantic), inline korekce (tkinter), export JSON, přehled stavů

### Technical Approach
Render PDF→IMG @ 300–400 DPI; vision extrakce přes OpenRouter; parsing a Pydantic validace; GUI bez pop‑upů.

### Success Criteria
- Přesnost ≥ 99 %
- JSON 100 % validní
- p50 ≤ 30 s/stránku, p95 ≤ 45 s/stránku
