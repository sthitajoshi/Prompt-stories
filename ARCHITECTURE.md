# Prompt Stories: Architecture and Improvement Plan

This document explains how Prompt Stories is built, why it is built that way, what its current weak spots are, and how to improve it, in priority order.

**Status:** Priorities 1 and 2 of the roadmap are done (see section 11). Priorities 3 to 5 are open.

---

## 1. What the app does

A visitor types a one-line idea (for example "A whale who sings lullabies to ships"). The idea is sent to a large language model (LLM) running locally on this computer. The LLM writes a short story with a title, and the page shows it in a calm reading view.

**Goals of the current version**

- Simple enough that every line can be read and explained.
- Clear separation between the user interface, the web server, the LLM adapter and the LLM.
- Runs fully on one computer, with no paid API and no account.
- Story quality is not a goal yet. Getting the pieces and the architecture right is.

---

## 2. System overview

```
┌────────────────────┐  GET /health    ┌────────────────────┐  check_ready()     ┌────────────────────┐  GET /api/tags       ┌────────────────────┐
│      Browser       │ ──────────────► │  app.py            │ ─────────────────► │  llm.py            │ ───────────────────► │  Ollama            │
│                    │  POST /story    │  (web layer)       │  generate_story()  │  (LLM adapter)     │  POST /api/generate  │  (local LLM)       │
│ index.html layout  │ ──────────────► │                    │ ─────────────────► │                    │ ───────────────────► │                    │
│ style.css  looks   │  {prompt}       │ - serves the page  │                    │ - prompt template  │  {model, prompt,     │ Qwen2.5 7B (Q4)    │
│ script.js  logic   │                 │ - validates input  │                    │ - JSON schema      │   format: schema,    │ localhost:11434    │
│                    │ ◄────────────── │ - error → status   │ ◄───────────────── │ - parses answer    │   stream: false}     │                    │
│                    │ {title, story}  │ - JSON for crashes │  {title, story}    │ - raises LLMError  │ ◄─────────────────── │                    │
│                    │ or {error}      │                    │  or LLMError       │ - logs timing      │ {response: "{...}"}  │                    │
└────────────────────┘                 └────────────────────┘                    └────────────────────┘                      └────────────────────┘
     Presentation                          Web layer                               LLM adapter                                  Model runtime
```

Each part has exactly one job and talks only to the part next to it:
- The browser never talks to Ollama.
- `app.py` never sees Ollama's URLs or reply format.
- `llm.py` never sees HTTP requests from the browser.

---

## 3. Folder structure

```
Prompt Stories/
├── app.py                # Web layer: page, /story, /health, error → status code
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
    └── script.js         # Page behaviour: health check, send prompt, show story
```

---

## 4. Components

### 4.1 Frontend (`static/`)

Plain HTML, CSS and JavaScript. No framework and no build step, so the files the browser runs are exactly the files in the folder.

| File | Responsibility |
|---|---|
| `index.html` | The parts of the page: welcome, health notice, prompt card, waiting/error area, reading view |
| `style.css` | All visuals. Colours are defined once as CSS variables at the top. Respects "reduce motion". |
| `script.js` | All behaviour, split into numbered sections (greeting and health check, submit, loading, show story) |

**Key functions in `script.js`**

| Function / handler | What it does |
|---|---|
| Greeting block | Picks "Good morning / afternoon / evening" from the clock |
| `checkHealth()` | Runs on page load. Calls `GET /health` and shows a notice if the model isn't ready. |
| `showNotice(message)` | Shows the gentle notice above the form |
| Chip click handler | Copies the chip's `data-idea` into the input |
| `form` submit handler | Validates, calls `POST /story`, parses JSON only if the reply is JSON, routes to `showStory` or `showError` |
| `setLoading(isLoading)` | Disables the button, shows the breathing orb, rotates the waiting messages |
| `showStory(title, story, prompt)` | Shows the title, builds one `<p>` per paragraph, adds reading time, hides the notice |
| `showError(message)` | Shows a friendly error box |
| Copy / Write another | Copies the story to the clipboard, or returns to the top for a new idea |

**UI states**

```
 page load ──GET /health──► not ready? ──► [Notice shown above the form]

 [Welcome / idle] ──submit──► [Loading] ──200 OK──► [Story shown] ──"Write another"──► [Welcome / idle]
                                  │
                                  └──4xx / 5xx / network error──► [Error shown] ──submit──► [Loading]
```

### 4.2 Web layer (`app.py`)

A small Flask app. It handles everything about HTTP and nothing about the LLM.

