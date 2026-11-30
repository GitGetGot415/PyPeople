"""Observe saving after Judy's conversation and the displayed failure reasons."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pygame

from review_player_conversations import make_app, arrive
from dialogue.models import ActionResponse
from simulation.activity import Behavior
from simulation.maps import clamp_point
from simulation.player import start_approach
from persistence.store import SaveStore
from persistence.snapshots import restore_simulation
import application.app as app_module


def observations(output):
    rows = {}
    original_log = app_module.SAVE_ERROR_LOG
    app_module.SAVE_ERROR_LOG = output / "save_error.log"
    try:
        with TemporaryDirectory(prefix="conversation-save-", dir=output) as directory:
            app = make_app()
            app.save_store = SaveStore(directory)
            world = app.simulation
            judy = world.npcs[0]
            arrive(app)
            app.conversations.submit(judy, "How do I get to the garden?")
            request = app.conversations.player_request(judy)
            app.conversations.accept_result(request.id, ActionResponse(action="SAY",
                reply="Use the garden exit on this floor, then cross the bridge to the grass.",
                end_conversation=False), None, [], [], session_id=app.session_id)
            app.game.close_dialogue()
            for label, ticks in (("conversation_ended", 0), ("judy_departing", 35), ("judy_outside", 150)):
                for _ in range(ticks):
                    app.update(.1)
                saved = app.save_current_simulation(name=label)
                row = dict(saved=saved, message=app.game.save_message,
                    player_location=world.player.location, judy_location=judy.location)
                if saved:
                    loaded = app.save_store.load(label)
                    restored = restore_simulation(loaded.state)
                    row["restored_transcript"] = restored.history[0].transcript
                rows[label] = row

            # A constructed missing conversation participant exercises the UI's
            # validation error reporting, without relaxing the save validator.
            record = world.history[0]
            participant = record.participant_ids[-1]
            record.participant_ids[-1] = "missing-conversation-participant"
            rows["invalid_conversation"] = dict(saved=app.save_current_simulation(name="invalid"),
                message=app.save_sim.message,
                diagnostic=app_module.SAVE_ERROR_LOG.read_text(encoding="utf-8"))
            record.participant_ids[-1] = participant

            class UnwritableStore(SaveStore):
                def save(self, *args, **kwargs):
                    raise PermissionError(13, "Constructed permission denial")

            app.save_store = UnwritableStore(directory)
            rows["unwritable_destination"] = dict(saved=app.save_current_simulation(name="unwritable"),
                message=app.save_sim.message,
                diagnostic=app_module.SAVE_ERROR_LOG.read_text(encoding="utf-8"))
            app.requests.cancel_all()

            app = make_app()
            app.setup.set_count(1)
            app.start_game()
            app.save_store = SaveStore(directory)
            world = app.simulation
            judy = world.npcs[0]
            arrive(app)
            app.game.close_dialogue()
            judy.location = "garden"
            judy.x, judy.y = 480, 430
            judy.begin_activity(Behavior.WANDER, world, reason="Walking after talking to the player")
            judy.destination = clamp_point("garden", (480, 500))

            for label in ("lower_garden_destination", "lower_garden_position", "suspended_walk", "resumed_walk", "snake_lower_garden"):
                if label == "lower_garden_position":
                    judy.y = 500
                elif label == "suspended_walk":
                    world.player.location = "garden"
                    world.player.x, world.player.y = 380, 500
                    start_approach(world, judy)
                    arrive(app)
                elif label == "resumed_walk":
                    app.game.close_dialogue()
                elif label == "snake_lower_garden":
                    world.snake.x, world.snake.y = 650, 500
                    world.snake.destination = (650, 510)
                saved = app.save_current_simulation(name=label)
                row = dict(saved=saved, message=app.save_sim.message, position=(judy.x, judy.y),
                    destination=judy.destination, player_location=world.player.location)
                if saved:
                    restored = restore_simulation(app.save_store.load(label).state)
                    row["restored_destination"] = restored.npcs[0].destination
                    row["suspended_destination"] = (restored.player_interaction.saved_state.destination
                        if restored.player_interaction else None)
                    row["restored_snake_position"] = (restored.snake.x, restored.snake.y)
                rows[label] = row

            judy.destination = (480, 540)
            saved = app.save_current_simulation(name="outside_map")
            rows["outside_garden_destination"] = dict(saved=saved,
                message=app.save_sim.message,
                diagnostic="" if saved else app_module.SAVE_ERROR_LOG.read_text(encoding="utf-8"))
            app.save_sim.draw(app)
            pygame.image.save(app.window, output / "save_failure.png")
            app.requests.cancel_all()
    finally:
        app_module.SAVE_ERROR_LOG = original_log
    return rows


if __name__ == "__main__":
    pygame.display.init()
    pygame.font.init()
    output = Path(__file__).resolve().parent / "artifacts" / "conversation_save"
    output.mkdir(parents=True, exist_ok=True)
    rows = observations(output)
    (output / "observations.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(json.dumps({key: {field: value for field, value in row.items() if field != "diagnostic"}
                      for key, row in rows.items()}, indent=2))
    pygame.quit()
