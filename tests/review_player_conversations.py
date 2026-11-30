"""Offline player-conversation observations for human review; no provider calls."""

import json
import os
from pathlib import Path

from review_paths import configure_imports

configure_imports()

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
import pygame

from dialogue.models import ActionResponse, GiftOffer
from simulation.player import start_approach, start_call, update_interaction
from simulation.player_records import PlayerCallReason
from persistence.snapshots import capture_simulation, restore_simulation
from application.app import Application


def save(world):
    return capture_simulation(world, camera_offset=(0, 0), camera_zoom=1)


def frame(app, dt):
    update_interaction(app.simulation, dt)
    app.conversations.prepare_player_opening()
    app.game.update_physical(app, 0)
    app.sync_conversation_view()
    app.present_conversation_events()


def arrive(app):
    for _ in range(100):
        frame(app, .1)
        if app.game.dialogue.open or app.simulation.player_interaction is None:
            break


def make_app():
    app = Application()
    from ai.debug import DebugLogs
    app.requests.debug_logs = DebugLogs(Path(__file__).parent / "artifacts" / "conversation_logs")
    app.provider = "ollama"
    app.requests.submit = lambda *args, **kwargs: True
    app.setup.mode = "player"
    app.setup.set_count(3)
    app.start_game()
    return app


def arrange(app):
    app.conversations.end_player_conversation("Arrange the constructed conversation.")
    world = app.simulation
    npc = world.npcs[1]
    world.player.location = npc.location = "garden"
    world.player.x, world.player.y = 400, 300
    npc.x, npc.y = 500, 300
    npc.inventory["fruit"] = 3
    return world, npc


def call(app, npc):
    start_call(app.simulation, npc, PlayerCallReason(key="review-gift", kind="gift", reference="fruit",
               reason="Offer the player one of my carried apples."))
    arrive(app)
    return app.conversations.player_request(npc)


def prepared_reply(world):
    return ActionResponse(action="SAY", reply="Would you like one of my apples?", end_conversation=False,
                          gift_offer=GiftOffer(recipient_id=world.player.id, item="fruit", quantity=1))