**Routes**

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Returns `static/index.html` |
| GET | `/style.css`, `/script.js` | Static files (Flask serves the `static/` folder at the site root) |
| POST | `/story` | Takes `{prompt}`, returns `{title, story}` or `{error}` |
| GET | `/health` | Returns `{ok: true, model}` or `{ok: false, error}` |

**What `/story` does, in order**

1. Reads JSON from the request and trims the prompt.
2. Rejects empty or longer-than-500-character prompts with `400`, without calling the LLM.
3. Calls `llm.generate_story(prompt)`.
4. Turns each kind of LLM error into a status code:

| Error from `llm.py` | HTTP status | Meaning |
|---|---|---|
| `LLMUnavailable` | 503 Service Unavailable | Ollama isn't running |
| `LLMTimeout` | 504 Gateway Timeout | Ollama took longer than 180 seconds |
| `LLMBadAnswer` (or any other `LLMError`) | 502 Bad Gateway | Ollama answered with an error, the wrong shape or nothing |

5. Returns `{"title": "...", "story": "..."}`.

**`/health`** calls `llm.check_ready()` and returns `200 {ok: true, model}`, or `503 {ok: false, error}` with the error's message.

**Safety net:** an `@app.errorhandler(Exception)` turns any unexpected crash into `500 {"error": "..."}` and logs the full traceback. Normal HTTP errors such as 404 keep their usual response.

**Running it:** `python app.py` turns on INFO logging and starts the server on `127.0.0.1:5000`. Debug mode is off unless `FLASK_DEBUG=1` is set.

### 4.3 LLM adapter (`llm.py`)

The only file that knows Ollama exists. To use a different LLM, rewrite this file and keep its two functions and its error classes.

**Public interface**

| Name | What it does |
|---|---|
| `generate_story(prompt)` | Returns `{"title": ..., "story": ...}` or raises an `LLMError` |
| `check_ready()` | Returns nothing if the model is ready, raises an `LLMError` if not |
| `LLMError` | Base class. Every message is safe to show to the user. |
| `LLMUnavailable`, `LLMTimeout`, `LLMBadAnswer`, `ModelNotInstalled` | The specific kinds of failure |
| `MODEL_NAME` | Which model is used (`/health` reports it) |

**Configuration** (overridable by environment variables)

| Setting | Default | Why it exists |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Where Ollama runs. The generate and tags URLs are built from it. |
| `MODEL_NAME` | Qwen2.5 7B Instruct (Q4_K_M) | Which model writes the story |
| `TIMEOUT_SECONDS` | 180 | Local models are slow, but a request should not hang forever |
| `STORY_TEMPLATE` | "Write a short story (around 300 words)… Respond in JSON…" | The instructions wrapped around the user's idea |
| `STORY_SCHEMA` | `{title: string, story: string}` | Forces the model to answer with exactly these two fields |

**What `generate_story` does, in order**

1. Sends the template-wrapped prompt to Ollama with `format: STORY_SCHEMA` and `stream: false`.
2. Turns network problems into `LLMUnavailable` or `LLMTimeout`.
3. Turns Ollama error replies into `LLMBadAnswer`, logging Ollama's raw text on the server only.
4. Parses the model's JSON answer into `title` and `story`. Wrong shape or empty story raises `LLMBadAnswer`.
5. Logs `Story written in 49.6s (368 tokens, model …)`.
6. Returns `{"title": title or "Untitled", "story": story}`.

**What `check_ready` does:** calls Ollama's `GET /api/tags` with a 5-second timeout. It raises `LLMUnavailable` if Ollama doesn't answer, and `ModelNotInstalled` if `MODEL_NAME` (with or without `:latest`) isn't in the list.

### 4.4 Ollama

Ollama is a separate program that downloads and runs open models and exposes them over a local HTTP API.

| Item | Value |
|---|---|
| Endpoints used | `POST /api/generate` (write the story), `GET /api/tags` (list installed models) |
| Fields sent to generate | `model`, `prompt`, `format` (JSON schema), `stream: false` |
| Fields read back | `response`: a JSON string such as `{"title": "...", "story": "..."}`; `eval_count`: tokens written (for the log) |
| Ollama version on this machine | 0.5.7 (structured output needs 0.5 or newer) |
| Model | `hf.co/MaksimPro/Qwen2.5-7B-Instruct-merged1-Q4_K_M-GGUF` (4.7 GB) |

### 4.5 Tests (`tests/`)

31 automated tests that run in under a second and never need Ollama. Each layer is tested on its own, with the layer below it replaced by a fake:

| File | Fakes | Checks |
|---|---|---|
| `test_llm.py` | `requests.post` / `requests.get` (fake Ollama replies) | Returns title and story; sends the right model, prompt and schema; logs time and tokens; blank title becomes "Untitled"; connection error → `LLMUnavailable`; timeout → `LLMTimeout`; Ollama error → `LLMBadAnswer` without raw details; three wrong-shape answers; empty story; `check_ready` with model present, `:latest` matching, model missing, Ollama down |
| `test_app.py` | `llm.generate_story` / `llm.check_ready` | Page is served; 404 stays a 404; four kinds of empty input → 400; too-long prompt → 400; LLM not called for bad input; story returned and prompt trimmed; each `LLMError` → its status code; crash → JSON 500 without internal details; `/health` ready and not ready |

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

    B->>A: GET /health (on page load)
    A->>L: check_ready()
    L->>O: GET /api/tags
    O-->>L: installed models
    L-->>A: ok (no error)
    A-->>B: {ok: true}
    U->>B: Types an idea, clicks "Write my story"
    B->>B: setLoading(true): orb + rotating messages
    B->>A: POST /story {"prompt": "..."}
    A->>A: Validate (empty? longer than 500?)
    A->>L: generate_story(prompt)
    L->>O: POST /api/generate {model, prompt, format: STORY_SCHEMA, stream: false}
    Note over O: Loads model if needed,<br/>generates about 400 tokens
    O-->>L: {"response": "{\"title\": ..., \"story\": ...}", "eval_count": 368}
    L->>L: Parse JSON, log timing
    L-->>A: {"title": "...", "story": "..."}
    A-->>B: 200 {"title": "...", "story": "..."}
    B->>B: showStory(): heading + paragraphs
    B-->>U: Story fades in, paragraph by paragraph
