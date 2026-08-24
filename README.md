# AI Book Translator

Translate PDF books between **English** and **Chinese** on your own computer. The app keeps the original layout, images, and equations as close as possible.

---

## What you need

- Windows PC
- Python 3.10+ (3.14 works)
- At least one translation provider:
  - **Gemini API key** (recommended), and/or
  - **Ollama** with a local model such as `qwen3:8b`

---

## How to run the server

From the project folder, in PowerShell:

```powershell
cd C:\Users\Brayden\Git_Repos\PDF_Translator
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "."
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

Or use the shortcut script (same thing):

```powershell
cd C:\Users\Brayden\Git_Repos\PDF_Translator
.\.venv\Scripts\Activate.ps1
.\run.ps1
```

When you see `Uvicorn running on http://127.0.0.1:8000`, open that URL in your browser.

- Leave that terminal open while you use the app.
- Stop the server with `Ctrl+C`.
- If you get a port error (`WinError 10013`), something else is already using port 8000 — close the old server window first, or stop the process using that port.

Do **not** run `python main.py` — there is no root `main.py`. The app is started with **uvicorn** as shown above.

---

## First-time setup (do this once)

### Step 1 — Open the project folder

```powershell
cd C:\Users\Brayden\Git_Repos\PDF_Translator
```

### Step 2 — Create a virtual environment and install packages

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Step 3 — Add your Gemini API key (recommended)

```powershell
copy .env.example .env
```

1. Open the new `.env` file in any text editor.
2. Paste your key after the equals sign:

```text
GEMINI_API_KEY=your_key_here
```

3. Save the file.

> If you skip this, the app can still fall back to Ollama (see below).

### Step 4 — Optional: set up local Ollama fallback

1. Install [Ollama](https://ollama.com/) if you do not have it.
2. In a terminal, pull the default model:

```powershell
ollama pull qwen3:8b
```

Leave Ollama running in the background. If Gemini hits a quota or network error, the app switches to Ollama automatically.

---

## Every time you want to translate

### Step 1 — Start the server

Follow **How to run the server** above.

### Step 2 — Open the website

In your browser go to:

**http://127.0.0.1:8000**

### Step 3 — Upload your PDF

- Drag and drop a PDF onto the large drop area, **or**
- Click the drop area and choose a file

You should see the file name and a log like `Found X pages.`

### Step 4 — Choose direction

Use the dropdown:

- **English → Chinese**
- **Chinese → English**

### Step 5 — Click Translate

You can click **Pause** while a job is running. Translation stops at the next chapter/chunk checkpoint. Click **Resume** to continue.

Watch the progress bar and console. Typical stages:

1. Extracting pages
2. Detecting chapters
3. Translating each chapter
4. Rebuilding the PDF
5. Saving / Finished

Large books can take a long time. Leave the window open until it finishes.

### Step 6 — Download the result

When status reaches **Finished**:

- Click **Download PDF** in the page, **or**
- Open the `output` folder inside the project and grab the `*_translated.pdf` file

### Step 7 — Stop the app (when done)

In the terminal where it is running, press `Ctrl+C`.

---

## Optional: custom dictionary (names and terms)

If you want fixed translations for names, brands, or technical terms:

1. Open the `dictionary` folder.
2. Edit `english_chinese.txt` (or add another `.txt` file).
3. Add one term per line, for example:

```text
Harry Potter	哈利·波特
machine learning	机器学习
API=API
```

Supported formats: `source<TAB>target`, `source=target`, or `source => target`.

The app still works if this folder is empty.

---


## Speeding up Ollama

Local models are slower than Gemini. This project is tuned for fewer timeouts:

- Chapters are split into **small chunks** (~2500 characters) for Ollama
- Responses are **streamed** (no single multi-minute wait)
- Qwen3 **thinking is disabled** (`think: false` in `config/settings.yaml`)
- On timeout, a chunk is **halved and retried** automatically

For much faster translation, add a `GEMINI_API_KEY` to `.env`. Gemini is tried first; Ollama is the fallback.

Tune further in `config/settings.yaml` under `translation.ollama_max_chars` and `ollama.*`. Restart uvicorn after changing settings.

---

## Troubleshooting

| Problem | What to try |
|--------|-------------|
| Page will not load | Make sure `run.ps1` / uvicorn is still running, then open http://127.0.0.1:8000 |
| Translate fails immediately | Check `.env` for a valid `GEMINI_API_KEY`, or start Ollama and pull `qwen3:8b` |
| Console says Gemini unavailable | Normal — it should switch to Ollama by itself |
| Ollama keeps timing out | Lower `ollama_max_chars` (e.g. 1500) in config/settings.yaml and restart uvicorn |
| Chinese looks like boxes / missing glyphs | Windows usually has Microsoft YaHei. You can set `cjk_font_path` in `config/settings.yaml` |
| Scanned PDF has no text | Install [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) and keep it on your PATH |

---

## What this version does and does not do

**Does**

- Translate visible text (titles, chapters, paragraphs, captions, references, footnotes)
- Preserve images and try to leave equations alone
- Translate by chapter (not page-by-page) for better context
- Fail over from Gemini to Ollama without restarting

**Does not (V1)**

- Auto-detect language (you pick the direction)
- Translate table cells (tables stay as-is)
- Guarantee a perfect visual match on every book

---

## For developers

```powershell
$env:PYTHONPATH = "."
pytest -q
```

Non-secret settings live in `config/settings.yaml` (models, folders, OCR, layout). Secrets stay in `.env` only.
