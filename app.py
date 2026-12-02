"""
Prompt Stories - web layer.

This file has three jobs:
  1. Serve the web page (the files inside the "static" folder).
  2. POST /story: check the user's prompt, ask llm.py for a story, and turn
     the result (or any error) into an HTTP response.
  3. GET /health: tell the page whether the LLM is ready.

This file never talks to Ollama directly. Everything about the LLM lives in
llm.py, so the LLM can be swapped without changing anything here.

Flow of one request:
  Browser --(POST /story {prompt})--> app.py --generate_story(prompt)--> llm.py --> Ollama
  Browser <----({title, story})------ app.py <-----{title, story}------- llm.py <-- Ollama
"""

import logging
import os
import threading

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

import llm

MAX_PROMPT_LENGTH = 500   # characters; stops people pasting huge text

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

    # 2. Ask the LLM. Each kind of LLM problem gets a fitting HTTP status code.
    #    The messages come from llm.py and are safe to show to the user.
    try:
        result = llm.generate_story(prompt)
    except llm.LLMUnavailable as error:
        return jsonify(error=str(error)), 503   # Service Unavailable
    except llm.LLMTimeout as error:
        return jsonify(error=str(error)), 504   # Gateway Timeout
    except llm.LLMError as error:
        return jsonify(error=str(error)), 502   # Bad Gateway: the LLM gave a bad answer

    # 3. Send the title and story to the browser.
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
