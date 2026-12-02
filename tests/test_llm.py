"""
Tests for llm.py (the LLM adapter).

These never talk to a real Ollama. Each test swaps requests.post or
requests.get for a fake that returns exactly the reply we want to test,
so the tests are fast and give the same result every time.
"""

import json
import logging
from unittest.mock import Mock

import pytest
import requests

import llm


# ---------------------------------------------------------------------------
# Helpers that build fake Ollama replies
# ---------------------------------------------------------------------------
def fake_reply(body, status=200):
    """Build a fake HTTP reply that looks like one from Ollama."""
    reply = Mock(status_code=status, text=json.dumps(body))
    reply.json.return_value = body
    if status >= 400:
        reply.raise_for_status.side_effect = requests.exceptions.HTTPError(str(status))
    return reply


def story_reply(title="A Title", story="Once upon a time."):
    """A successful reply: the model's JSON answer sits inside Ollama's "response" field."""
    return fake_reply({"response": json.dumps({"title": title, "story": story}), "eval_count": 42})


def use_fake_post(monkeypatch, reply=None, error=None):
    """Make requests.post return `reply` (or raise `error`). Returns a list of the calls made."""
    calls = []

    def fake_post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        if error:
            raise error
        return reply

    monkeypatch.setattr(llm.requests, "post", fake_post)
    return calls


def use_fake_get(monkeypatch, reply=None, error=None):
    """Make requests.get return `reply` (or raise `error`)."""

    def fake_get(url, **kwargs):
        if error:
            raise error
        return reply

    monkeypatch.setattr(llm.requests, "get", fake_get)


# ---------------------------------------------------------------------------
# generate_story
# ---------------------------------------------------------------------------
def test_returns_title_and_story(monkeypatch):
    use_fake_post(monkeypatch, story_reply("  The Night Light ", "Unit 7 was scared.\n\nThen..."))

    result = llm.generate_story("a robot")

    assert result == {"title": "The Night Light", "story": "Unit 7 was scared.\n\nThen..."}


def test_sends_prompt_model_and_schema_to_ollama(monkeypatch):
    calls = use_fake_post(monkeypatch, story_reply())

    llm.generate_story("a robot afraid of the dark")

    sent = calls[0]["json"]
    assert calls[0]["url"] == llm.OLLAMA_GENERATE_URL
    assert sent["model"] == llm.MODEL_NAME
    assert "a robot afraid of the dark" in sent["prompt"]
    assert sent["format"] == llm.STORY_SCHEMA
    assert sent["stream"] is False
    assert sent["keep_alive"] == llm.KEEP_ALIVE


def test_logs_time_and_token_count(monkeypatch, caplog):
    use_fake_post(monkeypatch, story_reply())

    with caplog.at_level(logging.INFO, logger="llm"):
        llm.generate_story("x")

    assert "Story written in" in caplog.text
    assert "42 tokens" in caplog.text


def test_blank_title_becomes_untitled(monkeypatch):
    use_fake_post(monkeypatch, story_reply(title="   "))

    assert llm.generate_story("x")["title"] == "Untitled"


@pytest.mark.parametrize(
    "network_error, expected_error",
    [
        (requests.exceptions.ConnectionError(), llm.LLMUnavailable),
        (requests.exceptions.Timeout(), llm.LLMTimeout),
    ],
)
def test_network_problems_become_llm_errors(monkeypatch, network_error, expected_error):
    use_fake_post(monkeypatch, error=network_error)

    with pytest.raises(expected_error):
        llm.generate_story("x")


def test_ollama_error_is_a_bad_answer_without_raw_details(monkeypatch):
    use_fake_post(monkeypatch, fake_reply({"error": "model not found"}, status=404))

    with pytest.raises(llm.LLMBadAnswer) as caught:
        llm.generate_story("x")

    # Ollama's raw error goes to the log, never into the message for the user.
    assert "model not found" not in str(caught.value)


@pytest.mark.parametrize(
    "model_answer",
    [
        "plain text, not JSON",
        json.dumps({"story": "has no title field"}),
        json.dumps(["a", "list", "instead", "of", "an", "object"]),
    ],
)
def test_answer_in_the_wrong_shape_is_a_bad_answer(monkeypatch, model_answer):
    use_fake_post(monkeypatch, fake_reply({"response": model_answer}))

    with pytest.raises(llm.LLMBadAnswer):
        llm.generate_story("x")


def test_empty_story_is_a_bad_answer(monkeypatch):
    use_fake_post(monkeypatch, story_reply(story="   "))

    with pytest.raises(llm.LLMBadAnswer):
        llm.generate_story("x")


# ---------------------------------------------------------------------------
# generate_title
# ---------------------------------------------------------------------------
def test_title_is_returned_and_schema_is_sent(monkeypatch):
    calls = use_fake_post(monkeypatch, fake_reply({"response": json.dumps({"title": " Moonlit Letters "})}))

    title = llm.generate_title("a letter that arrives 100 years late")

    assert title == "Moonlit Letters"
    sent = calls[0]["json"]
    assert "a letter that arrives 100 years late" in sent["prompt"]
    assert sent["format"] == llm.TITLE_SCHEMA
    assert sent["keep_alive"] == llm.KEEP_ALIVE