def interception_observations():
    from simulation.activity import Behavior
    from constants import APARTMENT_ID, ROOM_ARRIVAL
    from simulation.maps import clamp_point, room_location
    from simulation.locations import start_journey
    rows = {}
    for kind in ("wandering", "conversation_initiator", "conversation_recipient", "gift_giver", "gift_receiver",
                 "tree_visit", "snake_approach", "home_trip", "hallway_trip", "retreat_gift", "arrived_conversation"):
        app = make_app()
        world, npc = arrange(app)
        partner = world.npcs[2]
        partner.location, partner.x, partner.y = "garden", 650, 300
        npc.begin_activity(Behavior.WANDER, world, reason="Walking before an interception")
        npc.destination = (700, 300)
        old_meeting = None
        if kind.startswith("conversation_") or kind == "arrived_conversation":
            first, second = (partner, npc) if kind == "conversation_recipient" else (npc, partner)
            old_meeting = world.start_conversation(first, second, "A constructed meeting")
            if kind == "arrived_conversation":
                old_meeting.arrived = True
        elif kind.startswith("gift_"):
            first, second = (partner, npc) if kind == "gift_receiver" else (npc, partner)
            first.inventory["fruit"] = 3
            old_meeting = first.give_items(second, "fruit", 1)
            world.history.append(old_meeting.record)
        elif kind == "tree_visit":
            npc.begin_activity(Behavior.GO_TO_TREE, world, world.tree.id, "Visiting the tree", owner="player_task")
        elif kind == "snake_approach":
            old_meeting = world.start_conversation(world.snake, npc, "A constructed meeting")
        elif kind in ("home_trip", "hallway_trip", "retreat_gift"):
            if kind == "hallway_trip":
                world.player.location = npc.location = "hallway:1"
                world.player.x, world.player.y = clamp_point(npc.location, (100, 200))
                npc.x, npc.y = clamp_point(npc.location, (300, 200))
            npc.begin_activity(Behavior.GO_HOME, world, APARTMENT_ID, "Going home before an interception")
            npc.home_reason = "retreat"
            start_journey(npc, room_location(npc.room_number), ROOM_ARRIVAL, purpose="home")
        position = (npc.x, npc.y)
        inventories = [n.inventory.copy() for n in (npc, partner)]
        app.game.location = world.player.location
        offset = app.game.view_offset
        click = (npc.x * app.game.camera_zoom + offset[0],
                 (npc.y - 1) * app.game.camera_zoom + offset[1])
        app.game.select_at(app, click)
        npc.update(.5, world.tree)
        row = rows[kind] = dict(position_before=position, position_after=(npc.x, npc.y),
            player_meeting=world.player_interaction.capture() if world.player_interaction else None,
            viewed_existing_meeting=app.game.dialogue.conversation is old_meeting and old_meeting is not None,
            old_meeting_active=old_meeting.active if old_meeting else None,
            partner_busy=partner.busy, status=npc.status,
            inventories_before=inventories, inventories_after=[n.inventory.copy() for n in (npc, partner)])
        if world.player_interaction:
            restored = restore_simulation(save(world))
            restored_npc = restored.npc_by_id(npc.id)
            restored_npc.update(.5, restored.tree)
            row["restored"] = dict(stage=restored.player_interaction.stage,
                position=(restored_npc.x, restored_npc.y), journey=restored_npc.journey.destination if restored_npc.journey else None)
            arrive(app)
            row["opening"] = app.game.dialogue.actor.reply
            if kind == "retreat_gift":
                from constants import GIFT_GIVE_SECONDS, GIFT_SECONDS
                from simulation.transfers import Handoff
                handoff = Handoff(npc, world.player, "fruit", 1, app.conversations.record)
                handoff.update(GIFT_GIVE_SECONDS)
                row["gift_during_interception"] = dict(inventory=npc.inventory.copy(),
                    player_inventory=world.player.inventory.copy(), transferred=handoff.transferred)
                row["restored_gift_inventory"] = restore_simulation(save(world)).npc_by_id(npc.id).inventory.copy()
            app.game.close_dialogue()
            if kind == "retreat_gift":
                row["closed_during_handoff"] = dict(dialogue_open=app.game.dialogue.open,
                    stage=world.player_interaction.stage if world.player_interaction else None)
                handoff.update(GIFT_SECONDS)
            restored = restore_simulation(save(world))
            row["after_end"] = dict(meeting=world.player_interaction.capture() if world.player_interaction else None,
                journey=npc.journey.destination if npc.journey else None, behavior=npc.behavior,
                restored_journey=restored.npc_by_id(npc.id).journey.destination if restored.npc_by_id(npc.id).journey else None)
            if npc.journey:
                npc.update(.1, world.tree)
                row["travel_resumed"] = dict(position=(npc.x, npc.y), elapsed=npc.journey.elapsed if npc.journey else None)
        app.requests.cancel_all()
    return rows


