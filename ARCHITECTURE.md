# Prompt Stories: Architecture and Improvement Plan

This document explains how Prompt Stories is built, why it is built that way, what its current weak spots are, and how to improve it, in priority order.

---

## 1. What the app does

A visitor types a one-line idea (for example "A whale who sings lullabies to ships"). The idea is sent to a large language model (LLM) running locally on this computer. The LLM writes a short story, and the page shows it in a calm reading view.

**Goals of the current version**

- Simple enough that every line can be read and explained.
- Clear separation between the user interface, the server and the LLM.
- Runs fully on one computer, with no paid API and no account.
- Story quality is not a goal yet. Getting the pieces and the architecture right is.

---

## 2. System overview

```
┌──────────────────────┐   POST /story     ┌──────────────────────┐   POST /api/generate   ┌──────────────────────┐
│       Browser        │ ────────────────► │    Backend (Flask)   │ ─────────────────────► │   Ollama (local LLM) │
│                      │   {prompt}        │                      │   {model, prompt,      │                      │
│ index.html  (layout) │                   │ app.py               │    stream: false}      │ Qwen2.5 7B (Q4)      │
│ style.css   (looks)  │ ◄──────────────── │ - serves static files│ ◄───────────────────── │ localhost:11434      │
│ script.js   (logic)  │   {story} or      │ - validates input    │   {response: "..."}    │                      │
│                      │   {error}         │ - builds the prompt  │                        │                      │
└──────────────────────┘                   │ - maps errors        │                        └──────────────────────┘
        Layer 1                            └──────────────────────┘                                 Layer 3
     Presentation                                 Layer 2
                                              Application logic
```

Each layer has exactly one job and talks only to the layer next to it. The browser never talks to Ollama directly.

---

## 3. Folder structure

```
Prompt Stories/
├── app.py               # Backend: web server + /story endpoint
├── requirements.txt     # Python packages (flask, requests)
├── README.md            # How to run the app
├── ARCHITECTURE.md      # This document
├── .gitignore
├── .claude/launch.json  # Lets the Claude desktop app start the dev server
├── .venv/               # Local Python packages (not committed)
└── static/              # Everything the browser downloads
    ├── index.html       # Page structure
    ├── style.css        # Visual design (no logic)
    └── script.js        # Page behaviour: send prompt, show story
```

---

## 4. Components

### 4.1 Frontend (`static/`)

Plain HTML, CSS and JavaScript. No framework and no build step, so the files the browser runs are exactly the files in the folder.

| File | Responsibility |
|---|---|
| `index.html` | The four parts of the page: welcome, prompt card, waiting/error area, reading view |
| `style.css` | All visuals. Colours are defined once as CSS variables at the top. Respects "reduce motion". |
| `script.js` | All behaviour, split into numbered sections (greeting, submit, loading, show story) |

**Key functions in `script.js`**

| Function / handler | What it does |
|---|---|
| Greeting block | Picks "Good morning / afternoon / evening" from the clock |
| Chip click handler | Copies the chip's `data-idea` into the input |
| `form` submit handler | Validates, calls `POST /story`, routes the result to `showStory` or `showError` |
| `setLoading(isLoading)` | Disables the button, shows the breathing orb, rotates the waiting messages |
| `showStory(story, prompt)` | Splits off the title (first line), builds one `<p>` per paragraph, adds reading time |
| `showError(message)` | Shows a friendly error box |
| Copy / Write another | Copies the story to the clipboard, or returns to the top for a new idea |

**UI states**

```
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
| POST | `/story` | Takes `{prompt}`, returns `{story}` or `{error}` |

**Configuration** (top of `app.py`, overridable by environment variables)

| Setting | Default | Why it exists |
|---|---|---|
| `OLLAMA_URL` | `http://localhost:11434/api/generate` | Where the LLM lives |
| `MODEL_NAME` | Qwen2.5 7B Instruct (Q4_K_M) | Which model writes the story |
| `MAX_PROMPT_LENGTH` | 500 characters | Stops huge inputs |
| `TIMEOUT_SECONDS` | 180 | Local models are slow, but a request should not hang forever |
| `STORY_TEMPLATE` | "Write a short story (around 300 words)…" | The instructions wrapped around the user's idea |

**What `/story` does, in order**

1. Reads JSON from the request and trims the prompt.
2. Rejects empty or too-long prompts with `400`.
3. Inserts the prompt into `STORY_TEMPLATE`.
4. Calls Ollama with `stream: false` and waits for the full answer.
5. Turns any failure into a clear JSON error with a fitting status code.
6. Returns `{"story": "..."}`.

### 4.3 LLM layer (Ollama)

Ollama is a separate program that downloads and runs open models and exposes them over a local HTTP API.

| Item | Value |
|---|---|
| Endpoint used | `POST /api/generate` |
| Fields sent | `model`, `prompt`, `stream: false` |
| Field read back | `response` (the generated text) |
| Ollama version on this machine | 0.5.7 |
| Model | `hf.co/MaksimPro/Qwen2.5-7B-Instruct-merged1-Q4_K_M-GGUF` (4.7 GB) |

