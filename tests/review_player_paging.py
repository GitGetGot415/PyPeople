"""Manual review observations for player dialogue with replies on the final page."""

import json
from pathlib import Path

import pygame

from review_player_conversations import make_app, arrive, save, arrange, call
from dialogue.models import ActionResponse, EmotionReaction, GiftOffer
from persistence.snapshots import restore_simulation


LONG_REPLY = (
    "The garden has one living apple tree, with open sky all around the floating island. "
    "The wooden bridge connects the grassy island to the apartment entrance. "
    "Inside the building, the first-floor hallway has an elevator and five room doors. "
    "The garden exit is at the southwestern end of that hallway, beside the elevator. "
    "The elevator serves all four floors, even when some rooms are vacant. "
    "Each private room has a wood-framed bed and a doorway leading back to the hallway. "
    "I already walked around, and this is all I could see."
)


def click(app, button):
    app.game.handle_event(app, pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=button.rect.center))
    app.game.draw(app)


def snapshot(app):
    game = app.game
    game.draw(app)
    return dict(index=game.dialogue.index, replying=game.player_response_ready,
        draft=game.prompt_input.text, input_focused=game.prompt_input.active,
        dialogue_open=game.dialogue.open,
        pages=[dict(speaker=turn.speaker if turn else None, emotion=emotion, text=text)
               for turn, emotion, text in game.dialogue.pages])


def read_to_reply(app):
    game = app.game
    game.draw(app)
    for _ in range(100):
        if not game.dialogue.open or game.player_response_ready:
            break
        click(app, game.next_button)


