# Prompt Stories: Architecture and Improvement Plan

This document explains how Prompt Stories is built, why it is built that way, what its current weak spots are, and how to improve it, in priority order.

**Status:** Priority 1 of the roadmap is done (see section 11). Priorities 2 to 5 are open.

---

## 1. What the app does

A visitor types a one-line idea (for example "A whale who sings lullabies to ships"). The idea is sent to a large language model (LLM) running locally on this computer. The LLM writes a short story with a title, and the page shows it in a calm reading view.

**Goals of the current version**

- Simple enough that every line can be read and explained.
- Clear separation between the user interface, the server and the LLM.
- Runs fully on one computer, with no paid API and no account.
- Story quality is not a goal yet. Getting the pieces and the architecture right is.

---

## 2. System overview

```
┌──────────────────────┐  GET /health      ┌──────────────────────┐  GET /api/tags         ┌──────────────────────┐
│       Browser        │ ────────────────► │    Backend (Flask)   │ ─────────────────────► │   Ollama (local LLM) │
│                      │  POST /story      │                      │  POST /api/generate    │                      │
│ index.html  (layout) │ ────────────────► │ app.py               │ ─────────────────────► │ Qwen2.5 7B (Q4)      │
│ style.css   (looks)  │   {prompt}        │ - serves static files│  {model, prompt,       │ localhost:11434      │
│ script.js   (logic)  │                   │ - validates input    │   format: schema,      │                      │
│                      │ ◄──────────────── │ - builds the prompt  │   stream: false}       │                      │
│                      │  {title, story}   │ - parses JSON answer │ ◄───────────────────── │                      │
│                      │  or {error}       │ - maps errors        │  {response: "{...}"}   │                      │
└──────────────────────┘                   │ - health check       │                        └──────────────────────┘
        Layer 1                            └──────────────────────┘                                 Layer 3
     Presentation                                 Layer 2
                                              Application logic
```

Each layer has exactly one job and talks only to the layer next to it. The browser never talks to Ollama directly.

---

## 3. Folder structure

