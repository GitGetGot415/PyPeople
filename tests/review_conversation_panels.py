"""Offline conversation panel observations and screenshots for manual inspection."""

import json
import os
from pathlib import Path

from review_paths import configure_imports

configure_imports()

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from dialogue.models import ActionResponse
from dialogue.history import voice_rewrite_errors
from simulation.player import start_approach
from review_player_conversations import make_app, arrange, arrive
from review_player_paging import read_to_reply


def click(button):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=button.rect.center)


def observations(output):
    app = make_app()
    world, npc = arrange(app)
    start_approach(world, npc)
    arrive(app)
    app.conversations.submit(npc, "How are you finding the garden?")
    request = app.conversations.player_request(npc)
    app.conversations.accept_result(request.id, ActionResponse(action="SAY",
        reply="I appreciate the company in the garden.", end_conversation=False),
        None, [], [[f"I am {world.snake.name}."]], session_id=app.session_id)
    app.present_conversation_events()
    read_to_reply(app)
    rows = dict(transcript=request.record.transcript,
                rewrite_diagnostics=voice_rewrite_errors(request.record))

    def stats(label):
        app.stats.draw(app)
        pygame.image.save(app.window, output / f"{label}.png")
        return [text for text, *_ in app.stats.details.lines(app)]

    try:
        app.game.actions.menu = "actions"
        app.game.draw(app)
        pygame.image.save(app.window, output / "conversation_actions.png")
        rows["available_actions"] = app.game.actions.available(app)
        _, buttons = app.game.actions.layout(app)
        request_button = next(button for button, value, *_ in buttons if value == "request")
        app.game.handle_event(app, click(request_button))
        app.game.draw(app)
        pygame.image.save(app.window, output / "conversation_picker.png")
        rows["action_picker"] = dict(command=app.game.dialogue.picker["command"],
            choices=[dict(label=button.label, value=value, unavailable=unavailable)
                     for button, value, unavailable in app.game.dialogue.picker["buttons"]])
        cancel = app.game.actions.picker_footer()[-1]
        app.game.handle_event(app, click(cancel))
        rows["picker_closed"] = dict(picker=app.game.dialogue.picker,
                                     input_focused=app.game.prompt_input.active)

        app.stats.open_record(request.record)
        rows["rewritten_history"] = stats("rewritten_history")
        app.original_dialogue = True
        rows["original_history"] = stats("original_history")
        app.original_dialogue = False

        other = world.npcs[2]
        npc.opinions[other.id] = dict(opinion=15, reason="I appreciated our conversation.")
        app.stats.tab = "Opinions"
        app.stats.selected_npc = npc
        rows["opinion_table"] = stats("opinion_table")
        if app.stats.hits:
            app.stats.hits[0][2]()
        rows["selected_opinion"] = app.stats.selected_opinion
        rows["expanded_opinion"] = stats("expanded_opinion")
        app.stats.opinion_view = "Grid"
        rows["opinion_grid"] = stats("opinion_grid")

        app.stats.tab, app.stats.subtab = "Statistics", "Social"
        rows["social_history"] = stats("social_history")
        app.stats.subtab, app.stats.show_private = "Observer", True
        rows["known_accounts"] = stats("known_accounts")

        log = app.requests.prepare(app.session_id, "ollama", request.snapshot,
                                   request_id="conversation-panel-observation")
        log.record("stage", "Constructed diagnostic for conversation inspection.")
        app.stats.open_log(log)
        rows["request_diagnostics"] = stats("request_diagnostics")
    finally:
        app.requests.cancel_all()
    return rows


if __name__ == "__main__":
    pygame.display.init()
    pygame.font.init()
    output = Path(__file__).resolve().parent / "artifacts" / "conversation_panels"
    output.mkdir(parents=True, exist_ok=True)
    try:
        rows = observations(output)
        path = output / "observations.json"
        path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(path)
    finally:
        pygame.quit()
