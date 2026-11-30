"""Observe conversation movement after removing the persistent stop command."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

import pygame

from review_player_conversations import make_app, arrive, save
from dialogue.models import ActionResponse, PlayerIntent
from simulation.actions import PendingAction
from persistence.models import PendingActionState
from persistence.snapshots import restore_simulation
from ai import generation as llm


def observations(live_model=None):
    rows = dict(provider=live_model or "none",
        intent_actions=PlayerIntent.model_json_schema()["properties"]["action"]["enum"],
        reply_actions=ActionResponse.model_json_schema()["properties"]["action"]["enum"],
        queued_actions=PendingActionState.model_json_schema()["properties"]["action"]["enum"])
    rows["conversations"] = []
    for message in ("i dont hold em i FOLD em", "Please stop moving.", "Can you stay here?"):
        app = make_app()
        app.setup.set_count(1)
        app.start_game()
        world = app.simulation
        judy = world.npcs[0]
        arrive(app)
        app.conversations.submit(judy, message)
        request = app.conversations.player_request(judy)
        row = dict(message=message)
        response = None
        if live_model:
            print(f"Generating: {message}", flush=True)
            try:
                response = llm.request_response("ollama", "", message, request.snapshot, ollama_model=live_model)
                row["generated_response"] = response.model_dump()
            except (ValueError, llm.RequestError) as exc:
                row["generation_error"] = str(exc)
        if response is None:
            row["speech_source"] = "Constructed review reply."
            response = ActionResponse(action="SAY", reply="It's good to have someone to talk to.", end_conversation=False)
        app.conversations.accept_result(request.id, response, None, [], [], session_id=app.session_id)
        row["while_talking"] = dict(position=(judy.x, judy.y), behavior=judy.behavior.value,
            owner=judy.owner, player_interaction=world.player_interaction.stage if world.player_interaction else None)
        row["saved_while_talking"] = restore_simulation(save(world)).npcs[0].owner
        app.game.close_dialogue()
        for _ in range(100):
            app.update(.1)
        restored = restore_simulation(save(world))
        row["after_ending"] = dict(position=(judy.x, judy.y), location=judy.location,
            behavior=judy.behavior.value, owner=judy.owner, restored_owner=restored.npcs[0].owner,
            transcript=restored.history[0].transcript)
        rows["conversations"].append(row)
        app.requests.cancel_all()

    rows["removed_command_diagnostics"] = {}
    for label, operation in (
        ("intent", lambda: PlayerIntent(action="STOP", message_type="COMMAND")),
        ("reply", lambda: ActionResponse(action="STOP", reply="I will wait here.")),
        ("queued", lambda: PendingActionState.model_validate(asdict(PendingAction(judy.id, "STOP", judy.command_revision)))),
        ("runtime", lambda: judy.apply_action("STOP", world.tree))):
        try:
            operation()
            rows["removed_command_diagnostics"][label] = None
        except ValueError as exc:
            rows["removed_command_diagnostics"][label] = str(exc)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-model")
    args = parser.parse_args()
    pygame.display.init()
    pygame.font.init()
    rows = observations(args.live_model)
    directory = Path(__file__).resolve().parent / "artifacts" / "player_movement"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ("live.json" if args.live_model else "offline.json")
    path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(path)
    pygame.quit()