```
Prompt Stories/
├── app.py               # Backend: web server, /story and /health endpoints
├── requirements.txt     # Python packages (flask, requests)
├── README.md            # How to run the app, API summary
├── ARCHITECTURE.md      # This document
├── .gitignore
├── .git/                # Version history (one commit per improvement)
├── .claude/launch.json  # Lets the Claude desktop app start the dev server
├── .venv/               # Local Python packages (not committed)
└── static/              # Everything the browser downloads
    ├── index.html       # Page structure
    ├── style.css        # Visual design (no logic)
    └── script.js        # Page behaviour: health check, send prompt, show story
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

### 4.2 Backend (`app.py`)

A small Flask app. It is the only place that knows which model is used and how the LLM is instructed.

**Routes**

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Returns `static/index.html` |
| GET | `/style.css`, `/script.js` | Static files (Flask serves the `static/` folder at the site root) |
| POST | `/story` | Takes `{prompt}`, returns `{title, story}` or `{error}` |
| GET | `/health` | Returns `{ok: true, model}` or `{ok: false, error}` |

**Configuration** (top of `app.py`, overridable by environment variables)

| Setting | Default | Why it exists |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Where Ollama runs. The generate and tags URLs are built from it. |
| `MODEL_NAME` | Qwen2.5 7B Instruct (Q4_K_M) | Which model writes the story |
| `MAX_PROMPT_LENGTH` | 500 characters | Stops huge inputs |
| `TIMEOUT_SECONDS` | 180 | Local models are slow, but a request should not hang forever |
| `STORY_TEMPLATE` | "Write a short story (around 300 words)… Respond in JSON…" | The instructions wrapped around the user's idea |
| `STORY_SCHEMA` | `{title: string, story: string}` | Forces the model to answer with exactly these two fields |

**What `/story` does, in order**

1. Reads JSON from the request and trims the prompt.
2. Rejects empty or too-long prompts with `400`.
3. Inserts the prompt into `STORY_TEMPLATE`.
4. Calls Ollama with `format: STORY_SCHEMA` and `stream: false`, and waits for the full answer.
5. Parses the model's JSON answer into `title` and `story`.
6. Turns any failure into a clear JSON error with a fitting status code. Raw details go to the server log, not to the user.
7. Returns `{"title": "...", "story": "..."}`.

**What `/health` does**

1. Calls Ollama's `GET /api/tags` (the list of installed models) with a 5-second timeout.
2. If Ollama doesn't answer, returns `503` with "start Ollama".
3. If `MODEL_NAME` isn't in the list (with or without `:latest`), returns `503` with the `ollama pull` command.
4. Otherwise returns `200 {ok: true, model}`.

**Safety net:** an `@app.errorhandler(Exception)` turns any unexpected crash into `500 {"error": "..."}` and logs the full traceback. Normal HTTP errors such as 404 keep their usual response.

### 4.3 LLM layer (Ollama)

Ollama is a separate program that downloads and runs open models and exposes them over a local HTTP API.

| Item | Value |
|---|---|
| Endpoints used | `POST /api/generate` (write the story), `GET /api/tags` (list installed models) |
| Fields sent to generate | `model`, `prompt`, `format` (JSON schema), `stream: false` |
| Field read back | `response`: a JSON string such as `{"title": "...", "story": "..."}` |
| Ollama version on this machine | 0.5.7 (structured output needs 0.5 or newer) |
| Model | `hf.co/MaksimPro/Qwen2.5-7B-Instruct-merged1-Q4_K_M-GGUF` (4.7 GB) |

---

## 5. Life of one request

```mermaid
sequenceDiagram
    actor U as User
    participant B as Browser (script.js)
    participant F as Flask (app.py)
    participant O as Ollama

    B->>F: GET /health (on page load)
    F->>O: GET /api/tags
    O-->>F: installed models
    F-->>B: {ok: true}
    U->>B: Types an idea, clicks "Write my story"
    B->>B: setLoading(true): orb + rotating messages
    B->>F: POST /story {"prompt": "..."}
    F->>F: Validate (empty? longer than 500?)
    F->>O: POST /api/generate {model, prompt, format: STORY_SCHEMA, stream: false}
    Note over O: Loads model if needed,<br/>generates about 400 tokens
    O-->>F: {"response": "{\"title\": ..., \"story\": ...}"}
    F->>F: Parse JSON into title + story
    F-->>B: 200 {"title": "...", "story": "..."}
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
| A backend between browser and LLM | Prompt template and model live in one place. The LLM can be swapped without touching the UI. Errors are cleaned up in one place. | One more process to run |
| Flask | Short, readable code, simple routing, serves static files too | The built-in server is for development only |
| Ollama with a local model | Free, private, works offline, simple HTTP API | Slow without a strong GPU; quality depends on model size |
| Structured JSON output (`format` schema) | The title and story always arrive as separate fields, so nothing is guessed from the text | Needs Ollama 0.5+; makes word-by-word streaming harder (see 3.1) |
| `stream: false` | One request gives one response, which is the easiest flow to understand | The user waits with nothing to read |
| Health check on page load | Problems show up before the user writes anything | One extra small request per page load |
| Friendly errors for users, details in the log | Users see calm messages; developers still get the real cause | You need to look at the server log to debug |
| Vanilla HTML/CSS/JS | Anyone can open the files and follow them; no build tools | Harder to manage if the UI grows a lot |
| Prompt template on the server | Users can't change the instructions; output stays consistent | Changing the story style means editing the server |
| `textContent` instead of `innerHTML` | LLM output can never run as code in the page (prevents XSS) | No rich formatting such as bold or italics in the story |
| Validation in both browser and server | Fast feedback in the browser; the server is the real gatekeeper | Small duplication |
| Colours as CSS variables | Retheme the whole page from one place | None |

---

## 8. Security and privacy

| Topic | Current state |
|---|---|
| Code injection (XSS) | Safe: story text is always inserted with `textContent` |
| Input size | Limited to 500 characters, enforced on the server |
| Network exposure | Server binds to `127.0.0.1`, so other devices can't reach it |
| Debug mode | `debug=True`. The Flask debugger can run code, so this is only acceptable because the server is local-only (see 2.3). |
| Error details | Raw Ollama errors and tracebacks go to the server log only, never to the page |
| Prompt injection | A user can ask the model anything. The risk is low because the output is only shown as text and the model can't take actions. |
| Privacy | Prompts and stories never leave the computer. The only outside request is for fonts from Google Fonts, which the footer and an HTML comment describe accurately. Self-hosting the fonts would remove it. |
| Auth and rate limiting | None. Fine for a local app, needed if it is ever hosted. |

---

## 9. Performance (measured on this machine)

| Measurement | Value |
|---|---|
| Generation speed | About 13 tokens per second (Qwen2.5 7B Q4, on this computer) |
| A 300-word story | About 400 tokens, so about 30 seconds of pure generation |
| Model load when unloaded | About 5 seconds (much longer on the very first run) |
| End-to-end in testing | About 45 to 95 seconds per story (48 seconds with structured output) |
| Ollama default `keep_alive` | 5 minutes. After 5 idle minutes the model unloads and the next story is slower. |

The wait is the single biggest weakness of the experience. Priority 3 below is about fixing it.

---

## 10. Known limitations

### Fixed in Priority 1

