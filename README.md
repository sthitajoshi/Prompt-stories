# Prompt Stories

A small web app. You type a one-line idea, a local LLM writes a short story from it, and the page shows the title and then the story word by word as it is written.

For the full architecture, design decisions, known limitations and the improvement roadmap, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Architecture

```
┌──────────────┐ POST /story/stream ┌──────────────┐  generate_title()  ┌──────────────┐  POST /api/generate  ┌──────────────┐
│   Browser    │ ─────────────────► │    app.py    │  stream_story()    │    llm.py    │ ───────────────────► │    Ollama    │
│ index.html   │   {prompt}         │  web layer   │ ─────────────────► │ LLM adapter  │  title: JSON schema  │  local LLM   │
│ script.js    │                    │              │                    │              │  story: stream=true  │              │
│              │ ◄───────────────── │              │ ◄───────────────── │              │ ◄─────────────────── │              │
└──────────────┘  title, then text  └──────────────┘   title, pieces    └──────────────┘   JSON lines         └──────────────┘
                  pieces, then done
```

Each part has one job:

| Part | File(s) | Job |
|---|---|---|
| Frontend | `static/index.html`, `static/script.js`, `static/style.css` | Shows the form, reads the streamed story, shows it as it arrives, lets the user stop |
| Web layer | `app.py` | Serves the page, checks the input, streams messages to the browser, turns errors into HTTP responses |
| LLM adapter | `llm.py` | The only code that knows about Ollama: prompt templates, calls the model, reads its answers, keeps it warm |
| LLM | Ollama (runs separately) | Generates the text |

**Why have a backend instead of calling Ollama from the browser?**
- The prompt templates and model choice live in one place on the server, so the browser can't change them.
- You can swap the LLM (another Ollama model, or a cloud API) by rewriting `llm.py` only. Nothing else changes.
- Errors (Ollama not running, timeouts) are turned into clear messages in one place.

## What happens when you click "Write my story"

1. When the server starts, it loads the model in the background (`llm.warm_up()`), so the first story doesn't wait for it.
2. When the page opens, `script.js` calls `GET /health`. If Ollama is off or the model is missing, a gentle notice appears.
3. On submit, `script.js` sends `POST /story/stream` with `{"prompt": "..."}`.
4. `app.py` checks the prompt, then asks `llm.generate_title()` for a short title (about 1 second). If Ollama is down, this fails here and the page gets a normal error.
5. `app.py` starts streaming. It sends the title, then one message for every few words `llm.stream_story()` gets from Ollama, then `done`.
6. `script.js` reads the messages as they arrive. The title appears first, then the story grows paragraph by paragraph with a blinking cursor.
7. If the user presses **Stop**, the browser closes the request. The server notices and closes its connection to Ollama, which stops the model writing.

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
   The terminal shows what the model is doing, for example:
   ```
   INFO llm: Model ... is loaded and ready
   INFO llm: Title written in 1.2s
   INFO llm: Story streamed in 48.3s (first words after 0.3s, 434 tokens, model ...)
   ```

4. Open http://localhost:5000 in your browser.

### Settings

Set these in PowerShell before `python app.py`, for example `$env:MODEL_NAME = "llama3.2:3b"`.

| Variable | Default | What it does |
|---|---|---|
| `MODEL_NAME` | `hf.co/MaksimPro/Qwen2.5-7B-Instruct-merged1-Q4_K_M-GGUF:latest` | Which Ollama model writes the stories |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Where Ollama is running. Use `127.0.0.1`, not `localhost`: on Windows `localhost` adds about 2 seconds to every request. |
| `FLASK_DEBUG` | off | Set to `1` to reload on code changes. Never use it on a server other people can reach. |

## Tests

The tests use fake LLM replies, so they don't need Ollama and finish in under a second.

```
pip install -r requirements-dev.txt
python -m pytest
```

- `tests/test_llm.py` checks the LLM adapter: what it sends to Ollama, how it reads whole and streamed answers, stopping a stream, warming up, and every kind of failure.
- `tests/test_app.py` checks the web layer: input validation, status codes for each error, the order of streamed messages, errors in the middle of a stream, and the health check.

## API

### `POST /story/stream` (used by the page)

Request:
```json
{ "prompt": "A robot who is afraid of the dark" }
```

If the input is bad or the model can't be reached, you get a normal JSON error (see the table below). Otherwise the reply is `200` with type `application/x-ndjson`: one JSON message per line, sent as the story is written.

```
{"type": "title", "title": "The Night Light"}
{"type": "text", "text": "Unit"}
{"type": "text", "text": " 7 had never"}
...
{"type": "done"}
```

If something goes wrong after streaming has started, the last line is `{"type": "error", "error": "message"}` instead of `done`.

### `POST /story`

The same story, all at once in one reply. It's simpler to call from tools like curl.

Success (200):
```json
{ "title": "The Night Light", "story": "Unit 7 had never liked...\n\nOne evening..." }
```

### Errors (both story endpoints)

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