def observations(output):
    rows = dict(provider_called=False)
    app = make_app()
    world, npc = arrange(app)
    npc.reply, npc.rewritten_reply = "Old dialogue.", "Old rewritten dialogue."
    start_approach(world, npc)
    arrive(app)
    before = len(app.conversations.record.turns)
    rows["player_opening"] = dict(reply=app.game.dialogue.actor.reply, rewritten=npc.rewritten_reply,
        model_requests=len(app.player_requests), creator_fields=list(app.character.inputs),
        creator_tabs=list(app.character.tab_buttons))
    app.game.draw(app)
    pygame.image.save(app.window, output / "question_opening.png")
    app.game.handle_event(app, pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=app.game.end_button.rect.center))
    rows["instant_end"] = dict(dialogue_open=app.game.dialogue.open,
        meeting=world.player_interaction, turns_before=before, turns_after=len(world.history[-1].turns))
    app.requests.cancel_all()

    app = make_app()
    world, npc = arrange(app)
    request = call(app, npc)
    position = (npc.x, npc.y)
    frame(app, 3)
    rows["waiting_for_generation"] = dict(start_position=position, position=(npc.x, npc.y),
        stage=world.player_interaction.stage, generating=npc.generation_pending,
        dialogue_open=app.game.dialogue.open, spoken_turns=len(request.record.turns))
    app.conversations.accept_result(request.id, prepared_reply(world), None, [], [], session_id=app.session_id)
    frame(app, 0)
    rows["spoken_after_arrival"] = dict(stage=world.player_interaction.stage,
        spoken_turns=len(request.record.turns), gift_offer=app.conversations.pending_offer,
        inventory=npc.inventory.copy())
    restored = restore_simulation(save(world))
    rows["saved_conversation"] = dict(restored_stage=restored.player_interaction.stage,
        spoken_turns=len(restored.history[-1].turns), pending_request=restored.player_interaction.pending_request)
    arrive(app)
    rows["arrival"] = dict(reply=app.game.dialogue.actor.reply, dialogue_open=app.game.dialogue.open,
        stage=world.player_interaction.stage, spoken_turns=len(request.record.turns),
        gift_offer=app.conversations.pending_offer, inventory=npc.inventory.copy())
    rows["saved_spoken"] = restore_simulation(save(world)).history[-1].transcript
    app._activate_simulation(restored)
    frame(app, 0)
    rows["spoken_after_load"] = dict(stage=restored.player_interaction.stage,
        spoken_turns=len(restored.history[-1].turns))
    app.conversations.end_player_conversation()
    app.conversations.accept_result(request.id, prepared_reply(restored), None, [], [], session_id=app.session_id)
    rows["late_cancelled_reply"] = dict(meeting=restored.player_interaction,
        spoken_turns=len(restored.history[-1].turns), inventory=app.npcs[1].inventory.copy())
    app.requests.cancel_all()

    app = make_app()
    world, npc = arrange(app)
    request = call(app, npc)
    frame(app, .1)
    app.conversations.accept_result(request.id, prepared_reply(world), None, [], [], session_id=app.session_id)
    frame(app, 0)
    rows["ready_after_one_tenth_second"] = dict(stage=world.player_interaction.stage,
        spoken_turns=len(request.record.turns))
    app.conversations.end_player_conversation()
    app.requests.cancel_all()

    app = make_app()
    world, npc = arrange(app)
    request = call(app, npc)
    app.conversations.accept_result(request.id, None, "Constructed provider failure.", [], [], session_id=app.session_id)
    rows["failed_opening"] = dict(meeting=world.player_interaction.capture() if world.player_interaction else None,
        spoken_turns=len(request.record.turns), stage=request.record.status, call=npc.player_call)
    app.requests.cancel_all()

    app = make_app()
    world, npc = arrange(app)
    request = call(app, npc)
    app.conversations.accept_result(request.id, prepared_reply(world), None, [], [], session_id=app.session_id)
    frame(app, 0)
    update_interaction(world, 10)
    world.paused = True
    app.game.update_physical(app, 0)
    rows["paused_arrival"] = dict(dialogue_open=app.game.dialogue.open,
        spoken_turns=len(request.record.turns))
    world.paused = False
    frame(app, 0)
    rows["unpaused_arrival"] = dict(dialogue_open=app.game.dialogue.open,
        spoken_turns=len(request.record.turns))
    app.requests.cancel_all()

    app = make_app()
    npc = app.npcs[0]
    frame(app, 0)
    rows["judy_approaching"] = dict(stage=app.simulation.player_interaction.stage,
        dialogue_open=app.game.dialogue.open, spoken_turns=sum(len(r.turns) for r in app.simulation.history))
    arrive(app)
    rows["judy_arrival"] = dict(reply=app.game.dialogue.actor.reply, dialogue_open=app.game.dialogue.open,
        source=app.conversations.record.intended_subjects)
    app.game.handle_event(app, pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=app.game.end_button.rect.center))
    npc.cooldowns.clear()
    start_approach(app.simulation, npc)
    arrive(app)
    rows["judy_player_opening"] = app.game.dialogue.actor.reply
    app.requests.cancel_all()
    rows["interception"] = interception_observations()
    return rows


if __name__ == "__main__":
    pygame.display.init()
    pygame.font.init()
    output = Path(__file__).parent / "artifacts" / "player_conversations"
    output.mkdir(parents=True, exist_ok=True)
    rows = observations(output)
    (output / "observations.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(json.dumps(rows, indent=2))
    pygame.quit()
