"""
Prompt Stories - LLM adapter.

This is the only file that knows about Ollama. The web layer (app.py) uses
these functions and never sees Ollama's URLs or reply format:

    generate_story(prompt)      -> {"title": "...", "story": "..."}   (all at once)
    generate_title(prompt)      -> "A short title"                      (quick)
    stream_story(prompt, title) -> yields the story piece by piece      (as it is written)
    check_ready()               -> returns nothing if the LLM is ready, raises LLMError if not
    warm_up()                   -> loads the model ahead of time

To use a different LLM later, rewrite this file but keep those functions
and the error classes below. Nothing else in the app has to change.
"""

import json
import logging
import os
import time

import requests

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Settings. Change these here (or with environment variables).
# ---------------------------------------------------------------------------
# 127.0.0.1 rather than "localhost": on Windows, "localhost" tries IPv6 first,
# and since Ollama only listens on IPv4, every request lost about 2 seconds.
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
OLLAMA_GENERATE_URL = f"{OLLAMA_BASE_URL}/api/generate"   # writes text
OLLAMA_TAGS_URL = f"{OLLAMA_BASE_URL}/api/tags"           # lists installed models
MODEL_NAME = os.environ.get(
    "MODEL_NAME", "hf.co/MaksimPro/Qwen2.5-7B-Instruct-merged1-Q4_K_M-GGUF:latest"
)
TIMEOUT_SECONDS = 180     # local models can be slow, so give them time
KEEP_ALIVE = "30m"        # keep the model in memory this long after the last story
                          # (Ollama's default is 5 minutes, then the next story waits to reload it)

# ---------------------------------------------------------------------------
# Prompt templates. They live on the server, not in the browser: the user
# only types the idea, and this file decides how to ask the LLM.
# ---------------------------------------------------------------------------

# Used by generate_story: the whole story and its title in one JSON answer.
STORY_TEMPLATE = (
    "Write a short story (around 300 words) based on this idea:\n\n"
    "{prompt}\n\n"
    "Separate paragraphs with a blank line. "
    'Respond in JSON with two fields: "title" (a short story title) '
    'and "story" (the story text, plain text only).'
)

# Used by generate_title: just a title, so it comes back in a second or two.
TITLE_TEMPLATE = (
    "Suggest a short, evocative title (at most six words) for a short story "
    "based on this idea:\n\n"
    "{prompt}\n\n"
    'Respond in JSON with one field: "title".'
)

# Used by stream_story: plain text (no JSON), so every word can be shown as
# soon as it is written. The title is passed in so the story matches it.
STREAM_STORY_TEMPLATE = (
    'Write a short story (around 300 words) called "{title}", based on this idea:\n\n'
    "{prompt}\n\n"
    "Separate paragraphs with a blank line. "
    "Write only the story itself: no title, no headings, plain text only."
)

# The shapes of the JSON answers we want. Ollama uses these schemas to force
# the model to reply with valid JSON that has exactly these fields.
STORY_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "story": {"type": "string"},
    },
    "required": ["title", "story"],
}

TITLE_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}},
    "required": ["title"],
}


# ---------------------------------------------------------------------------
# Errors. Each one carries a message that is safe to show to the user.
# app.py decides which HTTP status code each kind of error gets.
# ---------------------------------------------------------------------------
class LLMError(Exception):
    """Something went wrong while talking to the LLM."""


class LLMUnavailable(LLMError):
    """The LLM isn't running or can't be reached."""


class LLMTimeout(LLMError):
    """The LLM took too long to answer."""


class LLMBadAnswer(LLMError):
    """The LLM answered, but not with a usable story (an error, the wrong shape, or nothing)."""


class ModelNotInstalled(LLMError):
    """The LLM is running, but the model we want isn't installed."""


# ---------------------------------------------------------------------------
# Talking to Ollama (used by the functions below)
# ---------------------------------------------------------------------------
def _send_to_ollama(payload, stream=False):
    """POST `payload` to Ollama's generate endpoint. Turns network problems into LLM errors."""
    try:
        response = requests.post(
            OLLAMA_GENERATE_URL, json=payload, stream=stream, timeout=TIMEOUT_SECONDS
        )
        response.raise_for_status()
    except requests.exceptions.ConnectionError:
        raise LLMUnavailable("Cannot reach the LLM. Is Ollama running?")
    except requests.exceptions.Timeout:
        raise LLMTimeout("The LLM took too long to answer. Please try again.")
    except requests.exceptions.HTTPError:
        # Keep Ollama's raw error in the server log; the user gets a calm message.
        log.error("Ollama error %s: %s", response.status_code, response.text[:500])
        raise LLMBadAnswer("The story model ran into a problem. Please try again in a moment.")
    return response