---

## 5. Life of one request

```mermaid
sequenceDiagram
    actor U as User
    participant B as Browser (script.js)
    participant F as Flask (app.py)
    participant O as Ollama

    U->>B: Types an idea, clicks "Write my story"
    B->>B: setLoading(true): orb + rotating messages
    B->>F: POST /story {"prompt": "..."}
    F->>F: Validate (empty? longer than 500?)
    F->>O: POST /api/generate {model, prompt: STORY_TEMPLATE, stream: false}
    Note over O: Loads model if needed,<br/>generates about 400 tokens
    O-->>F: {"response": "Title\n\nStory text..."}
    F-->>B: 200 {"story": "Title\n\nStory text..."}
    B->>B: showStory(): split title, build paragraphs
    B-->>U: Story fades in, paragraph by paragraph
```

---

## 6. API contract

**`POST /story`**

Request:

```json
{ "prompt": "A whale who sings lullabies to ships" }
```

Success, `200`:

```json
{ "story": "Whispers of the Deep\n\nIn the vast, mysterious expanse..." }
```

Errors always have the shape `{ "error": "Human-readable message" }`:

| Status | Meaning | Cause |
|---|---|---|
| 400 | Bad request | Prompt empty or longer than 500 characters |
| 502 | Bad gateway | Ollama returned an error or an empty story |
| 503 | Service unavailable | Ollama is not running |
| 504 | Gateway timeout | Ollama took longer than 180 seconds |

---

## 7. Design decisions and trade-offs

| Decision | Why | Trade-off |
|---|---|---|
| A backend between browser and LLM | Prompt template and model live in one place. The LLM can be swapped without touching the UI. Errors are cleaned up in one place. | One more process to run |
| Flask | About 80 readable lines, simple routing, serves static files too | The built-in server is for development only and handles requests one at a time |
| Ollama with a local model | Free, private, works offline, simple HTTP API | Slow without a strong GPU; quality depends on model size |
| `stream: false` | One request gives one response, which is the easiest flow to understand | The user waits with nothing to read |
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
| Debug mode | `debug=True`. The Flask debugger can run code, so this is only acceptable because the server is local-only. |
| Prompt injection | A user can ask the model anything. The risk is low because the output is only shown as text and the model can't take actions. |
| Privacy | Prompts and stories never leave the computer. **However**, the page loads fonts from Google Fonts, so the browser does contact Google (see improvement 1.4). |
| Auth and rate limiting | None. Fine for a local app, needed if it is ever hosted. |

---

## 9. Performance (measured on this machine)

| Measurement | Value |
|---|---|
| Generation speed | About 13 tokens per second (Qwen2.5 7B Q4, on this computer) |
| A 300-word story | About 400 tokens, so about 30 seconds of pure generation |
| Model load when unloaded | About 5 seconds (much longer on the very first run) |
| End-to-end in testing | About 45 to 95 seconds per story |
| Ollama default `keep_alive` | 5 minutes. After 5 idle minutes the model unloads and the next story is slower. |

The wait is the single biggest weakness of the experience. Priority 3 below is about fixing it.

---

## 10. Known limitations

These are real issues in the current code, not just ideas:

1. **The title depends on the LLM's formatting.** `showStory` assumes the first line is the title. If the model skips the title, the first sentence becomes the heading.
2. **Some errors show the wrong message.** `script.js` calls `response.json()` on every reply. If the server ever returns an HTML error page (for example an unexpected crash in debug mode), parsing fails and the user sees "Could not reach the server", which is wrong.
3. **Raw Ollama errors reach the user.** On an HTTP error, `app.py` puts Ollama's raw text into the message (for example a "model not found" error).
4. **No way to cancel.** After clicking, the user waits up to 180 seconds.
5. **No startup check.** If the model name is wrong or Ollama is off, you only find out after the first click.
6. **The footer claim is not exactly true.** "Nothing leaves your computer" is true for prompts and stories, but the fonts come from Google.
7. **The copy button has no fallback.** If the clipboard is blocked, it fails silently.
8. **Screen readers miss the loader.** The rotating waiting messages are not announced.
9. **No automated tests, no version control, unpinned dependencies.**

---

## 11. Improvement roadmap

Effort: **S** = under an hour, **M** = a few hours, **L** = a day or more.

### Priority 1: Fix what is fragile (do these before submitting)

#### 1.1 Put the project in Git (S)
**Why:** reviewers expect history, and it protects you while changing things.
**How:** `git init`, commit the current working version, then make one commit per improvement below.

#### 1.2 Ask the LLM for structured JSON (S)
**Why:** fixes limitation 1. The title and story come back as separate fields instead of being guessed from the first line.
**How:** Ollama 0.5+ supports a JSON schema in the `format` field.

```python
STORY_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "story": {"type": "string"}},
    "required": ["title", "story"],
}

response = requests.post(OLLAMA_URL, json={
    "model": MODEL_NAME,
    "prompt": STORY_TEMPLATE.format(prompt=prompt),
    "format": STORY_SCHEMA,
    "stream": False,
}, timeout=TIMEOUT_SECONDS)

result = json.loads(response.json()["response"])
return jsonify(title=result["title"], story=result["story"])
```

