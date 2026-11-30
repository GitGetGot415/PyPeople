"""Offline layout, directions and protected welcome observations; optional live replies."""

import argparse
import json
import os
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
import pygame

from review_player_conversations import make_app, save, arrive
from conversation_cases import resident_response, resident_state, approach_welcome
from simulation.area_knowledge import familiarity, relative_position
from dialogue.navigation import validate_area_speech
from simulation.player import start_approach, can_interrupt_approach
from persistence.snapshots import restore_simulation
from simulation.autonomy import arrival_greeter, awaiting_arrival_greeting
from simulation.maps import room_location, clamp_point
from ai import generation as llm


def inspect(snapshot):
    prepared = llm.prepare_request("", snapshot)
    return dict(instruction=prepared.system_instruction, messages=prepared.messages,
                schema=prepared.response_schema)


def observe_request(app, npc, message, live_model):
    world = app.simulation
    world.player.location = npc.location
    world.player.x, world.player.y = clamp_point(npc.location, (npc.x + 100, npc.y))
    start_approach(world, npc)
    arrive(app)
    snapshot = app.conversations.player_snapshot(npc, message)
    row = dict(message=message, knowledge=snapshot["area_knowledge"], prepared=inspect(snapshot))
    if live_model:
        print(f"Generating: {message}", flush=True)
        try:
            result = llm.request_response("ollama", "", message, snapshot, ollama_model=live_model)
            row["response"] = result.model_dump()
        except (ValueError, llm.RequestError) as exc:
            row["error"] = str(exc)
    app.game.close_dialogue()
    return row