def test_title_in_the_wrong_shape_falls_back_to_untitled(monkeypatch):
    use_fake_post(monkeypatch, fake_reply({"response": "not JSON"}))

    assert llm.generate_title("x") == "Untitled"  # a bad title must not stop the story


def test_title_when_ollama_is_off(monkeypatch):
    use_fake_post(monkeypatch, error=requests.exceptions.ConnectionError())

    with pytest.raises(llm.LLMUnavailable):
        llm.generate_title("x")


# ---------------------------------------------------------------------------
# stream_story
# ---------------------------------------------------------------------------
def stream_reply(*pieces, error=None):
    """A fake streaming reply: one JSON line per piece, then a "done" line (or an error line)."""
    lines = [json.dumps({"response": piece, "done": False}).encode() for piece in pieces]
    if error:
        lines.append(json.dumps({"error": error}).encode())
    else:
        lines.append(json.dumps({"response": "", "done": True, "eval_count": 7}).encode())
    reply = Mock(status_code=200)
    reply.iter_lines.return_value = lines
    return reply


def test_stream_yields_the_story_piece_by_piece(monkeypatch):
    use_fake_post(monkeypatch, stream_reply("Once", " upon", " a time."))

    pieces = list(llm.stream_story("a cat", "The Cat"))

    assert pieces == ["Once", " upon", " a time."]


def test_stream_asks_ollama_to_stream_with_the_title(monkeypatch):
    calls = use_fake_post(monkeypatch, stream_reply("Once"))

    list(llm.stream_story("a cat", "The Cat Who Knew"))

    assert calls[0]["stream"] is True               # requests reads the reply bit by bit
    sent = calls[0]["json"]
    assert sent["stream"] is True                   # Ollama sends the reply bit by bit
    assert "The Cat Who Knew" in sent["prompt"]
    assert "a cat" in sent["prompt"]
    assert sent["keep_alive"] == llm.KEEP_ALIVE


def test_stream_error_from_ollama_is_a_bad_answer(monkeypatch):
    use_fake_post(monkeypatch, stream_reply("Once", error="out of memory"))

    with pytest.raises(llm.LLMBadAnswer) as caught:
        list(llm.stream_story("x", "T"))

    assert "out of memory" not in str(caught.value)


def test_stream_when_ollama_is_off(monkeypatch):
    use_fake_post(monkeypatch, error=requests.exceptions.ConnectionError())

    with pytest.raises(llm.LLMUnavailable):
        list(llm.stream_story("x", "T"))


def test_stream_connection_lost_midway(monkeypatch):
    reply = stream_reply()
    reply.iter_lines.side_effect = requests.exceptions.ChunkedEncodingError()
    use_fake_post(monkeypatch, reply)

    with pytest.raises(llm.LLMUnavailable):
        list(llm.stream_story("x", "T"))


def test_stopping_the_stream_closes_the_connection_to_ollama(monkeypatch, caplog):
    reply = stream_reply("Once", " upon", " a time.")
    use_fake_post(monkeypatch, reply)

    story = llm.stream_story("x", "T")
    with caplog.at_level(logging.INFO, logger="llm"):
        next(story)       # read the first piece...
        story.close()     # ...then stop, like when the user presses Stop

    reply.close.assert_called_once()
    assert "stopped early" in caplog.text


# ---------------------------------------------------------------------------
# warm_up
# ---------------------------------------------------------------------------
def test_warm_up_loads_the_model_without_a_prompt(monkeypatch):
    calls = use_fake_post(monkeypatch, fake_reply({"done": True}))

    llm.warm_up()

    assert calls[0]["json"] == {"model": llm.MODEL_NAME, "keep_alive": llm.KEEP_ALIVE}


def test_warm_up_never_raises_when_ollama_is_off(monkeypatch):
    use_fake_post(monkeypatch, error=requests.exceptions.ConnectionError())

    llm.warm_up()  # no exception: the health check reports the problem instead


# ---------------------------------------------------------------------------
# check_ready
# ---------------------------------------------------------------------------
def test_ready_when_model_is_installed(monkeypatch):
    use_fake_get(monkeypatch, fake_reply({"models": [{"name": llm.MODEL_NAME}]}))

    llm.check_ready()  # no error means ready


def test_model_name_without_tag_matches_latest(monkeypatch):
    monkeypatch.setattr(llm, "MODEL_NAME", "llama3.2")
    use_fake_get(monkeypatch, fake_reply({"models": [{"name": "llama3.2:latest"}]}))

    llm.check_ready()


def test_missing_model_is_reported(monkeypatch):
    monkeypatch.setattr(llm, "MODEL_NAME", "llama3.2")
    use_fake_get(monkeypatch, fake_reply({"models": [{"name": "qwen2.5:latest"}]}))

    with pytest.raises(llm.ModelNotInstalled):
        llm.check_ready()


def test_ollama_not_running_is_reported(monkeypatch):
    use_fake_get(monkeypatch, error=requests.exceptions.ConnectionError())

    with pytest.raises(llm.LLMUnavailable):
        llm.check_ready()