| Was | Fix |
|---|---|
| The title depended on the LLM putting it on the first line | Structured JSON output with separate `title` and `story` fields (1.2) |
| A server crash was shown as "Could not reach the server" | The page only parses JSON replies; the server always answers errors with JSON (1.3) |
| Raw Ollama errors reached the user | Logged on the server; the user sees a calm message (1.3) |
| No startup check: problems only appeared after the first click | `GET /health` on page load with a gentle notice (1.5) |
| The footer said "nothing leaves your computer" while fonts came from Google | Footer reworded to a claim that is exactly true (1.4) |
| No version control | Git repository with one commit per improvement (1.1) |

### Still open

1. **No way to cancel.** After clicking, the user waits up to 180 seconds (see 3.3).
2. **The copy button has no fallback.** If the clipboard is blocked, it fails silently.
3. **Screen readers miss the loader.** The rotating waiting messages are not announced (see Priority 4, accessibility).
4. **No automated tests, unpinned dependencies, debug always on** (see Priority 2).
5. **The health notice doesn't recheck by itself.** If Ollama starts later, the notice stays until the page is refreshed or a story succeeds.

---

## 11. Improvement roadmap

Effort: **S** = under an hour, **M** = a few hours, **L** = a day or more.

### Priority 1: Fix what is fragile ✅ Done

| # | Item | What was done | Commit |
|---|---|---|---|
| 1.1 | Git | Repository created; each fix below is its own commit | `Initial version of Prompt Stories` |
| 1.2 | Structured JSON output | `STORY_SCHEMA` passed as Ollama's `format`; API now returns `{title, story}` | `Return title and story as structured JSON` |
| 1.3 | Honest error handling | JSON-only parsing in `script.js`; errors logged, not shown raw; JSON error handler for crashes | `Make error handling honest` |
| 1.4 | Footer claim | Reworded to "your ideas never leave it"; HTML comment notes the font request. (Self-hosting fonts is still an option.) | `Make the footer privacy claim accurate` |
| 1.5 | Health check | `GET /health` checks Ollama and the model; the page shows a notice if not ready | `Add a health check for Ollama and the model` |

How each was verified: every `/story` error path (bad JSON, empty story, Ollama error, Ollama down, timeout, crash) was checked with a fake Ollama; `/health` was checked with the real model, a wrong model name and Ollama unreachable; the page was checked in the browser with a real story, a simulated "model not ready" notice and a simulated HTML error page.

### Priority 2: Engineering quality

#### 2.1 Automated tests (M)
**Why:** proves the backend works without running a model, and catches regressions.
**How:** `pytest` with Flask's test client. Replace `requests.post` and `requests.get` with fakes so tests run in milliseconds.

```python
# tests/test_app.py
import json
from unittest.mock import Mock
import app as app_module

client = app_module.app.test_client()

def test_empty_prompt_is_rejected():
    response = client.post("/story", json={"prompt": ""})
    assert response.status_code == 400

def test_story_is_returned(monkeypatch):
    fake = Mock()
    fake.json.return_value = {"response": json.dumps({"title": "A Title", "story": "Once upon a time..."})}
    monkeypatch.setattr(app_module.requests, "post", lambda *a, **k: fake)
    response = client.post("/story", json={"prompt": "a cat"})
    assert response.status_code == 200
    assert response.get_json()["title"] == "A Title"
```

Also cover: answer that isn't JSON (502), Ollama down (503), timeout (504), unexpected crash (500), and `/health` with a missing model.

#### 2.2 Separate the LLM client from the web layer (S)
**Why:** right now `app.py` knows both HTTP routes and Ollama details. Splitting them makes swapping the LLM a one-file change, which is the main point of the architecture.
**How:**

```
app.py   → routes, validation, turning errors into HTTP responses
llm.py   → generate_story(prompt) -> {"title", "story"}, is_ready() -> (ok, message)
           the only file that knows about Ollama
```

`llm.py` raises its own errors (`LLMUnavailable`, `LLMTimeout`, `LLMBadAnswer`) and `app.py` maps them to 503, 504 and 502. To switch to another provider later, write a new `llm.py` and leave everything else alone.

#### 2.3 Configuration and dependency hygiene (S)
- Pin exact versions in `requirements.txt` (`pip freeze > requirements.txt`) so the app installs the same way everywhere.
- Read `debug` from an environment variable so it is off by default.
- Add a `.env.example` listing `OLLAMA_BASE_URL` and `MODEL_NAME`.
- Log each request's duration and Ollama's `eval_count` so you can see performance over time.

### Priority 3: Make the wait feel shorter (biggest experience win)

#### 3.1 Stream the story word by word (M)
**Why:** the user starts reading after about 2 seconds instead of staring at a loader for a minute. The total time is the same, but it feels much faster.
**How:**
- Ollama: send `"stream": true`. It returns one small JSON object per line.
- Flask: return a generator as a streaming `Response`.
- Browser: read the response body piece by piece.

