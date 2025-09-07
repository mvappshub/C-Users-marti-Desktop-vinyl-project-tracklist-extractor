Rozumím. Udělal jsem to přesně **podle té šablony** z Part IV a přepsal vše do češtiny, s tvými požadavky:

* **Windows-only**, **GUI v tkinter/customtkinter**
* **Poskytovatel LLM pouze OpenRouter.ai** (OpenAI SDK s `base_url=https://openrouter.ai/api/v1`)
* **Žádná vyskakovací okna**
* **GUI a nastavení odděleně** (architektura: `app.py`, `gui.py`, `settings_store.py`, `.env`; runtime `settings.json`)
* **Všechna nastavení + prompt** jsou v `settings.json` a **měnitelné v záložce Nastavení** v GUI; **API klíč je jen v `.env`**

### Hotové soubory (podle šablony)

* [NOTES.md](sandbox:/mnt/data/NOTES.md)  ← **vytvořeno přesně dle “STRICT TEMPLATE – Follow This Exactly”**
* [CLAUDE.md](sandbox:/mnt/data/CLAUDE.md)
* [.cursorrules](sandbox:/mnt/data/.cursorrules)
* [.windsurfrules](sandbox:/mnt/data/.windsurfrules)
* [.clinerules/config.md](sandbox:/mnt/data/.clinerules/config.md)
* [AGENTS.md](sandbox:/mnt/data/AGENTS.md)

Chceš teď hned vygenerovat i **skeleton kódu** (`app.py`, `gui.py`, `settings_store.py`) přesně dle těchto NOTES (oddělené vrstvy, bez popupů, s taby a `settings.json`)?
