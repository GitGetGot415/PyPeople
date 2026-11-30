"""Offline failure controls and dismissal observations for manual inspection."""

import json
from pathlib import Path

import pygame

from conversation_cases import make_world, dialogue_turns
from review_player_conversations import make_app, arrange, call, frame, save
from persistence.snapshots import restore_simulation
from ui.widgets.button import Button


def capture(app, output, label):
    buttons = []
    original = Button.draw

    def draw(button, *args, **kwargs):
        buttons.append(dict(label=button.label, enabled=kwargs.get("enabled", True)))
        return original(button, *args, **kwargs)

    Button.draw = draw
    try:
        app.game.draw(app)
    finally:
        Button.draw = original
    pygame.image.save(app.window, str(output / f"{label}.png"))
    record = app.game.dialogue.record
    row = dict(buttons=buttons, requests=len(app.player_requests),
        status=record.status if record else None, error=record.error if record else None,
        transcript=record.transcript if record else [],
        failed_turns=record.failed_turns if record else [],
        notice=app.game.dialogue.status)
    app.game.handle_event(app, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
    row["dismissed"] = dict(open=app.game.dialogue.open,
        interaction=app.simulation.player_interaction, requests=len(app.player_requests))
    return row


def observations(output):
    rows = {}
    for kind in ("resident", "snake"):
        for draft in (False, True):
            app = make_app()
            world = make_world()
            app._activate_simulation(world)
            first = world.snake if kind == "snake" else world.npcs[0]
            meeting = world.start_conversation(first, world.npcs[1], "A conversation that cannot complete")
            meeting.arrived = True
            meeting.fail_dialogue("Constructed provider interruption.",
                failed_turns=dialogue_turns(["Would you like to talk about the tree?"]) if draft else ())
            app.game.dialogue.show(first, meeting)
            label = kind + ("_draft" if draft else "_failure")
            rows[label] = capture(app, output, label)
            rows[label]["active"] = meeting.active
            app.requests.cancel_all()
    for kind in ("player_failure", "player_cancelled", "saved_interruption"):
        app = make_app()
        world, npc = arrange(app)
        request = call(app, npc)
        if kind == "saved_interruption":
            app._activate_simulation(restore_simulation(save(world)))
        elif kind == "player_cancelled":
            app.conversations.cancel_request(request.id, "Constructed player cancellation.")
        else:
            app.conversations.accept_result(request.id, None, "Constructed provider interruption.",
                [], [], session_id=app.session_id)
        for _ in range(3):
            frame(app, .1)
        rows[kind] = capture(app, output, kind)
        app.requests.cancel_all()
    return rows


if __name__ == "__main__":
    pygame.display.init()
    pygame.font.init()
    output = Path(__file__).parent / "artifacts" / "failed_conversations"
    output.mkdir(parents=True, exist_ok=True)
    (output / "observations.json").write_text(json.dumps(observations(output), indent=2), encoding="utf-8")
    print(output / "observations.json")
    pygame.quit()
