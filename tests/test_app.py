"""
Tests for app.py (the web layer).

These replace llm.py's functions with fakes, so they only test what app.py
is responsible for: checking input, turning LLM errors into the right HTTP
status codes, and always answering with JSON.
"""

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
