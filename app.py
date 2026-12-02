"""
Prompt Stories - web layer.

This file has four jobs:
  1. Serve the web page (the files inside the "static" folder).
  2. POST /story/stream: send the title, then the story piece by piece as the
     LLM writes it. This is what the web page uses.
  3. POST /story: send the whole story at once, as one JSON reply. Simpler to
     call from tools like curl, and handy for testing.
  4. GET /health: tell the page whether the LLM is ready.

This file never talks to Ollama directly. Everything about the LLM lives in
llm.py, so the LLM can be swapped without changing anything here.

Flow of one streamed story:
  Browser --(POST /story/stream {prompt})--> app.py --generate_title()--> llm.py --> Ollama
  Browser <--{"type": "title", ...}--------- app.py
  Browser <--{"type": "text", ...} x many--- app.py <--stream_story()---- llm.py <-- Ollama
  Browser <--{"type": "done"}--------------- app.py
"""

import json
import logging
import os
import threading

from flask import Flask, Response, jsonify, request, stream_with_context
from werkzeug.exceptions import HTTPException

import llm

MAX_PROMPT_LENGTH = 500   # characters; stops people pasting huge text

# static_url_path="" means files in /static are served from the site root,
# so static/index.html is available at http://localhost:5000/index.html
app = Flask(__name__, static_folder="static", static_url_path="")


# ---------------------------------------------------------------------------
# Helpers shared by both story endpoints
# ---------------------------------------------------------------------------
def read_prompt():
    """Read and check the prompt. Returns (prompt, None) if it is fine, or (None, error reply)."""
    data = request.get_json(silent=True) or {}
    prompt = str(data.get("prompt", "")).strip()

    if not prompt:
        return None, (jsonify(error="Please enter a prompt first."), 400)
    if len(prompt) > MAX_PROMPT_LENGTH:
        return None, (jsonify(error=f"Prompt is too long (max {MAX_PROMPT_LENGTH} characters)."), 400)
    return prompt, None


def llm_error_response(error):
    """Turn an LLM error into a JSON reply with a fitting HTTP status code.
    The messages come from llm.py and are safe to show to the user."""
    if isinstance(error, llm.LLMUnavailable):
        status = 503   # Service Unavailable: Ollama isn't running
    elif isinstance(error, llm.LLMTimeout):
        status = 504   # Gateway Timeout: Ollama took too long
    else:
        status = 502   # Bad Gateway: Ollama gave a bad answer
    return jsonify(error=str(error)), status


def to_line(message):
    """Turn one streamed message into a line of JSON text."""
    return json.dumps(message) + "\n"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/")
def home():
    """Send the main web page to the browser."""
    return app.send_static_file("index.html")


@app.post("/story/stream")
def stream_story():
    """Send the title first, then the story piece by piece as the LLM writes it."""

    # 1. Check the input.
    prompt, problem = read_prompt()
    if problem:
        return problem

    # 2. Ask for the title first. If Ollama is down, this fails here, before
    #    streaming starts, so the browser gets a normal JSON error and status code.
    try:
        title = llm.generate_title(prompt)
    except llm.LLMError as error:
        return llm_error_response(error)

    # 3. Stream the story. Each message is one line of JSON (called "NDJSON"):
    #      {"type": "title", "title": "..."}
    #      {"type": "text",  "text": "..."}       (many of these)
    #      {"type": "done"}   or   {"type": "error", "error": "..."}
    #    Once streaming has started, the status code (200) has already been sent,
    #    so any problem from here on is sent as an "error" message instead.
    def messages():
        yield to_line({"type": "title", "title": title})

        story = llm.stream_story(prompt, title)
        try:
            for text in story:
                yield to_line({"type": "text", "text": text})
        except llm.LLMError as error:
            yield to_line({"type": "error", "error": str(error)})
            return
        except Exception:
            app.logger.exception("Unexpected error while streaming")
            yield to_line({"type": "error", "error": "Something went wrong on the server. Please try again."})
            return
        finally:
            story.close()   # if the browser went away, this stops the LLM too

        yield to_line({"type": "done"})

    return Response(stream_with_context(messages()), mimetype="application/x-ndjson")


@app.post("/story")
def create_story():
    """Receive a prompt, ask the LLM for the whole story, return it as one JSON reply."""
    prompt, problem = read_prompt()
    if problem:
        return problem

    try:
        result = llm.generate_story(prompt)
    except llm.LLMError as error:
        return llm_error_response(error)

    return jsonify(title=result["title"], story=result["story"])


@app.get("/health")
def health():
    """Tell the page whether the LLM is ready to write stories."""
    try:
        llm.check_ready()
    except llm.LLMError as error:
        return jsonify(ok=False, error=str(error)), 503
    return jsonify(ok=True, model=llm.MODEL_NAME)


@app.errorhandler(Exception)
def handle_unexpected_error(error):
    """If anything crashes, still answer with JSON instead of an HTML error page."""
    if isinstance(error, HTTPException):
        return error  # normal HTTP errors (like 404 Not Found) keep their usual response
    app.logger.exception("Unexpected error")
    return jsonify(error="Something went wrong on the server. Please try again."), 500


if __name__ == "__main__":
    # Show INFO messages (like "Story written in 41.2s") in the terminal.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    # Load the model in the background while the server starts,
    # so the first visitor doesn't have to wait for it.
    threading.Thread(target=llm.warm_up, daemon=True).start()

    # Debug mode reloads the server when you edit code, but its error page can
    # run code, so it is off unless you turn it on:  $env:FLASK_DEBUG = "1"
    debug = os.environ.get("FLASK_DEBUG") == "1"
    app.run(host="127.0.0.1", port=5000, debug=debug)