def observations(live_model=None):
    app = make_app()
    world = app.simulation
    app.conversations.end_player_conversation()
    judy = arrival_greeter(world)
    judy.x, judy.y = 240, 156
    world.player.location = judy.location
    rows = dict(provider=live_model or "none")
    rows["hallway_exit"] = observe_request(app, judy,
        "How do I leave this building for the garden? Which way is the garden exit relative to you?", live_model)
    rows["judy_source"] = observe_request(app, judy,
        "How do you already know what the garden and rooms look like?", live_model)
    world.player.location = room_location(2)
    world.player.x, world.player.y = 64, 360
    judy.location = room_location(judy.room_number)
    judy.x, judy.y = 64, 300
    old_count = len(world.npcs)
    app.game.location = world.player.location
    app.game.day_popup = "bed"
    app.game.handle_bed_event(app, pygame.event.Event(pygame.MOUSEBUTTONDOWN,
        button=1, pos=app.game.bed_advance_button.rect.center))
    newcomer = world.npcs[-1]
    rows["advance_and_spawn"] = dict(day=world.day, old_count=old_count,
        count=len(world.npcs), player_location=world.player.location, judy_location=judy.location,
        newcomer_location=newcomer.location, journey=judy.journey.purpose if judy.journey else None,
        conversation=judy.conversation.id if judy.conversation else None)
    for actor in (judy, newcomer):
        row = dict(can_interrupt_approach=can_interrupt_approach(actor))
        try:
            start_approach(world, actor)
        except ValueError as exc:
            row["interception_error"] = str(exc)
        rows[f"protected_{actor.id}"] = row
    third = world.npcs[1]
    try:
        world.start_conversation(third, newcomer, "Talk before Judy")
    except ValueError as exc:
        rows["other_resident_attempt"] = str(exc)
    try:
        world.harvest(newcomer)
        rows["tree_attempt"] = "Collected locally"
    except ValueError as exc:
        rows["tree_attempt"] = str(exc)
    restored = restore_simulation(save(world))
    loaded = restored.npc_by_id(newcomer.id)
    restored_meeting = approach_welcome(restored)
    rows["restored_welcome"] = dict(awaiting=awaiting_arrival_greeting(loaded, restored),
        first_speaker=restored_meeting.record.participants[0], arrived=restored_meeting.arrived,
        familiarity=familiarity(loaded))
    meeting = approach_welcome(world)
    snapshot = meeting.snapshot(world.tree, world.npcs)
    opening = resident_response(snapshot, [snapshot["_arrival_opening"],
                                          "Thank you for explaining the layout to me."])
    rows["welcome_input"] = inspect(resident_state(snapshot, opening, index=1))
    if live_model:
        print("Generating Judy's first welcome.", flush=True)
        try:
            response = llm.request_response("ollama", "", "", snapshot, ollama_model=live_model)
            rows["generated_welcome"] = response.model_dump()
        except (ValueError, llm.RequestError) as exc:
            rows["generated_welcome_error"] = str(exc)
            rows["generated_welcome_draft"] = [t.model_dump() if hasattr(t, "model_dump") else t
                                                for t in getattr(exc, "failed_turns", [])]
            response = None
    else:
        response = None
    if response is None:
        response = resident_response(snapshot, [
            snapshot["_arrival_opening"],
            "Thank you for explaining the layout to me.",
            "Each private room has a bed, and its south doorway returns to the hallway.",
            "That helps me understand where things are."])
    meeting.set_response(response, reading=True)
    rows["welcome_committed"] = dict(awaiting=awaiting_arrival_greeting(newcomer, world),
        transcript=meeting.record.transcript)
    meeting.finish(world.tree)
    newcomer.resume_activity(world)
    judy.resume_activity(world)
    rows["newcomer_source"] = observe_request(app, newcomer,
        "How do you already know what the garden, hallways and rooms look like?", live_model)
    world.next_day()
    rows["after_shift_source"] = observe_request(app, newcomer,
        "How do you know the layout and that there aren't any other places to see?", live_model)
    newcomer.location = room_location(newcomer.room_number)
    newcomer.x, newcomer.y = 64, 300
    rows["room_description"] = observe_request(app, newcomer,
        "What does your room look like, and how do I get back to the hallway?", live_model)
    rows["source_checks"] = []
    for label, knowledge, text in (
        ("speaker_own_walk", rows["judy_source"]["knowledge"], "I walked around the building, and this is all I could see."),
        ("listener_walk", rows["judy_source"]["knowledge"], "You walked around the building, and this is all you could see."),
        ("judy_explained", rows["newcomer_source"]["knowledge"], "Judy already told me about the layout and rooms."),
        ("invented_shared_tour", rows["newcomer_source"]["knowledge"], "Judy told me as we walked around the apartment building together."),
        ("invented_tour_recollection", rows["newcomer_source"]["knowledge"], "I remember walking around with Judy, and she explained the layout of the garden and rooms."),
        ("addressing_judy", {**rows["newcomer_source"]["knowledge"], "listener_name": "Judy Judge"}, "You already told me what the rooms look like."),
        ("confirmed_later", rows["after_shift_source"]["knowledge"], "I confirmed the layout by walking around, and that's all I've seen."),
        ("listener_instead_of_speaker", rows["after_shift_source"]["knowledge"], "You know the layout because I confirmed it by walking around myself. This is all I could see.")):
        row = dict(label=label, text=text)
        try:
            validate_area_speech(text, knowledge, question="How do you know what the rooms look like?")
            row["validation_error"] = None
        except ValueError as exc:
            row["validation_error"] = str(exc)
        rows["source_checks"].append(row)
    rows["current_place_checks"] = []
    for text in ("Let's take a closer look at the room we're in.",
                 "Each private room has a bed and a south doorway.",
                 "Take the stairs down to the first floor.",
                 "There are no stairs; use the elevator to change floors.",
                 "I haven't tried going out there yet.",
                 "I'm happy to explore when I'm ready."):
        row = dict(text=text)
        try:
            validate_area_speech(text, rows["judy_source"]["knowledge"])
            row["validation_error"] = None
        except ValueError as exc:
            row["validation_error"] = str(exc)
        rows["current_place_checks"].append(row)
    from constants import HALLWAY_EXIT
    from types import SimpleNamespace
    knowledge = dict(spatial_view=[dict(name="garden exit",
        from_speaker=relative_position(SimpleNamespace(x=200, y=156, facing=0), HALLWAY_EXIT),
        from_listener=relative_position(SimpleNamespace(x=220, y=156, facing=4), HALLWAY_EXIT))])
    rows["opposite_facing_directions"] = knowledge
    rows["direction_and_exploration_checks"] = []
    for text in ("Let's explore the garden and discover new clues.",
                 "I'd love to explore the garden with you sometime.",
                 "We can look around and see if anything else stands out.",
                 "We can walk around the garden for company.",
                 "Judy already walked around, and this is all she could see.",
                 "The garden exit is to my left.", "The garden exit is to my right.",
                 "The garden exit is to your left.", "The garden exit is to your right.",
                 "The garden exit is behind you.", "The garden exit is in front of me."):
        row = dict(text=text)
        try:
            validate_area_speech(text, knowledge)
            row["validation_error"] = None
        except ValueError as exc:
            row["validation_error"] = str(exc)
        rows["direction_and_exploration_checks"].append(row)
    app.requests.cancel_all()
    app = make_app()
    app.setup.set_count(19)
    app.start_game()
    app.conversations.end_player_conversation()
    world = app.simulation
    world.next_day()
    rows["full_building"] = dict(day=world.day, npc_count=len(world.npcs),
        pending=world.pending_arrival_days.copy(), restored_count=len(restore_simulation(save(world)).npcs))
    # Simulate a vacancy, preserving the old resident for conversation references.
    world.archived.append(world.npcs.pop())
    delayed_arrival = world.deliver_arrivals()
    rows["vacancy_after_skipped_dawn"] = dict(npc_count=len(world.npcs), pending=world.pending_arrival_days.copy(),
        delivered=delayed_arrival.name if delayed_arrival else None)
    world.next_day()
    meeting = approach_welcome(world)
    rows["next_day_after_vacancy"] = dict(day=world.day, npc_count=len(world.npcs),
        arrival_day=world.npcs[-1].arrival_day,
        first_speaker=meeting.record.participants[0],
        pending=world.pending_arrival_days.copy())
    app.requests.cancel_all()
    app = make_app()
    app.conversations.end_player_conversation()
    world = app.simulation
    world.next_day()
    meeting = approach_welcome(world)
    world.next_day()
    rows["day_change_cancels_welcome"] = dict(day=world.day, npc_count=len(world.npcs),
        welcome_status=meeting.record.status, first_speaker=meeting.record.participants[0])
    app.requests.cancel_all()
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-model", help="Generate optional local Ollama dialogue for review.")
    args = parser.parse_args()
    pygame.display.init()
    pygame.font.init()
    rows = observations(args.live_model)
    output = Path(__file__).parent / "artifacts" / "area_layout"
    output.mkdir(parents=True, exist_ok=True)
    path = output / ("live.json" if args.live_model else "offline.json")
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(path)
    pygame.quit()
