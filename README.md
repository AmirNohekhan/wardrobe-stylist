# Wardrobe Stylist

A local Windows app that keeps an inventory of your clothes and uses a free, open-source
model running on your own laptop (through Ollama) to:

- tag each item from a photo (category, color, pattern, material, formality, seasons)
- put together head-to-toe outfits for an occasion, with styling tips and swaps
- list what you are missing, for one occasion or for the whole wardrobe

Nothing leaves your computer. No API keys, no payment.

## Install

1. Get the code. Either download the ZIP (GitHub: green **Code** button → Download ZIP, then
   right-click → Extract All in File Explorer), or in PowerShell:
   ```powershell
   git clone https://github.com/AmirNohekhan/wardrobe-stylist $HOME\Apps\wardrobe-app
   ```
2. In File Explorer, open the folder and double-click **`setup.bat`**.

`setup.bat` checks for each requirement and installs only what is missing:

| Step | What it does |
|---|---|
| Python | Uses Python 3.10+ if you have it; otherwise installs Python 3.12 with `winget` |
| Ollama | Installs it with `winget` (or the ollama.com installer) and starts it |
| Models | 16 GB RAM or more: `qwen2.5vl:7b` + `qwen3:8b` (about 11 GB). Less: `gemma3:4b` (about 3 GB) |
| Packages | Creates a private Python environment in `.venv` and installs `requirements.txt` |
| Shortcut | Puts a **Wardrobe Stylist** shortcut on your desktop |

The first run takes 10–30 minutes, mostly model downloads. When it finishes, the app opens in
your browser at http://localhost:8501. It is safe to run `setup.bat` again at any time.

If Windows SmartScreen warns about the file, click **More info → Run anyway**.

Options (PowerShell, in the app folder):
```powershell
.\setup.bat -Models small     # force the small model even with plenty of RAM
.\setup.bat -Models large     # force the larger, better models
.\setup.bat -SkipModels       # install everything except the models
```

## Start the app

Double-click **Wardrobe Stylist** on your desktop (or `run.bat` in the folder). Keep the black
window open while you use the app; close it to stop.

## Use it

1. **Settings** (sidebar): click *Test connection to Ollama*, then edit your style profile. The
   stylist reads it on every request.
2. **Add items**: photograph one item per photo against a plain background, upload a batch, and
   click *Add photos to queue*. Each photo is tagged automatically. Correct the fields, add brand
   and size, put fit problems in *Fit / care notes*, and save.
3. **What should I wear?**: describe the occasion and weather, then *Style me*. *Try another* gives
   a different combination; *I'll wear this* logs it so it is not repeated too soon.
4. **What am I missing?**: reviews the wardrobe, optionally with a focus such as "interviews".
5. **Wardrobe**: search, edit, delete, export to CSV.

## Speed

On a laptop without a strong GPU, tagging a photo takes roughly 20–90 seconds and an outfit
30–60 seconds. If it crawls, run `.\setup.bat -Models small`.

## Your data

Everything you add lives in `data/` (database, photos, settings). It is excluded from git, so
pushing the code never uploads your wardrobe. Back the folder up to OneDrive or a USB drive.

## Project layout

| File | Purpose |
|---|---|
| `setup.bat`, `install.ps1` | One-click installer |
| `run.bat` | Starts the app (runs setup first if needed) |
| `app.py` | Streamlit interface |
| `llm.py` | Prompts, JSON schemas and Ollama calls; drops any item the model invents |
| `db.py` | SQLite tables for items and outfit history |
| `settings.py` | Model names and style profile, saved to `data/settings.json` |

## Troubleshooting

- *Cannot reach Ollama*: open Ollama from the Start menu (llama icon appears in the system tray).
- *Model not downloaded*: in PowerShell, `ollama list` shows what you have; `ollama pull <name>` gets one.
- *Package install failed*: delete the `.venv` folder and run `setup.bat` again.
