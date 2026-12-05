"""Offline provider-boundary conversation observations for manual inspection.

Uses constructed review replies, never a real API key or an online service.
"""

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from conversation_cases import resident_case
from dialogue import context as dialogue_context
from dialogue.models import ResidentTurnResponse
from ai import generation
from ai.debug import RequestCancelled, RequestControl, capture_output, RequestLog
from ai.online import OnlineConfig, load_profiles

import httpx


OUTPUT = Path(__file__).parent / "artifacts" / "online_dialogue"


def observations():
    _, _, snapshot = resident_case()
    state = dialogue_context.resident_turn_snapshot(snapshot, generation._resident_draft())
    prepared = generation.prepare_request("", state)
    reply = ResidentTurnResponse(parts=[dict(text="The garden is quiet today. Would you like some company?")])
    raw = reply.model_dump_json()
    profiles = load_profiles(None)
    profiles["custom"] = OnlineConfig("custom", "review-model", "https://review.invalid/v1")
    rows = {"request_kind": state["request_kind"], "speaker": state["speaker"]["name"],
            "listener": state["listener"]["name"], "response_schema": prepared.response_schema}

    def compatible(label, config, *, log_stream=False, status=200, finish="stop", malformed=False, cancel=False):
        calls = []
        control = RequestControl()

        @contextmanager
        def stream(method, url, **kwargs):
            payload = kwargs["json"]
            calls.append(dict(method=method, url=url, model=payload["model"],
                              role_order=[m["role"] for m in payload["messages"]],
                              response_format=payload["response_format"], stream=payload["stream"]))
            if malformed:
                body = b"data: not-json\n\n"
            else:
                events = [dict(choices=[dict(delta=dict(content=raw[:35]), finish_reason=None)]),
                          dict(choices=[dict(delta=dict(content=raw[35:]), finish_reason=finish)])]
                body = (": keepalive\n\n" + "".join("data: " + json.dumps(e) + "\n\n"
                                                  for e in events) + "data: [DONE]\n\n").encode()
            response = httpx.Response(status, content=body, request=httpx.Request(method, url))
            try:
                if cancel:
                    control.cancel()
                yield response
            finally:
                response.close()

        log = RequestLog(OUTPUT, provider=config.provider, model=config.model) if log_stream else None
        with patch("ai.transport.httpx.stream", stream), capture_output(log, control):
            try:
                result = generation._provider_request("online", "review-key", "", state, "unused",
                                                      online_config=config)
                rows[label] = dict(result=result.model_dump(), calls=calls)
            except (Exception, RequestCancelled) as exc:
                rows[label] = dict(diagnostic=type(exc).__name__, detail=str(exc), calls=calls,
                                   cancelled=control.cancelled.is_set())

    compatible("openai_reply", profiles["openai"])
    compatible("custom_stream", profiles["custom"], log_stream=True)
    compatible("invalid_key", profiles["openai"], status=401)
    compatible("quota_limit", profiles["custom"], status=429)
    compatible("incomplete_dialogue", profiles["custom"], log_stream=True, finish="length")
    compatible("malformed_stream", profiles["custom"], log_stream=True, malformed=True)
    compatible("cancelled_dialogue", profiles["custom"], log_stream=True, cancel=True)

    from google.genai import types

    gemini_calls = []

    @contextmanager
    def gemini_client(**kwargs):
        def generate(**request):
            gemini_calls.append(dict(model=request["model"], contents_type=type(request["contents"]).__name__))
            part = SimpleNamespace(text=raw, thought=False)
            candidate = SimpleNamespace(finish_reason=types.FinishReason.STOP,
                                        content=SimpleNamespace(parts=[part]))
            yield SimpleNamespace(prompt_feedback=None, candidates=[candidate])
        yield SimpleNamespace(models=SimpleNamespace(generate_content_stream=generate), close=lambda: None)

    with patch("google.genai.Client", gemini_client):
        try:
            config = OnlineConfig(model="selected-gemini-model")
            result = generation._provider_request("online", "review-key", "", state, "unused", online_config=config)
            rows["gemini_selected_model"] = dict(result=result.model_dump(), calls=gemini_calls)
        except Exception as exc:
            rows["gemini_selected_model"] = dict(diagnostic=type(exc).__name__, detail=str(exc), calls=gemini_calls)
    return rows


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    output = OUTPUT / "observations.json"
    output.write_text(json.dumps(observations(), indent=2), encoding="utf-8")
    print(output)
