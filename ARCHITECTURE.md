# Prompt Stories: Architecture and Improvement Plan

This document explains how Prompt Stories is built, why it is built that way, what its current weak spots are, and how to improve it, in priority order.

**Status:** Priorities 1, 2 and 3 of the roadmap are done, except 3.4 (trying a smaller model), which needs a model download. Priorities 4 and 5 are open. See section 11.

---

## 1. What the app does

A visitor types a one-line idea (for example "A whale who sings lullabies to ships"). The idea is sent to a large language model (LLM) running locally on this computer. The page shows a title after about a second, then the story word by word as the LLM writes it, in a calm reading view. The visitor can stop at any time.

**Goals of the current version**

- Simple enough that every line can be read and explained.
- Clear separation between the user interface, the web server, the LLM adapter and the LLM.
- Runs fully on one computer, with no paid API and no account.
- Story quality is not a goal yet. Getting the pieces and the architecture right is.

---

## 2. System overview

```
┌────────────────────┐ GET /health        ┌────────────────────┐ check_ready()      ┌────────────────────┐ GET /api/tags        ┌────────────────────┐
│      Browser       │ ─────────────────► │  app.py            │ ─────────────────► │  llm.py            │ ───────────────────► │  Ollama            │
│                    │ POST /story/stream │  (web layer)       │ generate_title()   │  (LLM adapter)     │ POST /api/generate   │  (local LLM)       │
│ index.html layout  │ ─────────────────► │                    │ stream_story()     │                    │ ───────────────────► │                    │
│ style.css  looks   │  {prompt}          │ - serves the page  │ ─────────────────► │ - prompt templates │ title: format=schema │ Qwen2.5 7B (Q4)    │
│ script.js  logic   │                    │ - validates input  │                    │ - JSON schemas     │ story: stream=true   │ 127.0.0.1:11434    │
│ - reads the stream │ ◄───────────────── │ - streams NDJSON   │ ◄───────────────── │ - reads answers    │ keep_alive=30m       │                    │
│ - Stop (abort)     │  title, text...,   │ - error → status   │  title, pieces     │ - raises LLMError  │ ◄─────────────────── │                    │
│                    │  done / error      │ - JSON for crashes │  or LLMError       │ - logs timing      │  JSON lines          │                    │
└────────────────────┘                    └────────────────────┘                    └────────────────────┘                      └────────────────────┘
     Presentation                             Web layer                               LLM adapter                                  Model runtime
```

Each part has exactly one job and talks only to the part next to it:
- The browser never talks to Ollama.
- `app.py` never sees Ollama's URLs or reply format.
- `llm.py` never sees HTTP requests from the browser.

---

## 3. Folder structure

```
Prompt Stories/
├── app.py                # Web layer: page, /story/stream, /story, /health, error → status code
├── llm.py                # LLM adapter: the only file that knows about Ollama
├── requirements.txt      # Pinned packages the app needs (flask, requests)
├── requirements-dev.txt  # Adds the test runner (pytest)
├── pytest.ini            # Test settings
├── tests/
│   ├── test_app.py       # Tests for the web layer (fake llm)
│   └── test_llm.py       # Tests for the LLM adapter (fake Ollama replies)
├── README.md             # How to run and test, settings, API summary
├── ARCHITECTURE.md       # This document
├── .gitignore
├── .git/                 # Version history (one commit per improvement)
├── .claude/launch.json   # Lets the Claude desktop app start the dev server
├── .venv/                # Local Python packages (not committed)
└── static/               # Everything the browser downloads
    ├── index.html        # Page structure
    ├── style.css         # Visual design (no logic)
    └── script.js         # Page behaviour: health check, read the stream, show the story, stop
```

---

## 4. Components

### 4.1 Frontend (`static/`)

Plain HTML, CSS and JavaScript. No framework and no build step, so the files the browser runs are exactly the files in the folder.