```python
from flask import Response, stream_with_context

def generate():
    with requests.post(OLLAMA_GENERATE_URL, json={**payload, "stream": True},
                       stream=True, timeout=TIMEOUT_SECONDS) as r:
        for line in r.iter_lines():
            if line:
                yield json.loads(line).get("response", "")

return Response(stream_with_context(generate()), mimetype="text/plain")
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

**Trade-off with 1.2:** half a JSON object can't be shown nicely, so structured output and streaming don't mix well. Options: stream plain text and ask for the title on the first line (the old approach, only for the streaming endpoint), or make a quick separate call for the title once the story is done.

#### 3.2 Keep the model warm (S)
**Why:** avoids the extra load time after 5 idle minutes.
**How:** add `"keep_alive": "30m"` to the Ollama request. On server start, send one request with an empty prompt, which loads the model without generating.

#### 3.3 Cancel button (S)
**Why:** a calm interface never traps the user.
**How:** create an `AbortController` in `script.js`, pass `signal` to `fetch`, and show a "Stop" link under the orb. With streaming, closing the connection also stops Ollama.

#### 3.4 Try a smaller model (S)
**Why:** a 3B model is often 2 to 3 times faster on the same hardware. The assignment says story quality doesn't matter.
**How:** `ollama pull llama3.2:3b` (or `qwen2.5:3b`) and set `MODEL_NAME`. Compare speed and keep whichever feels better. The health check will tell you if the name is wrong.

### Priority 4: Product features (make people feel the story)

| Idea | Why it helps | How |
|---|---|---|
| Mood and length options ("cozy", "hopeful", "mysterious"; short or medium) | The user shapes the story without writing a long prompt | Pastel pill buttons. Send `mood` to the server, check it against an allowed list, insert it into the template. |
| Read aloud | Listening is calming, and it's free and local | Browser `speechSynthesis.speak(new SpeechSynthesisUtterance(text))` with a gentle voice and a slower rate |
| Story shelf | People like going back to stories they loved | Save `{title, story, prompt, date}` in `localStorage` and show small cards under the form |
| Download or share | Lets people keep the story | Save it as a `.txt` file, or copy it as formatted text |
| "Continue this story" | Encourages people to stay | Send the previous story with a "continue" template |
| Accessibility pass | Calm for everyone, including screen-reader and keyboard users | `role="status"` on the loader, move focus to the title when the story appears, check colour contrast of grey text and white-on-pink button text |

### Priority 5: If it ever leaves your laptop

| Need | How |
|---|---|
| A real web server | `waitress` on Windows or `gunicorn` on Linux instead of `app.run(debug=True)` |
| Many users at once | Ollama handles a few requests at a time, so add a queue and show the user their place in line |
| Abuse protection | Rate limiting per IP (for example `Flask-Limiter`) |
| Easy setup | A `Dockerfile` plus `docker-compose.yml` that runs both Flask and Ollama |
| Hosting without a GPU | Thanks to 2.2, swap `llm.py` for a hosted LLM API. The rest of the app doesn't change. |
| HTTPS | Required for clipboard and microphone features on a real domain |

---

## 12. Target architecture (after Priorities 2 and 3)

```
┌──────────────────────┐  GET /health        ┌──────────────────────────┐                ┌──────────────────┐
│       Browser        │ ──────────────────► │  app.py  (web layer)     │                │                  │
│                      │  POST /story/stream │  - routes, validation    │  generate()    │  llm.py          │
│ script.js            │ ──────────────────► │  - error → HTTP mapping  │ ─────────────► │  (LLM adapter)   │
│ - streams the text   │ ◄─ text chunks ──── │  - logging, timing       │ ◄── chunks ─── │  - Ollama today  │
│ - cancel (Abort)     │                     └──────────────────────────┘                │  - any LLM later │
│ - story shelf        │                                  ▲                              └────────┬─────────┘
└──────────────────────┘                                  │ pytest + fake LLM                     │ keep_alive 30m
                                                    tests/test_app.py                             ▼
                                                                                         ┌──────────────────┐
                                                                                         │  Ollama          │
                                                                                         └──────────────────┘
```

## 13. Suggested order of work

| # | Improvement | Effort | Impact | Status |
|---|---|---|---|---|
| 1 | Git (1.1) | S | Safety for everything after | ✅ Done |
| 2 | Structured JSON output (1.2) | S | Reliable titles | ✅ Done |
| 3 | Honest error handling (1.3) | S | Correct messages when things fail | ✅ Done |
| 4 | Footer (1.4) + health check (1.5) | S | Truthful, fails early | ✅ Done |
| 5 | Split `llm.py` (2.2) + tests (2.1) | M | Shows clean architecture, proves it works | Next |
| 6 | Streaming (3.1) + keep warm (3.2) + cancel (3.3) | M | Biggest jump in how the app feels | |
| 7 | Mood options + read aloud + story shelf (Priority 4) | M | Makes the experience personal and calming | |
