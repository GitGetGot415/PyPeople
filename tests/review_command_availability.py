"""Manual observations of supported command vocabulary and grounded tree replies.

The default records schemas and speech-validator diagnostics without a provider.
Use --live-model to optionally sample fresh verbal interpretations and replies.
"""

import argparse
from copy import deepcopy
import json
from pathlib import Path

import pygame

from review_player_conversations import make_app, arrive, save
from review_player_paging import read_to_reply
from dialogue.models import ActionIntent, ActionResponse
from dialogue.errors import RequestError, InvalidResponseError
from ai.debug import DebugLogs, capture_output
from persistence.snapshots import restore_simulation
from ai import generation as llm


MESSAGES = ("Please do your own thing.", "Please shake the tree.", "Could the tree be broken?")


def conversation():
    app = make_app()
    arrive(app)
    read_to_reply(app)
    return app, app.npcs[0]


def observations():
    app, npc = conversation()
    snapshot = app.conversations.player_snapshot(npc)
    snapshot["request_intent"] = ActionIntent(action="SAY").model_dump()
    prepared = llm.prepare_request("Could the tree be broken?", snapshot)
    row = dict(action_vocabulary=ActionIntent.model_json_schema()["properties"]["action"]["enum"],
               say_instructions=prepared.system_instruction, speech=[])
    for text in ("The apple tree is sturdy, and harvesting briefly shakes its branches.",
                 "I cannot move the tree.", "The apple tree can\u2019t be broken.", "I can move toward the tree.",
                 "I will shake the tree.", "The tree is shaking.", "I can move the tree.",
                 "I can burn the tree.", "I can cut down the tree.",
                 "I will break the living apple tree.", 'You asked, "Can you shake the tree?" I cannot.',
                 "In my former life, I cut down the tree in my yard."):
        entry = dict(speech=text)
        try:
            result = llm.validate_response(ActionResponse(action="SAY", reply=text).model_dump_json(), snapshot)
            entry["response"] = result.model_dump()
        except InvalidResponseError as exc:
            entry["diagnostic"] = str(exc)
        row["speech"].append(entry)
    restored = restore_simulation(save(app.simulation))
    row["saved_tree"] = save(restored).tree.model_dump()
    row["restored_transcript"] = restored.history[0].transcript
    app.requests.cancel_all()
    return row


def live_observations(model, output):
    rows = []
    for message in MESSAGES:
        app, npc = conversation()
        app.sync_conversation_view()
        app.conversations.submit(npc, message)
        request = app.conversations.player_request(npc)
        snapshot = deepcopy(request.snapshot)
        snapshot["_timeout"] = 45
        row = dict(message=message, stages=[])
        log = DebugLogs(output / "live-logs").create(session_id=app.session_id, request_id=request.id, slot=1,
            participants=f"You & {npc.name}", topic="Command availability", provider="ollama", model=model)
        try:
            with capture_output(log):
                response = llm.request_response("ollama", "", message, snapshot, ollama_model=model,
                    progress=lambda stage: (row["stages"].append(stage), print(message, stage, flush=True)))
            row["intent"] = snapshot.get("request_intent")
            row["response"] = response.model_dump()
            app.conversations.accept_result(request.id, response, None, [], [], session_id=app.session_id)
            row["pending_actions"] = [a.action for a in app.simulation.pending_actions]
            row["history"] = request.record.transcript
            row["restored_history"] = restore_simulation(save(app.simulation)).history[-1].transcript
        except (RequestError, ValueError) as exc:
            row["diagnostic"] = str(exc)
        app.requests.cancel_all()
        rows.append(row)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-model", help="Optionally sample a local Ollama model.")
    args = parser.parse_args()
    pygame.display.init()
    pygame.font.init()
    output = Path(__file__).parent / "artifacts" / "command_availability"
    output.mkdir(parents=True, exist_ok=True)
    rows = observations()
    if args.live_model:
        rows["live"] = live_observations(args.live_model, output)
    destination = output / ("live.json" if args.live_model else "observations.json")
    destination.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(destination)
    pygame.quit()