```

---

## 6. API contract

### `POST /story`

Request:

```json
{ "prompt": "A whale who sings lullabies to ships" }
```

Success, `200`:

```json
{ "title": "Whispers of the Deep", "story": "In the vast, mysterious expanse...\n\nNova was gifted..." }
```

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
| A backend between browser and LLM | Prompt template and model live on the server. Errors are cleaned up in one place. | One more process to run |
| Separate web layer (`app.py`) and LLM adapter (`llm.py`) | Swapping the LLM is a one-file change. Each part can be tested on its own. | One more file to read |
| LLM errors as exception classes with user-safe messages | `llm.py` says *what* went wrong; `app.py` decides the status code. Neither needs to know the other's details. | Every new kind of failure needs a class and a status code |
| Flask | Short, readable code, simple routing, serves static files too | The built-in server is for development only |
| Ollama with a local model | Free, private, works offline, simple HTTP API | Slow without a strong GPU; quality depends on model size |
| Structured JSON output (`format` schema) | The title and story always arrive as separate fields, so nothing is guessed from the text | Needs Ollama 0.5+; makes word-by-word streaming harder (see 3.1) |
| `stream: false` | One request gives one response, which is the easiest flow to understand | The user waits with nothing to read |
| Health check on page load | Problems show up before the user writes anything | One extra small request per page load |
| Friendly errors for users, details in the log | Users see calm messages; developers still get the real cause | You need to look at the server log to debug |
| Tests with fakes instead of a real model | Fast (under a second), always give the same result, no Ollama needed | They don't prove the real model behaves; that is checked by hand |
| Debug mode off unless `FLASK_DEBUG=1` | The Flask debugger's error page can run code, so it should never be on by accident | No automatic reload while editing unless you turn it on |
| Pinned dependency versions | The app installs the same way on every computer | Versions must be updated on purpose |
| Vanilla HTML/CSS/JS | Anyone can open the files and follow them; no build tools | Harder to manage if the UI grows a lot |
| `textContent` instead of `innerHTML` | LLM output can never run as code in the page (prevents XSS) | No rich formatting such as bold or italics in the story |
| Validation in both browser and server | Fast feedback in the browser; the server is the real gatekeeper | Small duplication |
| Colours as CSS variables | Retheme the whole page from one place | None |

---

## 8. Security and privacy

| Topic | Current state |
|---|---|
| Code injection (XSS) | Safe: story text is always inserted with `textContent` |
| Input size | Limited to 500 characters, enforced on the server (tested) |
| Network exposure | Server binds to `127.0.0.1`, so other devices can't reach it |
| Debug mode | Off by default. Only on with `FLASK_DEBUG=1`, and only acceptable because the server is local-only. |
| Error details | Raw Ollama errors and tracebacks go to the server log only, never to the page (tested) |
| Prompt injection | A user can ask the model anything. The risk is low because the output is only shown as text and the model can't take actions. |
| Privacy | Prompts and stories never leave the computer. The only outside request is for fonts from Google Fonts, which the footer and an HTML comment describe accurately. Self-hosting the fonts would remove it. |
| Auth and rate limiting | None. Fine for a local app, needed if it is ever hosted. |

---

## 9. Performance (measured on this machine)

Every story now logs its time and token count in the server terminal, for example:

```
INFO llm: Story written in 49.6s (368 tokens, model hf.co/MaksimPro/Qwen2.5-7B-Instruct-...)
```

| Measurement | Value |
|---|---|
| Generation speed | About 13 tokens per second (Qwen2.5 7B Q4, on this computer) |
| A 300-word story | About 370 to 400 tokens, so about 30 seconds of pure generation |
| Model load when unloaded | About 5 seconds (much longer on the very first run) |
| End-to-end in testing | About 45 to 95 seconds per story (48 and 50 seconds in the latest runs) |
| Ollama default `keep_alive` | 5 minutes. After 5 idle minutes the model unloads and the next story is slower. |

The wait is the single biggest weakness of the experience. Priority 3 below is about fixing it.

---

## 10. Known limitations

### Fixed

| Was | Fix |
|---|---|
| The title depended on the LLM putting it on the first line | Structured JSON output with separate `title` and `story` fields (1.2) |
| A server crash was shown as "Could not reach the server" | The page only parses JSON replies; the server always answers errors with JSON (1.3) |
| Raw Ollama errors reached the user | Logged on the server; the user sees a calm message (1.3) |
| No startup check | `GET /health` on page load with a gentle notice (1.5) |
| The footer's privacy claim wasn't exactly true | Footer reworded (1.4) |
| No version control | Git repository with one commit per improvement (1.1) |
| `app.py` mixed HTTP and Ollama code | Split into `app.py` and `llm.py` (2.2) |
| No automated tests | 31 pytest tests for both layers (2.1) |
| Unpinned dependencies, debug always on, no timing data | Pinned versions, debug opt-in, timing log (2.3) |

### Still open

1. **No way to cancel.** After clicking, the user waits up to 180 seconds (see 3.3).
2. **The copy button has no fallback.** If the clipboard is blocked, it fails silently.
3. **Screen readers miss the loader.** The rotating waiting messages are not announced (see Priority 4, accessibility).
4. **The health notice doesn't recheck by itself.** If Ollama starts later, the notice stays until the page is refreshed or a story succeeds.
5. **The frontend has no automated tests.** It is checked by hand in the browser. A small Playwright test could cover the main flow.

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
| 2.1 | Automated tests | 31 pytest tests across `test_llm.py` and `test_app.py`, with fakes, under a second | `Add automated tests for both layers` |
| 2.3 | Config and dependency hygiene | Pinned `flask` and `requests`; `requirements-dev.txt` for pytest; debug only with `FLASK_DEBUG=1`; timing and token log per story | `Pin dependencies, make debug opt-in, log story timing` |

How it was verified:
- The split (2.2) was checked against every error path before committing, and behaviour was identical.
- The tests were checked by breaking one status code on purpose and confirming a test failed.
- After 2.3, the restarted server showed "Debug mode: off" and logged a real story in the browser (49.6 seconds, 368 tokens).

**Changed from the original plan:** there is no `.env.example`. The app doesn't read `.env` files (that would need an extra package), so an example file would be misleading. The settings are listed in the README instead, with PowerShell examples.

### Priority 3: Make the wait feel shorter (biggest experience win)

#### 3.1 Stream the story word by word (M)
**Why:** the user starts reading after about 2 seconds instead of staring at a loader for a minute. The total time is the same, but it feels much faster.
**How:**
- `llm.py`: add `stream_story(prompt)`, a generator that sends `"stream": true` to Ollama and yields text as it arrives. Ollama returns one small JSON object per line.
- `app.py`: add `POST /story/stream`, which returns that generator as a streaming `Response`.
- Browser: read the response body piece by piece.

```python
# llm.py
def stream_story(prompt):
    with requests.post(OLLAMA_GENERATE_URL, json={**payload, "stream": True},
                       stream=True, timeout=TIMEOUT_SECONDS) as r:
        for line in r.iter_lines():
            if line:
                yield json.loads(line).get("response", "")