| File | Responsibility |
|---|---|
| `index.html` | The parts of the page: welcome, health notice, prompt card, orb with Stop link, error box, reading view with Stop / Copy / Write another |
| `style.css` | All visuals. Colours are defined once as CSS variables. A `writing` class on the story shows a blinking cursor and swaps which buttons are visible. Respects "reduce motion". |
| `script.js` | All behaviour, split into numbered sections (greeting and health check, submit, read the stream, show the story, stop) |

**Key functions in `script.js`**

| Function / handler | What it does |
|---|---|
| Greeting block | Picks "Good morning / afternoon / evening" from the clock |
| `checkHealth()` / `showNotice()` | On page load, calls `GET /health` and shows a notice if the model isn't ready |
| Chip click handler | Copies the chip's `data-idea` into the input |
| `form` submit handler | Creates an `AbortController`, calls `POST /story/stream`, handles a normal JSON error, then reads the stream and sends each message to the right function |
| `readMessages(response, onMessage)` | Reads the streamed reply piece by piece, splits it into lines, and parses each complete line as JSON. Keeps an unfinished line in a buffer until the rest arrives. |
| `setBusy()` / `showLoader()` / `hideLoader()` | Disables the button; shows the breathing orb with rotating messages until the title arrives |
| `startStory(title, prompt)` | Swaps the orb for the story card, shows the title, adds the `writing` class |
| `showStoryText(text)` | Runs every time new words arrive. Keeps one `<p>` per paragraph and adds new ones as they begin. Uses `textContent`, so LLM text can't run as code. |
| `finishStory(text, prompt, stoppedEarly)` | Removes the cursor; shows reading time, or "Stopped early" |
| `stopStory(text, prompt)` | After Stop: keeps what was written, or quietly returns to the start if nothing was written yet |
| Stop buttons | Both call `controller.abort()` |
| `showError(message)` | Shows a friendly error box |
| Copy / Write another | Copies the story to the clipboard, or returns to the top for a new idea |

**UI states**

```
 page load ──GET /health──► not ready? ──► [Notice shown above the form]

 [Idle] ──submit──► [Waiting: orb] ──title──► [Writing: text grows, cursor] ──done──► [Finished: Copy / Write another]
                        │    │                        │      │
                        │    └──Stop──► [Idle]        │      └──Stop──► [Finished, "Stopped early"]
                        │                             │
                        └──error──► [Error shown] ◄───┘ (error message mid-stream)
```

### 4.2 Web layer (`app.py`)

A small Flask app. It handles everything about HTTP and nothing about the LLM.

**Routes**

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Returns `static/index.html` |
| GET | `/style.css`, `/script.js` | Static files (Flask serves the `static/` folder at the site root) |
| POST | `/story/stream` | Used by the page. Title first, then the story piece by piece, as NDJSON. |
| POST | `/story` | The whole story in one JSON reply. Simpler for curl and scripts. |
| GET | `/health` | Returns `{ok: true, model}` or `{ok: false, error}` |

**Shared helpers**

| Helper | What it does |
|---|---|
| `read_prompt()` | Reads and checks the prompt; returns the prompt or a ready-made `400` reply |
| `llm_error_response(error)` | `LLMUnavailable` → 503, `LLMTimeout` → 504, any other `LLMError` → 502, with the error's user-safe message |
| `to_line(message)` | Turns one streamed message into a line of JSON |

**What `/story/stream` does, in order**

1. Checks the input with `read_prompt()` (400 if empty or too long, without calling the LLM).
2. Calls `llm.generate_title(prompt)` **before** streaming starts. If Ollama is down, the browser gets a normal JSON error with a fitting status code, exactly like `/story`.
3. Returns a streaming `Response` whose generator sends:
   - `{"type": "title", "title": "..."}`
   - one `{"type": "text", "text": "..."}` per piece from `llm.stream_story(prompt, title)`
   - `{"type": "done"}`, or `{"type": "error", "error": "..."}` if something fails mid-stream (the 200 status has already been sent by then, so the problem has to go in a message)
4. In a `finally` block, closes the story generator. If the browser went away, this is what stops the LLM.

**How Stop works across the layers**

