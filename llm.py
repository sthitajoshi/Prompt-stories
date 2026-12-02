"""
Prompt Stories - LLM adapter.

This is the only file that knows about Ollama. The web layer (app.py) uses
just two functions and never sees Ollama's URLs or reply format:

    generate_story(prompt) -> {"title": "...", "story": "..."}
    check_ready()          -> returns nothing if the LLM is ready, raises LLMError if not

To use a different LLM later, rewrite this file but keep those two functions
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
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_GENERATE_URL = f"{OLLAMA_BASE_URL}/api/generate"   # writes text
OLLAMA_TAGS_URL = f"{OLLAMA_BASE_URL}/api/tags"           # lists installed models
MODEL_NAME = os.environ.get(
    "MODEL_NAME", "hf.co/MaksimPro/Qwen2.5-7B-Instruct-merged1-Q4_K_M-GGUF:latest"
)
TIMEOUT_SECONDS = 180     # local models can be slow, so give them time
KEEP_ALIVE = "30m"        # keep the model in memory this long after the last story
                          # (Ollama's default is 5 minutes, then the next story waits to reload it)

# The prompt template lives on the server, not in the browser.
# The user only types the idea; this file decides how to ask the LLM.
STORY_TEMPLATE = (
    "Write a short story (around 300 words) based on this idea:\n\n"
    "{prompt}\n\n"
    "Separate paragraphs with a blank line. "
    'Respond in JSON with two fields: "title" (a short story title) '
    'and "story" (the story text, plain text only).'
)

# The shape of the answer we want from the LLM. Ollama uses this schema to
# force the model to reply with valid JSON that has exactly these fields,
# so we never have to guess which part of the text is the title.
STORY_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "story": {"type": "string"},
    },
    "required": ["title", "story"],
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
# The two functions the rest of the app uses
# ---------------------------------------------------------------------------
def generate_story(prompt):
    """Ask the LLM for a story based on `prompt`. Returns {"title": ..., "story": ...}."""
    started = time.monotonic()

    # 1. Send the request to Ollama.
    #    "format" makes the model answer with JSON that matches STORY_SCHEMA.
    #    "stream": False means Ollama sends the whole story back in one reply.
    try:
        response = requests.post(
            OLLAMA_GENERATE_URL,
            json={
                "model": MODEL_NAME,
                "prompt": STORY_TEMPLATE.format(prompt=prompt),
                "format": STORY_SCHEMA,
                "stream": False,
                "keep_alive": KEEP_ALIVE,
            },
            timeout=TIMEOUT_SECONDS,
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
