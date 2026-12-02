# Prompt Stories

A small web app. You type a one-line idea, a local LLM writes a short story from it, and the page shows the story.

For the full architecture, design decisions, known limitations and the improvement roadmap, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Architecture

```
┌──────────────┐   POST /story    ┌──────────────┐   POST /api/generate   ┌──────────────┐
│   Browser    │ ───────────────► │   Backend    │ ─────────────────────► │    Ollama    │
│ index.html   │   {prompt}       │  Flask       │   {model, prompt,      │  local LLM   │
│ script.js    │                  │  app.py      │    format: schema}     │              │
│              │ ◄─────────────── │              │ ◄───────────────────── │              │
└──────────────┘  {title, story}  └──────────────┘   {response: JSON}     └──────────────┘
   Frontend                          Backend                                Model runtime
```

Each layer has one job:

| Layer | File(s) | Job |
|---|---|---|
| Frontend | `static/index.html`, `static/script.js`, `static/style.css` | Shows the form, sends the prompt, displays the story or an error |
| Backend | `app.py` | Checks the input, adds the story instructions (prompt template), calls the LLM, handles errors, reports health |
| LLM | Ollama (runs separately) | Generates the text |

**Why have a backend instead of calling Ollama from the browser?**
- The prompt template and model choice live in one place on the server, so the browser can't change them.
- You can swap the LLM (another Ollama model, or a cloud API) by editing `app.py` only. The frontend doesn't change.
- Errors (Ollama not running, timeouts) are turned into clear messages in one place.

## What happens when you click "Write my story"

1. When the page opens, `script.js` calls `GET /health`. If Ollama is off or the model is missing, a gentle notice appears.
2. On submit, `script.js` sends `POST /story` with `{"prompt": "..."}`.
3. `app.py` checks the prompt isn't empty or too long.
4. `app.py` puts the prompt into `STORY_TEMPLATE` and sends it to Ollama with a JSON schema (`STORY_SCHEMA`), so the model must answer with a `title` and a `story`.
5. Ollama runs the model and returns `{"response": "{\"title\": ..., \"story\": ...}"}`.
6. `app.py` parses that and returns `{"title": "...", "story": "..."}`, or `{"error": "..."}` with an error status code.
7. `script.js` shows the title as a heading and the story paragraph by paragraph.

## How to run

You need **Python 3.10+** and **[Ollama](https://ollama.com)** (version 0.5 or newer, for structured output).

1. Make sure Ollama has a model. Check with:
   ```
   ollama list
   ```
   To use a different model, either edit `MODEL_NAME` in `app.py` or set it when starting:
   ```
   $env:MODEL_NAME = "llama3.2:3b"
   ```
   If Ollama runs somewhere other than `http://localhost:11434`, set `OLLAMA_BASE_URL` the same way.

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

### `POST /story`

Request:
```json
{ "prompt": "A robot who is afraid of the dark" }
```

Success (200):
```json
{ "title": "The Night Light", "story": "Unit 7 had never liked...\n\nOne evening..." }
```

Errors always look like `{ "error": "message" }`:

| Status | When |
|---|---|
| 400 | Prompt is empty or longer than 500 characters |
| 500 | Something unexpected crashed on the server (details go to the server log) |
| 502 | Ollama returned an error, an empty story, or an answer in the wrong shape |
| 503 | Ollama is not running |
| 504 | Ollama took longer than 180 seconds |

### `GET /health`

Ready (200):
```json
{ "ok": true, "model": "llama3.2:3b" }
```

Not ready (503):
```json
{ "ok": false, "error": "The story model isn't running. Start Ollama, then refresh this page." }
```

## Next steps

See the prioritised roadmap in [ARCHITECTURE.md](ARCHITECTURE.md#11-improvement-roadmap).