```
script.js: controller.abort()  →  the browser closes the HTTP connection
app.py:    the next write fails →  Flask closes the messages() generator  →  finally: story.close()
llm.py:    GeneratorExit at the yield  →  logs "Story stopped early after Xs"  →  finally: response.close()
Ollama:    its client went away  →  stops generating
```

Verified in Ollama's own log: a story stopped after 12 seconds shows a 10-second request instead of the usual 45 or more. A Stop before the title arrived meant the story request was never sent to Ollama at all.

**Safety net:** an `@app.errorhandler(Exception)` turns any unexpected crash into `500 {"error": "..."}` and logs the full traceback. Inside the stream, unexpected crashes become an `error` message without internal details.

**Running it:** `python app.py` turns on INFO logging, starts `llm.warm_up()` in a background thread, and starts the server on `127.0.0.1:5000`. Debug mode is off unless `FLASK_DEBUG=1` is set.

### 4.3 LLM adapter (`llm.py`)

The only file that knows Ollama exists. To use a different LLM, rewrite this file and keep its functions and its error classes.

**Public interface**

| Name | What it does |
|---|---|
| `generate_story(prompt)` | Returns `{"title": ..., "story": ...}` in one go (structured JSON) |
| `generate_title(prompt)` | Returns a short title (structured JSON, a few tokens, about 1 second). Falls back to "Untitled" if the answer has the wrong shape. |
| `stream_story(prompt, title)` | A generator that yields the story piece by piece as Ollama writes it (plain text) |
| `warm_up()` | Loads the model into memory. Never raises. |
| `check_ready()` | Returns nothing if the model is ready, raises an `LLMError` if not |
| `LLMError` | Base class. Every message is safe to show to the user. |
| `LLMUnavailable`, `LLMTimeout`, `LLMBadAnswer`, `ModelNotInstalled` | The specific kinds of failure |
| `MODEL_NAME` | Which model is used (`/health` reports it) |

Internally, `_send_to_ollama(payload, stream)` makes every generate request and turns connection errors, timeouts and Ollama error replies into `LLMError`s, so that logic lives in one place.

**Configuration**

