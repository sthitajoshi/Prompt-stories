"""
Prompt Stories - backend server.

This file has three jobs:
  1. Serve the web page (the files inside the "static" folder).
  2. POST /story: take the user's prompt, send it to a local LLM
     (running in Ollama), and return the title and story.
  3. GET /health: tell the page whether Ollama and the model are ready.

Flow of one request:
  Browser --(POST /story {prompt})--> this server --(POST /api/generate)--> Ollama
  Browser <----({title, story})------ this server <-------({response})----- Ollama
"""

import json
import os

import requests
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

# ---------------------------------------------------------------------------
# Settings. Change these here (or with environment variables) and nothing else
# in the app needs to change.
# ---------------------------------------------------------------------------
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_GENERATE_URL = f"{OLLAMA_BASE_URL}/api/generate"   # writes text
OLLAMA_TAGS_URL = f"{OLLAMA_BASE_URL}/api/tags"           # lists installed models
MODEL_NAME = os.environ.get(
    "MODEL_NAME", "hf.co/MaksimPro/Qwen2.5-7B-Instruct-merged1-Q4_K_M-GGUF:latest"
)
MAX_PROMPT_LENGTH = 500   # characters; stops people pasting huge text
TIMEOUT_SECONDS = 180     # local models can be slow, so give them time

# The prompt template lives on the server, not in the browser.
# The user only types the idea; the server decides how to ask the LLM.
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

# static_url_path="" means files in /static are served from the site root,
# so static/index.html is available at http://localhost:5000/index.html
app = Flask(__name__, static_folder="static", static_url_path="")


@app.get("/")
def home():
    """Send the main web page to the browser."""
    return app.send_static_file("index.html")


@app.post("/story")
def create_story():
    """Receive a prompt, ask the LLM for a story, return it as JSON."""

    # 1. Read and validate the input from the browser.
    data = request.get_json(silent=True) or {}
    prompt = str(data.get("prompt", "")).strip()

    if not prompt:
        return jsonify(error="Please enter a prompt first."), 400
    if len(prompt) > MAX_PROMPT_LENGTH:
        return jsonify(error=f"Prompt is too long (max {MAX_PROMPT_LENGTH} characters)."), 400

    # 2. Send the request to Ollama.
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
            },
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.exceptions.ConnectionError:
        return jsonify(error="Cannot reach the LLM. Is Ollama running?"), 503
    except requests.exceptions.Timeout:
        return jsonify(error="The LLM took too long to answer. Please try again."), 504
    except requests.exceptions.HTTPError:
        # Keep Ollama's raw error in the server log; show the user a calm message.
        app.logger.error("Ollama error %s: %s", response.status_code, response.text[:500])
        return jsonify(error="The story model ran into a problem. Please try again in a moment."), 502

    # 3. Ollama puts the model's answer (a JSON string) in its "response" field.
    #    Parse that string into a title and a story.
    try:
        result = json.loads(response.json()["response"])
        title = str(result["title"]).strip()
        story = str(result["story"]).strip()
    except (ValueError, KeyError, TypeError):
        app.logger.error("Unexpected answer from Ollama: %s", response.text[:500])
        return jsonify(error="The story came back in an unexpected shape. Please try again."), 502

    if not story:
        return jsonify(error="The LLM returned an empty story. Please try again."), 502

    # 4. Send the title and story to the browser.
    return jsonify(title=title or "Untitled", story=story)


@app.get("/health")
def health():
    """Check that Ollama is running and the story model is installed."""
    try:
        response = requests.get(OLLAMA_TAGS_URL, timeout=5)
        response.raise_for_status()
    except requests.exceptions.RequestException:
        return jsonify(ok=False, error="The story model isn't running. Start Ollama, then refresh this page."), 503

    installed = [model["name"] for model in response.json().get("models", [])]
    # Ollama adds ":latest" when a model has no version tag, so accept both forms.
    if MODEL_NAME not in installed and f"{MODEL_NAME}:latest" not in installed:
        return jsonify(ok=False, error=f"The model {MODEL_NAME} isn't installed. Run: ollama pull {MODEL_NAME}"), 503

    return jsonify(ok=True, model=MODEL_NAME)


@app.errorhandler(Exception)
def handle_unexpected_error(error):
    """If anything crashes, still answer with JSON instead of an HTML error page."""
    if isinstance(error, HTTPException):
        return error  # normal HTTP errors (like 404 Not Found) keep their usual response
    app.logger.exception("Unexpected error")
    return jsonify(error="Something went wrong on the server. Please try again."), 500


if __name__ == "__main__":
    # debug=True reloads the server when you edit this file. Turn it off for real use.
    app.run(host="127.0.0.1", port=5000, debug=True)
