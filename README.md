# Prompt Stories

A small web app. You type a one-line idea, a local LLM writes a short story from it, and the page shows the story.

For the full architecture, design decisions, known limitations and the improvement roadmap, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Architecture

```
┌──────────────┐  POST /story   ┌──────────────┐  generate_story()  ┌──────────────┐  POST /api/generate  ┌──────────────┐
│   Browser    │ ─────────────► │    app.py    │ ─────────────────► │    llm.py    │ ───────────────────► │    Ollama    │
│ index.html   │   {prompt}     │  web layer   │     (prompt)       │ LLM adapter  │  {model, prompt,     │  local LLM   │
│ script.js    │                │              │                    │              │   format: schema}    │              │
│              │ ◄───────────── │              │ ◄───────────────── │              │ ◄─────────────────── │              │
└──────────────┘ {title, story} └──────────────┘  {title, story}    └──────────────┘  {response: JSON}    └──────────────┘
```

Each part has one job:

| Part | File(s) | Job |
|---|---|---|
| Frontend | `static/index.html`, `static/script.js`, `static/style.css` | Shows the form, sends the prompt, displays the story or an error |
| Web layer | `app.py` | Serves the page, checks the input, turns results and errors into HTTP responses |
| LLM adapter | `llm.py` | The only code that knows about Ollama: builds the prompt, calls the model, reads its answer |
| LLM | Ollama (runs separately) | Generates the text |

**Why have a backend instead of calling Ollama from the browser?**
- The prompt template and model choice live in one place on the server, so the browser can't change them.
- You can swap the LLM (another Ollama model, or a cloud API) by rewriting `llm.py` only. Nothing else changes.
- Errors (Ollama not running, timeouts) are turned into clear messages in one place.

## What happens when you click "Write my story"

1. When the page opens, `script.js` calls `GET /health`. `app.py` asks `llm.check_ready()`, and if Ollama is off or the model is missing, a gentle notice appears.
2. On submit, `script.js` sends `POST /story` with `{"prompt": "..."}`.
3. `app.py` checks the prompt isn't empty or too long, then calls `llm.generate_story(prompt)`.
4. `llm.py` puts the prompt into `STORY_TEMPLATE` and sends it to Ollama with a JSON schema (`STORY_SCHEMA`), so the model must answer with a `title` and a `story`.
5. `llm.py` parses the answer and returns `{"title": ..., "story": ...}`, or raises an error such as `LLMUnavailable`.
6. `app.py` returns the story as JSON, or turns the error into a status code (503, 504, 502).
7. `script.js` shows the title as a heading and the story paragraph by paragraph.

## How to run

You need **Python 3.10+** and **[Ollama](https://ollama.com)** (version 0.5 or newer, for structured output).

1. Make sure Ollama has a model. Check with:
   ```
   ollama list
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
   Each story logs a line like `Story written in 49.6s (368 tokens, ...)` in this terminal.

4. Open http://localhost:5000 in your browser.

### Settings

Set these in PowerShell before `python app.py`, for example `$env:MODEL_NAME = "llama3.2:3b"`.

| Variable | Default | What it does |
|---|---|---|
| `MODEL_NAME` | `hf.co/MaksimPro/Qwen2.5-7B-Instruct-merged1-Q4_K_M-GGUF:latest` | Which Ollama model writes the stories |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Where Ollama is running |
| `FLASK_DEBUG` | off | Set to `1` to reload on code changes. Never use it on a server other people can reach. |

## Tests

The tests use fake LLM replies, so they don't need Ollama and finish in under a second.

```
pip install -r requirements-dev.txt
python -m pytest
```

- `tests/test_llm.py` checks the LLM adapter: what it sends to Ollama, how it reads answers, and every kind of failure.
- `tests/test_app.py` checks the web layer: input validation, status codes for each error, and the health check.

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
