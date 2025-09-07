# /settings-tab — Build inline Settings tab

Implement a Settings tab in gui.py that:
- Loads and writes settings.json via settings_store.py
- Edits llm.base_url, llm.model, llm.temperature, extract.dpi, prompt_template, export.default_dir
- Shows Save/Reload buttons (inline), no modal dialogs
- Never shows the API key (it’s in .env)