# ---------------------------------------------------------------------------
# The functions the rest of the app uses
# ---------------------------------------------------------------------------
def generate_story(prompt):
    """Ask the LLM for a whole story in one go. Returns {"title": ..., "story": ...}."""
    started = time.monotonic()

    # 1. Ask Ollama. "format" makes the model answer with JSON matching STORY_SCHEMA,
    #    and "stream": False means the whole answer comes back in one reply.
    response = _send_to_ollama({
        "model": MODEL_NAME,
        "prompt": STORY_TEMPLATE.format(prompt=prompt),
        "format": STORY_SCHEMA,
        "stream": False,
        "keep_alive": KEEP_ALIVE,
    })

    # 2. Ollama puts the model's answer (a JSON string) in its "response" field.
    #    Parse that string into a title and a story.
    try:
        result = json.loads(response.json()["response"])
        title = str(result["title"]).strip()
        story = str(result["story"]).strip()
    except (ValueError, KeyError, TypeError):
        log.error("Unexpected answer from Ollama: %s", response.text[:500])
        raise LLMBadAnswer("The story came back in an unexpected shape. Please try again.")

    if not story:
        raise LLMBadAnswer("The LLM returned an empty story. Please try again.")

    # 3. Log how long it took, so slow stories are easy to spot.
    #    Ollama reports "eval_count": how many tokens (word pieces) it wrote.
    log.info(
        "Story written in %.1fs (%s tokens, model %s)",
        time.monotonic() - started,
        response.json().get("eval_count", "?"),
        MODEL_NAME,
    )
    return {"title": title or "Untitled", "story": story}


def generate_title(prompt):
    """Ask the LLM for a short title for the idea. Quick, because it is only a few words."""
    started = time.monotonic()
    response = _send_to_ollama({
        "model": MODEL_NAME,
        "prompt": TITLE_TEMPLATE.format(prompt=prompt),
        "format": TITLE_SCHEMA,
        "stream": False,
        "keep_alive": KEEP_ALIVE,
    })

    try:
        title = str(json.loads(response.json()["response"])["title"]).strip()
    except (ValueError, KeyError, TypeError):
        # A missing title shouldn't stop the story, so fall back instead of failing.
        log.warning("Unexpected title answer from Ollama: %s", response.text[:500])
        title = ""

    log.info("Title written in %.1fs", time.monotonic() - started)
    return title or "Untitled"


def stream_story(prompt, title):
    """Yield the story piece by piece (a few letters at a time) as the LLM writes it."""
    started = time.monotonic()
    first_words_after = None

    # "stream": True makes Ollama send one small JSON object per line as it writes:
    #   {"response": "Once", "done": false}
    #   {"response": " upon", "done": false}
    #   ...
    #   {"response": "", "done": true, "eval_count": 380}
    response = _send_to_ollama(
        {
            "model": MODEL_NAME,
            "prompt": STREAM_STORY_TEMPLATE.format(prompt=prompt, title=title),
            "stream": True,
            "keep_alive": KEEP_ALIVE,
        },
        stream=True,
    )

    try:
        for line in response.iter_lines():
            if not line:
                continue
            piece = json.loads(line)

            if "error" in piece:
                log.error("Ollama error while streaming: %s", piece["error"])
                raise LLMBadAnswer("The story model stopped unexpectedly. Please try again.")

            if piece.get("response"):
                if first_words_after is None:
                    first_words_after = time.monotonic() - started
                yield piece["response"]

            if piece.get("done"):
                log.info(
                    "Story streamed in %.1fs (first words after %.1fs, %s tokens, model %s)",
                    time.monotonic() - started,
                    first_words_after or 0,
                    piece.get("eval_count", "?"),
                    MODEL_NAME,
                )
    except GeneratorExit:
        # Whoever was reading the story stopped early (the user pressed Stop).
        log.info("Story stopped early after %.1fs", time.monotonic() - started)
        raise
    except ValueError:
        log.error("Ollama sent a line that isn't JSON while streaming")
        raise LLMBadAnswer("The story model stopped unexpectedly. Please try again.")
    except requests.exceptions.RequestException:
        # The connection dropped (or went silent too long) in the middle of the story.
        raise LLMUnavailable("Lost the connection to the story model. Please try again.")
    finally:
        # Always close the connection. If the user pressed Stop, this is also
        # what tells Ollama to stop writing.
        response.close()


def warm_up():
    """Load the model into memory ahead of time, so the first story starts faster.

    Sending Ollama a request with no prompt just loads the model. This never
    raises: if Ollama isn't running, the health check tells the user instead.
    """
    try:
        response = requests.post(
            OLLAMA_GENERATE_URL,
            json={"model": MODEL_NAME, "keep_alive": KEEP_ALIVE},
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        log.info("Model %s is loaded and ready", MODEL_NAME)
    except requests.exceptions.RequestException as error:
        log.warning("Could not warm up the model: %s", error)


def check_ready():
    """Raise an LLMError if Ollama isn't running or the model isn't installed."""
    try:
        response = requests.get(OLLAMA_TAGS_URL, timeout=5)
        response.raise_for_status()
        installed = [model["name"] for model in response.json().get("models", [])]
    except (requests.exceptions.RequestException, ValueError, KeyError):
        raise LLMUnavailable("The story model isn't running. Start Ollama, then refresh this page.")

    # Ollama adds ":latest" when a model has no version tag, so accept both forms.
    if MODEL_NAME not in installed and f"{MODEL_NAME}:latest" not in installed:
        raise ModelNotInstalled(f"The model {MODEL_NAME} isn't installed. Run: ollama pull {MODEL_NAME}")