The API contract then becomes `{title, story}`, and `showStory` no longer needs to split lines.

#### 1.3 Make error handling honest (S)
**Why:** fixes limitations 2 and 3.
**How:**
- In `script.js`, only parse JSON when the server sent JSON:
  ```js
  const isJson = response.headers.get("content-type")?.includes("application/json");
  const data = isJson ? await response.json() : {};
  ```
- In `app.py`, log Ollama's raw error on the server (`app.logger.error(...)`) and send the user a friendly message. Add a Flask error handler so unexpected crashes also return JSON.

#### 1.4 Self-host the fonts, or reword the footer (S)
**Why:** fixes limitation 6. A privacy claim should be exactly true.
**How:** download the three font files into `static/fonts/` and use `@font-face` in `style.css`, or change the footer to "Your stories are written on your computer."

#### 1.5 Add a health check (S)
**Why:** fixes limitation 5. You get a clear message before the user clicks anything.
**How:** add `GET /health`, which calls Ollama's `GET /api/tags` and checks that `MODEL_NAME` is in the list. Call it once on page load and show a gentle banner if the model isn't ready.

### Priority 2: Engineering quality

#### 2.1 Automated tests (M)
**Why:** proves the backend works without running a model, and catches regressions.
**How:** `pytest` with Flask's test client. Replace `requests.post` with a fake so tests run in milliseconds.

```python
# tests/test_app.py
from unittest.mock import Mock
import app as app_module

client = app_module.app.test_client()

def test_empty_prompt_is_rejected():
    response = client.post("/story", json={"prompt": ""})
    assert response.status_code == 400

def test_story_is_returned(monkeypatch):
    fake = Mock()
    fake.json.return_value = {"response": "A Title\n\nOnce upon a time..."}
    monkeypatch.setattr(app_module.requests, "post", lambda *a, **k: fake)
    response = client.post("/story", json={"prompt": "a cat"})
    assert response.status_code == 200
    assert "Once upon a time" in response.get_json()["story"]
```

Also test the 503 path (raise `requests.exceptions.ConnectionError` from the fake) and the 504 path (`Timeout`).

#### 2.2 Separate the LLM client from the web layer (S)
**Why:** right now `app.py` knows both HTTP routes and Ollama details. Splitting them makes swapping the LLM a one-file change, which is the main point of the architecture.
**How:**

```
app.py   → routes, validation, turning errors into HTTP responses
llm.py   → generate_story(prompt) -> {"title", "story"}; the only file that knows about Ollama
```

`llm.py` raises its own errors (`LLMUnavailable`, `LLMTimeout`) and `app.py` maps them to 503 and 504. To switch to another provider later, write a new `generate_story` and leave everything else alone.

#### 2.3 Configuration and dependency hygiene (S)
- Pin exact versions in `requirements.txt` (`pip freeze > requirements.txt`) so the app installs the same way everywhere.
- Read `debug` from an environment variable so it is off by default.
- Add a `.env.example` listing `OLLAMA_URL` and `MODEL_NAME`.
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
    with requests.post(OLLAMA_URL, json={**payload, "stream": True},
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

**Trade-off:** structured JSON (1.2) and streaming don't mix well, because half a JSON object can't be shown. If you stream, keep the "title on the first line" approach for display and use structured output only for the non-streaming endpoint.

#### 3.2 Keep the model warm (S)
**Why:** avoids the extra load time after 5 idle minutes.
**How:** add `"keep_alive": "30m"` to the Ollama request. On server start, send one request with an empty prompt, which loads the model without generating.

#### 3.3 Cancel button (S)
**Why:** fixes limitation 4. A calm interface never traps the user.
**How:** create an `AbortController` in `script.js`, pass `signal` to `fetch`, and show a "Stop" link under the orb. With streaming, closing the connection also stops Ollama.

#### 3.4 Try a smaller model (S)
**Why:** a 3B model is often 2 to 3 times faster on the same hardware. The assignment says story quality doesn't matter.
**How:** `ollama pull llama3.2:3b` (or `qwen2.5:3b`) and set `MODEL_NAME`. Compare speed and keep whichever feels better.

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

## 12. Target architecture (after Priorities 1 to 3)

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

| # | Improvement | Effort | Impact |
|---|---|---|---|
| 1 | Git (1.1) | S | Safety for everything after |
| 2 | Structured JSON output (1.2) | S | Reliable titles |
| 3 | Honest error handling (1.3) | S | Correct messages when things fail |
| 4 | Fonts or footer (1.4) + health check (1.5) | S | Truthful, fails early |
| 5 | Split `llm.py` (2.2) + tests (2.1) | M | Shows clean architecture, proves it works |
| 6 | Streaming (3.1) + keep warm (3.2) + cancel (3.3) | M | Biggest jump in how the app feels |
| 7 | Mood options + read aloud + story shelf (Priority 4) | M | Makes the experience personal and calming |
