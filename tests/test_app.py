"""
Tests for app.py (the web layer).

These replace llm.py's functions with fakes, so they only test what app.py
is responsible for: checking input, turning LLM errors into the right HTTP
status codes, and always answering with JSON.
"""

import json

import pytest

import app as app_module
import llm


@pytest.fixture
def client():
    """A test browser that sends requests to the app without starting a server."""
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def raise_error(error):
    """Build a fake function that raises `error` when called."""

    def fake(*args):
        raise error

    return fake


# ---------------------------------------------------------------------------
# The page itself
# ---------------------------------------------------------------------------
def test_home_page_is_served(client):
    response = client.get("/")

    assert response.status_code == 200
    assert b"Prompt Stories" in response.data


def test_unknown_page_is_a_normal_404(client):
    assert client.get("/does-not-exist").status_code == 404


# ---------------------------------------------------------------------------
# POST /story: checking the input
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("body", [{"prompt": ""}, {"prompt": "   "}, {}, None])
def test_empty_prompt_is_rejected(client, body):
    response = client.post("/story", json=body)

    assert response.status_code == 400
    assert "error" in response.get_json()


def test_too_long_prompt_is_rejected(client):
    too_long = "x" * (app_module.MAX_PROMPT_LENGTH + 1)

    response = client.post("/story", json={"prompt": too_long})

    assert response.status_code == 400


def test_llm_is_not_called_for_bad_input(client, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "generate_story", lambda prompt: calls.append(prompt))

    client.post("/story", json={"prompt": ""})

    assert calls == []


# ---------------------------------------------------------------------------
# POST /story: results and errors
# ---------------------------------------------------------------------------
def test_story_is_returned(client, monkeypatch):
    received = []

    def fake_generate_story(prompt):
        received.append(prompt)
        return {"title": "A Title", "story": "Once upon a time."}

    monkeypatch.setattr(llm, "generate_story", fake_generate_story)

    response = client.post("/story", json={"prompt": "  a cat  "})

    assert response.status_code == 200
    assert response.get_json() == {"title": "A Title", "story": "Once upon a time."}
    assert received == ["a cat"]  # the prompt was trimmed before reaching the LLM


@pytest.mark.parametrize(
    "error, expected_status",
    [
        (llm.LLMUnavailable("Ollama is off"), 503),
        (llm.LLMTimeout("Too slow"), 504),
        (llm.LLMBadAnswer("Bad answer"), 502),
    ],
)
def test_llm_errors_get_the_right_status(client, monkeypatch, error, expected_status):
    monkeypatch.setattr(llm, "generate_story", raise_error(error))

    response = client.post("/story", json={"prompt": "a cat"})

    assert response.status_code == expected_status
    assert response.get_json() == {"error": str(error)}


def test_unexpected_crash_still_returns_json(client, monkeypatch):
    monkeypatch.setattr(llm, "generate_story", raise_error(RuntimeError("secret internal detail")))

    response = client.post("/story", json={"prompt": "a cat"})

    assert response.status_code == 500
    assert response.is_json
    assert "secret internal detail" not in response.get_json()["error"]  # details stay in the log


# ---------------------------------------------------------------------------
# POST /story/stream
# ---------------------------------------------------------------------------
def read_messages(response):
    """Turn a streamed reply (one JSON object per line) into a list of messages."""
    return [json.loads(line) for line in response.get_data(as_text=True).splitlines()]


def fake_stream(prompt, title):
    yield "Once"
    yield " upon a time."


def test_stream_sends_title_then_text_then_done(client, monkeypatch):
    monkeypatch.setattr(llm, "generate_title", lambda prompt: "The Cat")
    monkeypatch.setattr(llm, "stream_story", fake_stream)

    response = client.post("/story/stream", json={"prompt": "a cat"})

    assert response.status_code == 200
    assert response.mimetype == "application/x-ndjson"
    assert read_messages(response) == [
        {"type": "title", "title": "The Cat"},
        {"type": "text", "text": "Once"},
        {"type": "text", "text": " upon a time."},
        {"type": "done"},
    ]


def test_stream_rejects_empty_prompt(client):
    response = client.post("/story/stream", json={"prompt": " "})

    assert response.status_code == 400
    assert "error" in response.get_json()


def test_stream_gives_a_normal_error_if_the_llm_is_down_before_starting(client, monkeypatch):
    monkeypatch.setattr(llm, "generate_title", raise_error(llm.LLMUnavailable("Start Ollama")))

    response = client.post("/story/stream", json={"prompt": "a cat"})

    assert response.status_code == 503
    assert response.get_json() == {"error": "Start Ollama"}


def test_stream_sends_an_error_message_if_the_llm_fails_midway(client, monkeypatch):
    def failing_stream(prompt, title):
        yield "Once"
        raise llm.LLMBadAnswer("The story model stopped unexpectedly.")

    monkeypatch.setattr(llm, "generate_title", lambda prompt: "T")
    monkeypatch.setattr(llm, "stream_story", failing_stream)

    messages = read_messages(client.post("/story/stream", json={"prompt": "a cat"}))

    assert messages[-1] == {"type": "error", "error": "The story model stopped unexpectedly."}
    assert {"type": "done"} not in messages


def test_stream_hides_details_of_unexpected_crashes(client, monkeypatch):
    def crashing_stream(prompt, title):
        yield "Once"
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(llm, "generate_title", lambda prompt: "T")
    monkeypatch.setattr(llm, "stream_story", crashing_stream)

    messages = read_messages(client.post("/story/stream", json={"prompt": "a cat"}))

    assert messages[-1]["type"] == "error"
    assert "secret internal detail" not in messages[-1]["error"]


# ---------------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------------
def test_health_ok(client, monkeypatch):
    monkeypatch.setattr(llm, "check_ready", lambda: None)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "model": llm.MODEL_NAME}


@pytest.mark.parametrize(
    "error",
    [llm.LLMUnavailable("Start Ollama"), llm.ModelNotInstalled("Run: ollama pull x")],
)
def test_health_not_ready(client, monkeypatch, error):
    monkeypatch.setattr(llm, "check_ready", raise_error(error))

    response = client.get("/health")

    assert response.status_code == 503
    assert response.get_json() == {"ok": False, "error": str(error)}