def observations(output):
    app = make_app()
    arrive(app)
    game = app.game
    npc = app.npcs[0]
    rows = dict(opening=snapshot(app))
    pygame.image.save(app.window, output / "opening.png")
    game.handle_event(app, pygame.event.Event(pygame.TEXTINPUT, text="hidden text"))
    rows["typing_while_reading"] = snapshot(app)
    read_to_reply(app)
    rows["final_page_with_reply"] = snapshot(app)
    game.handle_event(app, pygame.event.Event(pygame.TEXTINPUT, text="How do I reach the garden?"))
    click(app, game.back_button)
    rows["back_with_draft"] = snapshot(app)
    pygame.image.save(app.window, output / "back_with_draft.png")
    click(app, game.next_button)
    rows["return_to_draft"] = snapshot(app)
    pygame.image.save(app.window, output / "final_page.png")
    click(app, game.send_button)
    request = app.conversations.player_request(npc)
    rows["waiting_for_reply"] = snapshot(app)
    app.conversations.accept_result(request.id, ActionResponse(action="SAY", reply=LONG_REPLY,
        emotion=EmotionReaction(name="happy", intensity=75), end_conversation=False),
        None, [], [(LONG_REPLY.replace("private room", "individual room"),)], session_id=app.session_id)
    app.present_conversation_events()
    rows["new_reply_first_page"] = snapshot(app)
    pygame.image.save(app.window, output / "new_reply.png")
    click(app, game.back_button)
    rows["previous_player_turn"] = snapshot(app)
    pygame.image.save(app.window, output / "previous_player_turn.png")
    read_to_reply(app)
    game.handle_event(app, pygame.event.Event(pygame.TEXTINPUT, text="Thanks, that helps."))
    click(app, game.original_toggle)
    rows["original_toggle_with_draft"] = snapshot(app)
    click(app, game.back_button)
    rows["save_while_reading"] = dict(restored_transcript=restore_simulation(save(app.simulation)).history[0].transcript)
    read_to_reply(app)
    click(app, game.send_button)
    request = app.conversations.player_request(npc)
    app.conversations.accept_result(request.id, ActionResponse(action="SAY", reply=LONG_REPLY,
        end_conversation=True), None, [], [], session_id=app.session_id)
    app.present_conversation_events()
    rows["closing_first_page"] = snapshot(app)
    read_to_reply(app)
    rows["closing_last_page"] = snapshot(app)
    click(app, game.done_button)
    rows["closing_done"] = dict(dialogue_open=game.dialogue.open, interaction=app.simulation.player_interaction)
    app.requests.cancel_all()

    app = make_app()
    world, npc = arrange(app)
    request = call(app, npc)
    app.conversations.accept_result(request.id, ActionResponse(action="SAY", reply=LONG_REPLY + " Would you like one of my apples?",
        end_conversation=False,
        gift_offer=GiftOffer(recipient_id=world.player.id, item="fruit", quantity=1)),
        None, [], [], session_id=app.session_id)
    arrive(app)
    rows["gift_reading"] = snapshot(app)
    click(app, app.game.accept_offer_button)
    rows["gift_unread_click"] = dict(inventory=world.player.inventory.copy(), offer=bool(app.game.pending_offer))
    read_to_reply(app)
    click(app, app.game.back_button)
    rows["gift_back"] = snapshot(app)
    click(app, app.game.next_button)
    click(app, app.game.accept_offer_button)
    for _ in range(30):
        app.update(.1)
    rows["gift_accepted"] = dict(inventory=world.player.inventory.copy(), restored_inventory=restore_simulation(save(world)).player.inventory)
    app.requests.cancel_all()

    app = make_app()
    app.conversations.end_player_conversation()
    world = app.simulation
    world.player.location = "garden"
    from simulation.player import start_approach
    world.player.x, world.player.y = world.snake.x - 100, world.snake.y
    start_approach(world, world.snake)
    arrive(app)
    app.conversations.submit(world.snake, "What is this garden like?")
    request = app.conversations.player_request(world.snake)
    app.conversations.accept_result(request.id, ActionResponse(action="SAY", reply=LONG_REPLY),
                                    None, [], [], session_id=app.session_id)
    app.present_conversation_events()
    rows["snake_reading"] = snapshot(app)
    read_to_reply(app)
    rows["snake_final_page"] = snapshot(app)
    app.requests.cancel_all()

    app = make_app()
    arrive(app)
    npc = app.npcs[0]
    app.conversations.submit(npc, "Describe the garden in one sentence.")
    request = app.conversations.player_request(npc)
    sentence = ("The grassy garden has an apple tree" +
        ", and the wooden bridge leads to the apartment entrance" * 28 + ".")
    app.conversations.accept_result(request.id, ActionResponse(action="SAY", reply=sentence,
        end_conversation=False), None, [], [], session_id=app.session_id)
    app.present_conversation_events()
    rows["long_sentence"] = snapshot(app)
    rows["long_sentence"]["scroll_limit"] = app.game.dialogue.scroll_limit
    app.game.handle_event(app, pygame.event.Event(pygame.MOUSEWHEEL, y=-2,
        pos=(app.game.dialogue_scroll_rect.centerx, app.game.dialogue_scroll_rect.bottom - 2)))
    rows["long_sentence"]["scroll_after_wheel"] = app.game.dialogue.scroll
    pygame.image.save(app.window, output / "long_sentence.png")
    app.requests.cancel_all()

    app = make_app()
    arrive(app)
    read_to_reply(app)
    npc = app.npcs[0]
    app.conversations.submit(npc, "", command=dict(action="GO_TO_TREE", target="", item="", quantity=0))
    request = app.conversations.player_request(npc)
    app.conversations.accept_result(request.id, None, "Constructed provider interruption.", [], [], session_id=app.session_id)
    app.present_conversation_events()
    rows["failure_status"] = snapshot(app)
    click(app, app.game.back_button)
    rows["back_from_failure"] = snapshot(app)
    pygame.image.save(app.window, output / "back_from_failure.png")
    read_to_reply(app)
    rows["return_to_failure"] = snapshot(app)
    app.requests.cancel_all()
    return rows


if __name__ == "__main__":
    pygame.display.init()
    pygame.font.init()
    output = Path(__file__).resolve().parent / "artifacts" / "player_paging"
    output.mkdir(parents=True, exist_ok=True)
    rows = observations(output)
    (output / "observations.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(output / "observations.json")
    pygame.quit()
