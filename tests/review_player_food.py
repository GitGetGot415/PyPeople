"""Offline observations of player food requests, original answers, pursuit and handoffs.

No providers or expected-result assertions; inspect the recorded effects and inputs manually.
"""

import json
import random
from dataclasses import asdict
from pathlib import Path

from conversation_cases import make_world, capture_world
from application_cases import conversation_application
from review_player_retaliation import RecordedRoll
from simulation.player import try_food_call, update_interaction, end_interaction
from simulation.player_food import food_answer, food_call_reason
from simulation.autonomy import food_priority
from persistence.snapshots import restore_simulation
from dialogue.models import ActionResponse
from ai import generation as llm
from constants import EAT_SECONDS, GIFT_GIVE_SECONDS


OUTPUT = Path(__file__).parent / "artifacts" / "player_food" / "observations.json"


def world_case(*, satisfaction=8, opinion=-100, roll=0.0):
    world = make_world("Hungry", "Other", "Witness", "Remote")
    for npc in world.npcs:
        npc.social = 65
        npc.decision_remaining = 0
    hungry = world.npcs[0]
    hungry.social, hungry.player_opinion.opinion = satisfaction, opinion
    hungry.rng = RecordedRoll(roll)
    world.player.x, world.player.y = 410, 350
    world.player.inventory["fruit"] = 3
    world.npcs[-1].location = f"room:{world.npcs[-1].room_number}"
    world.tree.fruit = 0
    app = conversation_application(world, voice_rewrites=False, dialogue_validation=False)
    app.requests.submit = lambda *args, **kwargs: True
    return world, hungry, app.conversations


def arrive(world):
    for _ in range(30):
        interaction = world.player_interaction
        if interaction is None or interaction.stage != "approach":
            break
        update_interaction(world, .1)


def observe(world, npc):
    saved = capture_world(world)
    restored = restore_simulation(saved)
    return dict(player_alive=world.player.alive, mode=world.mode, player_fruit=world.player.inventory["fruit"],
        npc_fruit=npc.inventory["fruit"], satisfaction=npc.social,
        request=asdict(npc.player_food_request) if npc.player_food_request else None,
        call=asdict(npc.player_call) if npc.player_call else None,
        interaction=world.player_interaction.capture() if world.player_interaction else None,
        draws=npc.rng.draws.copy(), opinion=asdict(npc.player_opinion),
        history=[asdict(r) for r in world.history],
        facts=[asdict(f) for f in world.facts if f.kind in ("apple_refused", "apple_given", "killing", "apples_taken")],
        restored_request=asdict(restored.npcs[0].player_food_request) if restored.npcs[0].player_food_request else None)


def opening(world, npc, session):
    try_food_call(world)
    arrive(world)
    session.open_player_dialogue(npc)
    request = session.player_request(npc)
    prepared = llm.prepare_request("", request.snapshot)
    session.accept_result(request.id, ActionResponse(action="SAY", reply="Could you spare an apple? I need to eat before tomorrow."),
                          None, [], [], session_id=1)
    return prepared


def original_answers():
    rows = {}
    for message in ("No.", "I won't give you an apple.", "I refuse to share my apples.",
                    "I don't have any apples.", "I don't have apples.", "Yes.", "I'll give you one apple.",
                    "I will give you an apple tomorrow.", "Why do you need an apple?",
                    "Maybe later.", 'Someone said "no".', "I won't give Other an apple.",
                    "I will give Other an apple tomorrow.", "Goodbye."):
        world, npc, session = world_case()
        prepared = opening(world, npc, session)
        session.submit(npc, message)
        before_cancel = observe(world, npc)
        session.view_closed(terminate=True)
        rows[message] = dict(classification=food_answer(message), opening=prepared,
                             before_cancel=before_cancel, after_cancel=observe(world, npc))
    return rows


