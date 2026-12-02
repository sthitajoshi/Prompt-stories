# Prompt Stories

A small web app. You type a one-line idea, a local LLM writes a short story from it, and the page shows the story.

For the full architecture, design decisions, known limitations and the improvement roadmap, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Architecture

```
┌──────────────┐   POST /story    ┌──────────────┐   POST /api/generate   ┌──────────────┐
│   Browser    │ ───────────────► │   Backend    │ ─────────────────────► │    Ollama    │
│ index.html   │   {prompt}       │  Flask       │   {model, prompt}      │  local LLM   │
│ script.js    │ ◄─────────────── │  app.py      │ ◄───────────────────── │              │
└──────────────┘   {story}        └──────────────┘   {response}           └──────────────┘
   Frontend                          Backend                                Model runtime
```

Each layer has one job:

| Layer | File(s) | Job |
|---|---|---|
| Frontend | `static/index.html`, `static/script.js`, `static/style.css` | Shows the form, sends the prompt, displays the story or an error |
| Backend | `app.py` | Checks the input, adds the story instructions (prompt template), calls the LLM, handles errors |
| LLM | Ollama (runs separately) | Generates the text |

**Why have a backend instead of calling Ollama from the browser?**
- The prompt template and model choice live in one place on the server, so the browser can't change them.
- You can swap the LLM (another Ollama model, or a cloud API) by editing `app.py` only. The frontend doesn't change.
- Errors (Ollama not running, timeouts) are turned into clear messages in one place.

## What happens when you click "Generate story"

1. `script.js` reads the text box and sends `POST /story` with `{"prompt": "..."}`.
2. `app.py` checks the prompt isn't empty or too long.
3. `app.py` puts the prompt into `STORY_TEMPLATE` and sends it to Ollama at `http://localhost:11434/api/generate`.
4. Ollama runs the model and returns `{"response": "<story>"}`.
5. `app.py` returns `{"story": "<story>"}` (or `{"error": "..."}` with an error status code).
6. `script.js` puts the story on the page.

## How to run

You need **Python 3.10+** and **[Ollama](https://ollama.com)**.

1. Make sure Ollama has a model. Check with:
   ```
   ollama list
   ```
   To use a different model, either edit `MODEL_NAME` in `app.py` or set it when starting:
   ```
   $env:MODEL_NAME = "llama3.2:1b"
   ```

2. Install the Python packages (a virtual environment keeps them separate from other projects):
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. Start the server:
   ```
   python app.py
   ```

4. Open http://localhost:5000 in your browser.

## API

`POST /story`

Request:
```json
{ "prompt": "A robot who is afraid of the dark" }
```

Success (200):
```json
{ "story": "The Night Light\n\nUnit 7 had never liked..." }
```

Errors:

| Status | When |
|---|---|
| 400 | Prompt is empty or longer than 500 characters |
| 502 | Ollama returned an error or an empty story |
| 503 | Ollama is not running |
| 504 | Ollama took longer than 180 seconds |

## Next steps

See the prioritised roadmap in [ARCHITECTURE.md](ARCHITECTURE.md#11-improvement-roadmap).
