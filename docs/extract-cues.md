# /extract-cues — Extract cue sheet JSON from PDF images

You are upgrading extraction quality on a Windows tkinter app.
Task:
1) Review `app.py` pipeline: PDF→IMG (PyMuPDF @ 350 DPI) → OpenRouter vision call → JSON parse/validate.
2) Ensure JSON matches strict schema and add repair loop.
3) Keep GUI popup-free; routing logs to inline Log tab.
4) Keep files limited to app.py, gui.py, settings_store.py; conf in settings.json; API key in .env.