def return_attempts():
    rows = {}
    for label in ("attack", "cancel_approach", "save_mid_pursuit", "failed_roll", "not_hostile",
                  "apple_obtained", "save_with_food", "tree_available", "other_donor", "future_promise", "indoors"):
        world, npc, session = world_case(opinion=0 if label == "not_hostile" else -100,
                                         roll=1.0 if label == "failed_roll" else 0.0)
        opening(world, npc, session)
        session.submit(npc, "I will give you an apple tomorrow." if label == "future_promise" else "No.")
        session.view_closed(terminate=True)
        npc.resume_pending = False
        npc.player_call_cooldown = 0
        try_food_call(world)
        row = dict(pursuing=observe(world, npc))
        if label == "cancel_approach":
            end_interaction(world)
            row["cancelled"] = observe(world, npc)
            npc.resume_pending = False
            try_food_call(world)
            row["resumed"] = observe(world, npc)
        if label == "save_mid_pursuit":
            world = restore_simulation(capture_world(world))
            npc = world.npcs[0]
            npc.rng = RecordedRoll(0)
        if label in ("apple_obtained", "save_with_food"):
            npc.inventory["fruit"] = 1
            if label == "save_with_food":
                world = restore_simulation(capture_world(world))
                npc = world.npcs[0]
                npc.rng = RecordedRoll(0)
        if label == "tree_available":
            world.tree.fruit = 1
        if label == "other_donor":
            world.npcs[1].inventory["fruit"] = 2
        if label == "indoors":
            world.player.location = npc.location = "hallway:1"
            world.player_interaction.location = "hallway:1"
            world.player.x, world.player.y = 410, 150
            npc.x, npc.y = 440, 150
            world.player_interaction.point = (430, 150)
        arrive(world)
        row["arrived"] = observe(world, npc)
        if world.player_interaction:
            world.begin_incoming_conversation(npc, world.player_interaction)
            row["second_callback"] = observe(world, npc)
            end_interaction(world)
        npc.resume_pending = False
        npc.player_call_cooldown = 0
        try_food_call(world)
        row["after_reopen_attempt"] = observe(world, npc)
        rows[label] = row
    return rows


def committed_food():
    world, npc, session = world_case()
    opening(world, npc, session)
    session.submit(npc, "Yes.")
    pending = session.player_request(npc)
    session.accept_result(pending.id, ActionResponse(action="SAY", reply="Thank you. I still need the apple handed over."),
                          None, [], [], session_id=1)
    row = dict(agreed=observe(world, npc))
    session.offer_player_item(npc, "fruit", 1)
    pending = session.player_request(npc)
    session.accept_result(pending.id, ActionResponse(action="SAY", reply="Yes, I accept your apple.", gift_acceptance=True),
                          None, [], [], session_id=1)
    row["handoff_started"] = observe(world, npc)
    npc.gift.update(GIFT_GIVE_SECONDS)
    row["committed"] = observe(world, npc)
    npc.gift.finish()
    session.end_player_conversation()
    npc.resume_pending = False
    npc.selected = False
    food_priority(npc, world)
    npc.update(EAT_SECONDS, world.tree)
    row["eaten"] = observe(world, npc)
    return row


def natural_return_and_question_scope():
    world, npc, session = world_case()
    opening(world, npc, session)
    session.submit(npc, "No.")
    session.view_closed(terminate=True)
    before = observe(world, npc)
    for _ in range(30):
        world.step(.1)
        if not world.player.alive:
            break
    row = dict(before=before, after=observe(world, npc))
    world, npc, session = world_case()
    opening(world, npc, session)
    session.record.add_turn(npc.name, "Would you like to talk about something else?", speaker_id=npc.id)
    session.submit(npc, "No.")
    row["answering_other_question"] = observe(world, npc)
    return row


if __name__ == "__main__":
    random.seed(37)
    rows = {}
    for name, scenario in (("answers", original_answers), ("returns", return_attempts), ("handoff", committed_food),
                           ("natural_return", natural_return_and_question_scope)):
        try:
            rows[name] = scenario()
        except Exception as exc:
            import traceback
            rows[name] = dict(error=type(exc).__name__, detail=str(exc), diagnostic=traceback.format_exc())
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(rows, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(OUTPUT)