| Setting | Default | Why it exists |
|---|---|---|
| `OLLAMA_BASE_URL` (env) | `http://127.0.0.1:11434` | Where Ollama runs. `127.0.0.1` rather than `localhost`, because `localhost` cost about 2 seconds per request on Windows (see 9). |
| `MODEL_NAME` (env) | Qwen2.5 7B Instruct (Q4_K_M) | Which model writes the story |
| `TIMEOUT_SECONDS` | 180 | Maximum wait for a reply, or between two streamed pieces |
| `KEEP_ALIVE` | `"30m"` | How long Ollama keeps the model in memory after the last request (Ollama's default is 5 minutes) |
| `STORY_TEMPLATE` + `STORY_SCHEMA` | | Instructions and JSON shape for the all-at-once story |
| `TITLE_TEMPLATE` + `TITLE_SCHEMA` | | Instructions and JSON shape for the quick title |
| `STREAM_STORY_TEMPLATE` | | Instructions for the streamed story: plain text, written to match the given title, no title or headings |

**What `stream_story` does**

1. Sends the prompt with `"stream": true` and `stream=True`, so both Ollama and `requests` handle the answer bit by bit.
2. Reads one JSON line at a time: `{"response": "Once", "done": false}` … `{"done": true, "eval_count": 434}`.
3. Yields each non-empty `response` piece.
4. Raises `LLMBadAnswer` on an `{"error": ...}` line or a line that isn't JSON. It raises `LLMUnavailable` if the connection drops midway.
5. On `done`, logs total time, time to the first words, and token count.
6. If stopped early (`GeneratorExit`), logs "Story stopped early". It always closes the connection to Ollama in `finally`.

### 4.4 Ollama

Ollama is a separate program that downloads and runs open models and exposes them over a local HTTP API.

| Item | Value |
|---|---|
| Endpoints used | `POST /api/generate` (title, story, warm-up), `GET /api/tags` (list installed models) |
| Fields sent | `model`, `prompt`, `format` (JSON schema, for title and whole story), `stream`, `keep_alive` |
| Fields read back | `response` (text or a JSON string), `done`, `eval_count` (tokens written, for the log), `error` |
| Ollama version on this machine | 0.5.7 (structured output needs 0.5 or newer) |
| Model | `hf.co/MaksimPro/Qwen2.5-7B-Instruct-merged1-Q4_K_M-GGUF` (4.7 GB on disk, about 6 GB in memory, split between CPU and GPU) |

### 4.5 Tests (`tests/`)

47 automated tests that run in under a second and never need Ollama. Each layer is tested on its own, with the layer below replaced by a fake:

| File | Fakes | Checks |
|---|---|---|
| `test_llm.py` | `requests.post` / `requests.get` (fake Ollama replies, including fake streams) | `generate_story`: result, request sent (model, schema, keep_alive), timing log, "Untitled" fallback, network errors, Ollama errors without raw details, three wrong-shape answers, empty story. `generate_title`: result and schema, wrong shape → "Untitled", Ollama off. `stream_story`: pieces in order, asks Ollama to stream with the title, error line, Ollama off, connection lost midway, **stopping closes the connection to Ollama and logs it**. `warm_up`: sends model and keep_alive, never raises. `check_ready`: model present, `:latest` matching, model missing, Ollama down. |
| `test_app.py` | `llm.generate_story`, `generate_title`, `stream_story`, `check_ready` | Page served; 404 stays 404; empty and too-long input → 400; LLM not called for bad input; story returned and prompt trimmed; each `LLMError` → its status; crash → JSON 500 without details. `/story/stream`: messages in order (title, text, text, done) as `application/x-ndjson`; empty prompt → 400; LLM down before starting → 503 JSON; LLM failure midway → final `error` message and no `done`; crash midway → `error` without details. `/health` ready and not ready. |

Run them with `python -m pytest` (after `pip install -r requirements-dev.txt`).

To confirm the tests really catch bugs, the 504 timeout status was temporarily changed to 502 in `app.py`: the matching test failed, and passed again once the file was restored.

The frontend has no automated tests. It was checked by hand in the browser (see section 10).

---

## 5. Life of one request

```mermaid
sequenceDiagram
    actor U as User
    participant B as Browser (script.js)
    participant A as app.py
    participant L as llm.py
    participant O as Ollama

    Note over A,O: On server start: llm.warm_up() loads the model (keep_alive 30m)
    B->>A: GET /health (on page load)
    A->>L: check_ready()
    L->>O: GET /api/tags
    O-->>L: installed models
    A-->>B: {ok: true}

    U->>B: Types an idea, clicks "Write my story"
    B->>B: setBusy(true): orb + rotating messages
    B->>A: POST /story/stream {"prompt": "..."}
    A->>A: read_prompt(): empty? longer than 500?
    A->>L: generate_title(prompt)
    L->>O: POST /api/generate {format: TITLE_SCHEMA, stream: false}
    O-->>L: {"response": "{\"title\": \"Moon's Whisper\"}"}
    L-->>A: "Moon's Whisper"
    A-->>B: 200, {"type": "title", ...}   (about 1.2 s after the click)
    B->>B: startStory(): title shown, cursor blinking
    A->>L: stream_story(prompt, title)
    L->>O: POST /api/generate {stream: true}
    loop every few words
        O-->>L: {"response": " upon", "done": false}
        L-->>A: yield " upon"
        A-->>B: {"type": "text", "text": " upon"}
        B->>B: showStoryText(): paragraph grows
    end
    O-->>L: {"done": true, "eval_count": 434}
    A-->>B: {"type": "done"}
    B->>B: finishStory(): cursor gone, "2 min read"

    opt User presses Stop
        B->>B: controller.abort()
        Note over B,A: Connection closed
        A->>L: story.close()
        L->>O: response.close(), so Ollama stops writing
    end
```

---

## 6. API contract

### `POST /story/stream` (used by the page)

Request:

```json
{ "prompt": "A whale who sings lullabies to ships" }
```

Before streaming starts, problems come back as a normal JSON error with a status code (see the table below). Otherwise the reply is `200`, `Content-Type: application/x-ndjson`, one JSON message per line:

| Message | When | Example |
|---|---|---|
| `title` | First, about 1 second after the request | `{"type": "title", "title": "Whispers of the Deep"}` |
| `text` | Many times, a few letters each | `{"type": "text", "text": " the old ship"}` |
| `done` | Last, when the story is complete | `{"type": "done"}` |
| `error` | Last, instead of `done`, if something fails mid-stream | `{"type": "error", "error": "Lost the connection to the story model. Please try again."}` |

Paragraphs are separated by a blank line (`\n\n`) inside the text.

### `POST /story`

Same request. Success, `200`:

```json
{ "title": "Whispers of the Deep", "story": "In the vast, mysterious expanse...\n\nNova was gifted..." }
```

### Errors (both story endpoints)

Errors always have the shape `{ "error": "Human-readable message" }`:

| Status | Meaning | Cause |
|---|---|---|
| 400 | Bad request | Prompt empty or longer than 500 characters |
| 500 | Internal error | Something unexpected crashed (full details in the server log) |
| 502 | Bad gateway | Ollama returned an error, an empty story, or an answer that isn't the expected JSON |
| 503 | Service unavailable | Ollama is not running |
| 504 | Gateway timeout | Ollama took longer than 180 seconds |

### `GET /health`

| Status | Body | When |
|---|---|---|
| 200 | `{"ok": true, "model": "..."}` | Ollama is running and the model is installed |
| 503 | `{"ok": false, "error": "...start Ollama..."}` | Ollama doesn't answer |
| 503 | `{"ok": false, "error": "...ollama pull <model>"}` | The model isn't installed |

---

## 7. Design decisions and trade-offs

| Decision | Why | Trade-off |
|---|---|---|
| A backend between browser and LLM | Prompt templates and model live on the server. Errors are cleaned up in one place. | One more process to run |
| Separate web layer (`app.py`) and LLM adapter (`llm.py`) | Swapping the LLM is a one-file change. Each part can be tested on its own. | One more file to read |
| LLM errors as exception classes with user-safe messages | `llm.py` says *what* went wrong; `app.py` decides the status code | Every new kind of failure needs a class and a status code |
| Streaming the story | First words after about 1.5 seconds instead of about 50 seconds of waiting. The total time is the same, but it feels far shorter. | More code in `script.js` (reading a stream) and in `app.py` (a generator) |
| Title first (quick structured call), then the story streamed as plain text | Half a JSON object can't be shown while streaming, so the story streams as text. The title still comes from structured output, so it is always a clean, separate field. Passing the title into the story prompt keeps them matching. | Two calls to the model instead of one (the title costs about 1 second) |
| Title fetched before streaming starts | If Ollama is down, the browser gets a real HTTP status code (503) and a normal JSON error, the same as `/story` | The first byte waits for the title (about 1 second) |
| NDJSON over `fetch` (not Server-Sent Events) | `EventSource` can only make GET requests, and the prompt is sent with POST. One JSON object per line is easy to read and to test. | The browser code reads and splits lines itself (`readMessages`) |
| Errors mid-stream as an `error` message | Once streaming starts, the 200 status is already sent | The page has to handle two kinds of errors (status code and message) |
| Stop via `AbortController`, and closing the generator on the server | One click stops the browser, the server and the model, so no computing time is wasted | Relies on the server noticing the closed connection on its next write (within one token) |
| Keep `/story` (all at once) next to `/story/stream` | Easy to call from curl, and the simplest example of the whole flow | Two endpoints to maintain (they share `read_prompt` and `llm_error_response`) |
| `keep_alive: 30m` and warm-up on start | No reload wait after a short break; the first visitor doesn't wait for loading | The model keeps about 6 GB of memory for 30 minutes after the last story |
| `127.0.0.1` instead of `localhost` for Ollama | Saves about 2 seconds per request on Windows | Must be changed if Ollama runs on another machine (`OLLAMA_BASE_URL`) |
| Flask | Short, readable code, simple routing, serves static files and streams | The built-in server is for development only |
| Ollama with a local model | Free, private, works offline, simple HTTP API | Slow without a strong GPU; quality depends on model size |
| Health check on page load | Problems show up before the user writes anything | One extra small request per page load |
| Friendly errors for users, details in the log | Users see calm messages; developers still get the real cause | You need to look at the server log to debug |
| Tests with fakes instead of a real model | Fast, always give the same result, no Ollama needed | They don't prove the real model behaves; that is checked by hand |
| Debug mode off unless `FLASK_DEBUG=1` | The Flask debugger's error page can run code | No automatic reload while editing unless you turn it on |
| Pinned dependency versions | The app installs the same way on every computer | Versions must be updated on purpose |
| Vanilla HTML/CSS/JS | Anyone can open the files and follow them; no build tools | Harder to manage if the UI grows a lot |
| `textContent` instead of `innerHTML` | LLM output can never run as code in the page (prevents XSS) | No rich formatting such as bold or italics in the story |

---

## 8. Security and privacy

| Topic | Current state |
|---|---|
| Code injection (XSS) | Safe: story text, including every streamed piece, is inserted with `textContent` |
| Input size | Limited to 500 characters, enforced on the server (tested) |
| Network exposure | Flask binds to `127.0.0.1`, so other devices can't reach it |
| Debug mode | Off by default. Only on with `FLASK_DEBUG=1`, and only acceptable because the server is local-only. |
| Error details | Raw Ollama errors and tracebacks go to the server log only, never to the page or into the stream (tested) |
| Prompt injection | A user can ask the model anything. The risk is low because the output is only shown as text and the model can't take actions. |
| Privacy | Prompts and stories never leave the computer. The only outside request is for fonts from Google Fonts, which the footer and an HTML comment describe accurately. Self-hosting the fonts would remove it. |
| Resource use | Stop really stops the model, so abandoned stories don't keep the computer busy |
| Auth and rate limiting | None. Fine for a local app, needed if it is ever hosted. |

---

## 9. Performance (measured on this machine)

Every title and story logs its timing in the server terminal:

```
INFO llm: Title written in 1.2s
INFO llm: Story streamed in 48.3s (first words after 0.3s, 434 tokens, model ...)
INFO llm: Story stopped early after 12.0s
```

**What the visitor waits for**

| Moment | Before Priority 3 | After streaming | After the `127.0.0.1` fix |
|---|---|---|---|
| Title visible | about 48 s (with the whole story) | 3.4 to 4.4 s | **1.2 s** |
| First words visible | about 48 s | 5.8 to 7.1 s | **1.5 s** |
| Whole story finished | 45 to 95 s | about 58 s | about 49 s |

**Underlying numbers**

| Measurement | Value |
|---|---|
| Generation speed | About 13 tokens per second (Qwen2.5 7B Q4, about 43% CPU / 57% GPU on this computer) |
| A 300-word story | About 350 to 430 tokens, so 30 to 45 seconds of generation |
| Title | About 1.2 seconds |
| Connection to `localhost:11434` vs `127.0.0.1:11434` | 2.05 s vs 0.03 s per request (Windows tries IPv6 first; Ollama only listens on IPv4) |
| Model load when unloaded | About 5 seconds. Avoided by warm-up on start and `keep_alive: 30m`. |

The total time is still about 50 seconds because the model writes at about 13 tokens per second. Streaming makes that time feel like reading instead of waiting. A smaller model (3.4) would shorten the total.

---

## 10. Known limitations

### Fixed

| Was | Fix |
|---|---|
| The title depended on the LLM putting it on the first line | Structured JSON output for the title (1.2) |
| A server crash was shown as "Could not reach the server" | The page only parses JSON replies; the server always answers errors with JSON (1.3) |
| Raw Ollama errors reached the user | Logged on the server; the user sees a calm message (1.3) |
| No startup check | `GET /health` on page load with a gentle notice (1.5) |
| The footer's privacy claim wasn't exactly true | Footer reworded (1.4) |
| No version control | Git repository with one commit per improvement (1.1) |
| `app.py` mixed HTTP and Ollama code | Split into `app.py` and `llm.py` (2.2) |
| No automated tests | 47 pytest tests for both layers (2.1) |
| Unpinned dependencies, debug always on, no timing data | Pinned versions, debug opt-in, timing log (2.3) |
| About 50 seconds of staring at a loader | Title after 1.2 s, then the story streams in (3.1) |
| The model unloaded after 5 idle minutes | `keep_alive: 30m` and warm-up on start (3.2) |
| No way to cancel | Stop buttons that also stop the model (3.3) |
| Every Ollama request lost about 2 seconds | `127.0.0.1` instead of `localhost` |

### Still open

1. **An error mid-stream hides the words already written.** The error box replaces the story. Keeping the partial story above the error would be kinder.
2. **The copy button has no fallback.** If the clipboard is blocked, it fails silently.
3. **Screen readers miss the loader and the streaming text.** Neither is announced (see Priority 4, accessibility).
4. **The health notice doesn't recheck by itself.** If Ollama starts later, the notice stays until the page is refreshed or a story succeeds.
5. **The frontend has no automated tests.** It is checked by hand in the browser. A small Playwright test could cover submit, streaming and Stop.
6. **The model holds about 6 GB of memory** for 30 minutes after the last story. Lower `KEEP_ALIVE` if the computer needs that memory back.

---

## 11. Improvement roadmap

Effort: **S** = under an hour, **M** = a few hours, **L** = a day or more.

### Priority 1: Fix what is fragile ✅ Done

| # | Item | What was done | Commit |
|---|---|---|---|
| 1.1 | Git | Repository created; each fix is its own commit | `Initial version of Prompt Stories` |
| 1.2 | Structured JSON output | `STORY_SCHEMA` passed as Ollama's `format`; API returns `{title, story}` | `Return title and story as structured JSON` |
| 1.3 | Honest error handling | JSON-only parsing in `script.js`; errors logged, not shown raw; JSON error handler for crashes | `Make error handling honest` |
| 1.4 | Footer claim | Reworded to "your ideas never leave it"; HTML comment notes the font request | `Make the footer privacy claim accurate` |
| 1.5 | Health check | `GET /health` checks Ollama and the model; the page shows a notice if not ready | `Add a health check for Ollama and the model` |

### Priority 2: Engineering quality ✅ Done

| # | Item | What was done | Commit |
|---|---|---|---|
| 2.2 | Separate the LLM client | `llm.py` owns everything about Ollama and raises `LLMError` subclasses; `app.py` maps them to status codes | `Move all Ollama code into llm.py` |
| 2.1 | Automated tests | pytest tests across `test_llm.py` and `test_app.py`, with fakes, under a second | `Add automated tests for both layers` |
| 2.3 | Config and dependency hygiene | Pinned `flask` and `requests`; `requirements-dev.txt` for pytest; debug only with `FLASK_DEBUG=1`; timing and token log | `Pin dependencies, make debug opt-in, log story timing` |

There is no `.env.example`: the app doesn't read `.env` files (that would need an extra package), so an example file would be misleading. The settings are listed in the README instead.

### Priority 3: Make the wait feel shorter ✅ Done (except 3.4)

| # | Item | What was done | Commit |
|---|---|---|---|
| 3.2 | Keep the model warm | `keep_alive: 30m` on every request; `warm_up()` in a background thread on server start | `Keep the model loaded and warm it up on start` |
| 3.1 | Stream the story | Title first via `generate_title()`, then `stream_story()` → `POST /story/stream` (NDJSON) → `readMessages()` in the page, with a blinking cursor | `Stream the story word by word` |
| 3.3 | Stop button | `AbortController` in the page; closing the generator on the server closes the Ollama connection | `Add a Stop button that also stops the model` |
| extra | Faster connection to Ollama | Found while measuring: `localhost` cost 2 s per request on Windows; default changed to `127.0.0.1` | `Talk to Ollama on 127.0.0.1 to avoid a 2-second delay` |
| 3.4 | Try a smaller model | **Not done yet.** Needs `ollama pull llama3.2:3b` (about 2 GB download). Compare the "Story streamed in" log lines and keep whichever feels better. | |

How it was verified:
- `ollama ps` showed the model kept loaded for 30 minutes after warm-up.
- A real streamed story was timed from a script: title, first words and total.
- In the browser: the title and text appeared while the story was still being written, the cursor showed, and the finished state was correct (9 paragraphs, none empty).
- Stop was pressed in the middle of a story: 75 words kept, "Stopped early" shown, and Ollama's log showed its request ended at the same moment.
- Stop was pressed while waiting for the title: the page returned to the start, and Ollama's log showed the story request was never sent.

### Priority 4: Product features (make people feel the story)

| Idea | Why it helps | How |
|---|---|---|
| Mood and length options ("cozy", "hopeful", "mysterious"; short or medium) | The user shapes the story without writing a long prompt | Pastel pill buttons. `app.py` checks `mood` against an allowed list; `llm.py` inserts it into the templates. |
| Read aloud | Listening is calming, and it's free and local | Browser `speechSynthesis.speak(new SpeechSynthesisUtterance(text))` with a gentle voice and a slower rate, once the story is finished |
| Story shelf | People like going back to stories they loved | Save `{title, story, prompt, date}` in `localStorage` in `finishStory()` and show small cards under the form |
| Keep partial text on errors | Losing words already read is jarring | In `showError()`, leave the story visible and show the error under it when some text has arrived |
| Download or share | Lets people keep the story | Save it as a `.txt` file, or copy it as formatted text |
| "Continue this story" | Encourages people to stay | Send the previous story with a "continue" template to a new streaming call |
| Accessibility pass | Calm for everyone, including screen-reader and keyboard users | `role="status"` on the loader, announce when the story finishes, move focus to the title when it appears, check colour contrast of grey text and white-on-pink button text |

### Priority 5: If it ever leaves your laptop

| Need | How |
|---|---|
| A real web server | `waitress` on Windows or `gunicorn` on Linux instead of `app.run()`. Check that it streams responses without buffering. |
| Many users at once | Ollama handles a few requests at a time, so add a queue and show the user their place in line |
| Abuse protection | Rate limiting per IP (for example `Flask-Limiter`) |
| Easy setup | A `Dockerfile` plus `docker-compose.yml` that runs both Flask and Ollama |
| Hosting without a GPU | Rewrite `llm.py` for a hosted LLM API, keeping its functions and error classes. Nothing else changes, and `test_app.py` still passes. |
| HTTPS | Required for clipboard and microphone features on a real domain |

---

## 12. Where the architecture could go next

The structure from section 2 should hold for Priority 4 without new layers:

- **Mood and length:** a new optional field in the request. `read_prompt()` validates it, and `llm.py`'s templates use it.
- **Story shelf and read aloud:** frontend only (`localStorage`, `speechSynthesis`). The server doesn't change.
- **A different LLM:** only `llm.py` changes. The streaming protocol between browser and server stays the same.

## 13. Suggested order of work

| # | Improvement | Effort | Impact | Status |
|---|---|---|---|---|
| 1 | Git (1.1) | S | Safety for everything after | ✅ Done |
| 2 | Structured JSON output (1.2) | S | Reliable titles | ✅ Done |
| 3 | Honest error handling (1.3) | S | Correct messages when things fail | ✅ Done |
| 4 | Footer (1.4) + health check (1.5) | S | Truthful, fails early | ✅ Done |
| 5 | Split `llm.py` (2.2) + tests (2.1) + config (2.3) | M | Shows clean architecture, proves it works | ✅ Done |
| 6 | Streaming (3.1) + keep warm (3.2) + Stop (3.3) | M | Biggest jump in how the app feels | ✅ Done |
| 7 | Smaller model (3.4) | S | Shorter total time | Needs a 2 GB download |
| 8 | Mood options + read aloud + story shelf (Priority 4) | M | Makes the experience personal and calming | Next |