# app.py
from flask import Response, stream_with_context
return Response(stream_with_context(llm.stream_story(prompt)), mimetype="text/plain")
```

```js
const reader = response.body.getReader();
const decoder = new TextDecoder();
let text = "";
while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  text += decoder.decode(value, { stream: true });
  storyBody.textContent = text;
}
```

**Trade-off with 1.2:** half a JSON object can't be shown nicely, so structured output and streaming don't mix well. Options: stream plain text and ask for the title on the first line (only for the streaming endpoint), or make a quick separate call for the title once the story is done.

#### 3.2 Keep the model warm (S)
**Why:** avoids the extra load time after 5 idle minutes.
**How:** add `"keep_alive": "30m"` to the Ollama request in `llm.py`. On server start, send one request with an empty prompt, which loads the model without generating.

#### 3.3 Cancel button (S)
**Why:** a calm interface never traps the user.
**How:** create an `AbortController` in `script.js`, pass `signal` to `fetch`, and show a "Stop" link under the orb. With streaming, closing the connection also stops Ollama.

#### 3.4 Try a smaller model (S)
**Why:** a 3B model is often 2 to 3 times faster on the same hardware. The assignment says story quality doesn't matter.
**How:** `ollama pull llama3.2:3b` (or `qwen2.5:3b`) and set `MODEL_NAME`. Compare the "Story written in" log lines and keep whichever feels better. The health check will tell you if the name is wrong.

### Priority 4: Product features (make people feel the story)

| Idea | Why it helps | How |
|---|---|---|
| Mood and length options ("cozy", "hopeful", "mysterious"; short or medium) | The user shapes the story without writing a long prompt | Pastel pill buttons. `app.py` checks `mood` against an allowed list; `llm.py` inserts it into the template. |
| Read aloud | Listening is calming, and it's free and local | Browser `speechSynthesis.speak(new SpeechSynthesisUtterance(text))` with a gentle voice and a slower rate |
| Story shelf | People like going back to stories they loved | Save `{title, story, prompt, date}` in `localStorage` and show small cards under the form |
| Download or share | Lets people keep the story | Save it as a `.txt` file, or copy it as formatted text |
| "Continue this story" | Encourages people to stay | Send the previous story with a "continue" template |
| Accessibility pass | Calm for everyone, including screen-reader and keyboard users | `role="status"` on the loader, move focus to the title when the story appears, check colour contrast of grey text and white-on-pink button text |

### Priority 5: If it ever leaves your laptop

| Need | How |
|---|---|
| A real web server | `waitress` on Windows or `gunicorn` on Linux instead of `app.run()` |
| Many users at once | Ollama handles a few requests at a time, so add a queue and show the user their place in line |
| Abuse protection | Rate limiting per IP (for example `Flask-Limiter`) |
| Easy setup | A `Dockerfile` plus `docker-compose.yml` that runs both Flask and Ollama |
| Hosting without a GPU | Rewrite `llm.py` for a hosted LLM API, keeping `generate_story`, `check_ready` and the error classes. Nothing else changes, and `test_app.py` still passes. |
| HTTPS | Required for clipboard and microphone features on a real domain |

---

## 12. Target architecture (after Priority 3)

```
┌──────────────────────┐  GET /health        ┌──────────────────────────┐  stream_story()  ┌──────────────────┐
│       Browser        │ ──────────────────► │  app.py  (web layer)     │ ───────────────► │  llm.py          │
│                      │  POST /story/stream │  - routes, validation    │                  │  (LLM adapter)   │
│ script.js            │ ──────────────────► │  - error → HTTP status   │ ◄── chunks ───── │  - Ollama today  │
│ - streams the text   │ ◄─ text chunks ──── │  - streaming Response    │                  │  - keep_alive    │
│ - cancel (Abort)     │                     └──────────────────────────┘                  └────────┬─────────┘
│ - story shelf        │                                  ▲                                         │
└──────────────────────┘                                  │ tests with fakes                        ▼
                                                  tests/test_app.py                        ┌──────────────────┐
                                                  tests/test_llm.py                        │  Ollama          │
                                                                                           └──────────────────┘
```

## 13. Suggested order of work

| # | Improvement | Effort | Impact | Status |
|---|---|---|---|---|
| 1 | Git (1.1) | S | Safety for everything after | ✅ Done |
| 2 | Structured JSON output (1.2) | S | Reliable titles | ✅ Done |
| 3 | Honest error handling (1.3) | S | Correct messages when things fail | ✅ Done |
| 4 | Footer (1.4) + health check (1.5) | S | Truthful, fails early | ✅ Done |
| 5 | Split `llm.py` (2.2) + tests (2.1) + config (2.3) | M | Shows clean architecture, proves it works | ✅ Done |
| 6 | Streaming (3.1) + keep warm (3.2) + cancel (3.3) | M | Biggest jump in how the app feels | Next |
| 7 | Mood options + read aloud + story shelf (Priority 4) | M | Makes the experience personal and calming | |
