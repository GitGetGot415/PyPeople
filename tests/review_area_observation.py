"""Offline conversation sampling for human inspection; no expected-output gates.

Speech here is constructed review input, never runtime dialogue or provider output.
"""

import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from conversation_cases import (REVIEW_PROFILE, capture_world, make_world,
                                resident_response, resident_state)
from structured_effect_cases import effect_observations
from persistence.snapshots import restore_simulation
from constants import EAT_SECONDS, GIFT_GIVE_SECONDS, WORLD_WIDTH
from simulation.activity import Behavior
from dialogue.models import DisclosureChoice
from simulation.interactions import observe_active_conversations
from simulation.locations import start_journey, update_journey, route
from simulation.social.records import ConversationConcern, claim_by_id, fact_by_id
from simulation.social.information import account_view, add_fact, learn_account
from ai import generation as llm


NAMES = ("Alice Reed", "Bob West", "Carol Dale", "Dana Pine", "Evan Lake", "Fay Birch", "Gina Stone")


def world_case():
    template = REVIEW_PROFILE
    profiles = {name: {**deepcopy(template), "Name": name, "Opinions": {}} for name in NAMES}
    world = make_world(*NAMES, characters=profiles)
    for actor in world.npcs:
        actor.inventory["fruit"] = 2
        actor.current_concern = ConversationConcern("surroundings", None, 120)
    return world


def accounts(world):
    return {actor.name: [account_view(world, claim_by_id(world, b.claim_id), b) for b in actor.beliefs]
            for actor in world.actors}


def state(world):
    saved = capture_world(world)
    restored = restore_simulation(saved)
    return dict(accounts=accounts(world), inventories={a.name: dict(a.inventory) for a in [*world.npcs, world.player]},
                facts=[asdict(f) for f in world.facts], disclosures=[asdict(d) for d in world.disclosures],
                promises=[asdict(p) for p in world.promises], history=[asdict(r) for r in world.history],
                restored_accounts=accounts(restored), saved=saved.model_dump(mode="json"))


def settle(world):
    for actor in world.npcs:
        actor.resume_pending = False
        actor.cooldowns.clear()
        actor.conversation_pause_remaining = actor.conversation_return_remaining = 0


def privacy_and_sources():
    world = world_case()
    alice, bob, carol, dana, evan, fay, gina = world.npcs
    carol.x = WORLD_WIDTH - 70
    dana.location, evan.location, fay.location = "hallway:1", "room:3", "hallway:2"
    # Place indoor actors using their own valid map bounds.
    from simulation.maps import clamp_point
    for actor in (dana, evan, fay):
        actor.x, actor.y = clamp_point(actor.location, (100, 280))
    secret = add_fact(world, "former_life", alice, world.snake, "review-private-letter", None,
                      f"{alice.name}'s own description: I kept a letter beneath my garden shed.", [alice])
    claim = next(b.claim_id for b in alice.beliefs if claim_by_id(world, b.claim_id).fact_id == secret.id)
    alice.current_concern = ConversationConcern("recollection", claim, 120)
    meeting = world.start_conversation(alice, bob, "Talk about a private recollection")
    meeting.arrived = True
    snapshot = meeting.snapshot(world.tree, world.npcs)
    rows = dict(pending=state(world), supplied_knowledge=snapshot)
    # A collected witness leaves before speech acceptance; a new witness arrives.
    carol.location = "hallway:1"
    carol.x, carol.y = clamp_point(carol.location, (100, 280))
    gina.location = "garden"
    observe_active_conversations(world)
    response = resident_response(snapshot, ["I kept a letter beneath my garden shed.",
        "I am uncertain what to make of that memory.", "That is what I remember.", "Thank you for telling me."],
        disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share", listener_stance="uncertain")])
    meeting.set_response(response, reading=True, dialogue_validation=False)
    rows["accepted_private_speech"] = state(world)
    # Enter during the reading hold, then tick repeatedly and restore accepted speech.
    dana.location, dana.x, dana.y = "garden", 100, 280
    observe_active_conversations(world)
    for _ in range(3):
        meeting.update(0, reading=True)
    rows["reading_entrant_and_repeated_ticks"] = state(world)
    world = restore_simulation(capture_world(world))
    alice, bob, carol, dana, evan, fay, gina = world.npcs
    meeting = alice.conversation
    observe_active_conversations(world)
    meeting.cancel("Interrupted after accepted speech; retain committed knowledge.")
    rows["restored_then_interrupted"] = state(world)
    settle(world)
    carol.location, carol.x, carol.y = "garden", 100, 280
    evan.location, evan.x, evan.y = "garden", 140, 280
    observation = next(b for b in carol.beliefs if fact_by_id(world, claim_by_id(world, b.claim_id).fact_id).kind == "conversation_seen")
    carol.current_concern = ConversationConcern("news", observation.claim_id, 120)
    retelling = world.start_conversation(carol, evan, "Retell a visible meeting", focus_claim_id=observation.claim_id)
    retelling.arrived = True
    snapshot = retelling.snapshot(world.tree, world.npcs)
    response = resident_response(snapshot, [f"I saw {alice.name} and {bob.name} talking.",
        "I believe that they spoke.", "I do not know what they said.", "We can ask them if we need to."],
        disclosures=[DisclosureChoice(turn=0, claim_id=observation.claim_id, intent="share", listener_stance="believed")])
    rows["retelling_prompt"] = llm.prepare_request("", resident_state(snapshot))
    retelling.set_response(response, reading=False, dialogue_validation=True)
    rows["retold_observation"] = state(world)
    settle(world)
    # Directly sharing the original secret is a separate disclosure with Bob as source.
    from dialogue.history import ConversationRecord
    record = ConversationRecord((bob.name, carol.name), "Share a heard recollection", "Completed",
                                participant_ids=[bob.id, carol.id])
    world.history.append(record)
    record.add_turn(bob.name, f"{alice.name} told me she kept a letter beneath her garden shed.", speaker_id=bob.id)
    learn_account(world, bob, carol, claim, record, 0, "uncertain")
    rows["secret_explicitly_retold"] = state(world)
    return rows


def travel_and_eating():
    world = world_case()
    alice, bob, carol, dana, evan, fay, gina = world.npcs
    carol.location, carol.x, carol.y = "room:7", 100, 280
    gina.location, gina.x, gina.y = "room:7", 80, 280
    alice.begin_activity(Behavior.EAT, world)
    alice.update(EAT_SECONDS / 3, world.tree)
    start_journey(carol, "garden", (140, 280), purpose="review travel while observing")
    rows = dict(route=[asdict(step) for step in route("room:7", "garden", (140, 280))], during_eating=state(world))
    for index in range(8):
        if carol.journey:
            update_journey(carol, 10)
            rows[f"transition_{index}"] = dict(location=carol.location, accounts=accounts(world),
                                             eating_witnesses=alice.eating_witness_ids.copy())
    restored = restore_simulation(capture_world(world))
    restored.npcs[0].update(EAT_SECONDS, restored.tree)
    rows["consumed_after_restore"] = state(restored)
    # The inventory is already committed; repeat updates do not repeat consumption.
    restored.npcs[0].update(0, restored.tree)
    rows["after_repeated_update"] = state(restored)
    # An entrant after completion does not acquire the earlier eating fact.
    gina = restored.npcs[-1]
    start_journey(gina, "garden", (100, 280))
    for _ in range(8):
        if gina.journey:
            update_journey(gina, 10)
    rows["entrant_after_consumption"] = state(restored)
    return rows


def handoff_and_refusal():
    from simulation.transfers import Handoff
    world = world_case()
    alice, bob, carol, dana, *_ = world.npcs
    carol.x = WORLD_WIDTH - 70
    dana.location, dana.x, dana.y = "room:4", 100, 280
    # A refusal's event explanation goes only to requester and donor.
    world.publish("food_refused", (alice, bob), f"{bob.name} declined {alice.name}'s apple request.")
    handoff = Handoff(alice, bob, "fruit", 1)
    world.history.append(handoff.record)
    handoff.update(10)
    rows = dict(before_handoff=state(world))
    world = restore_simulation(capture_world(world))
    handoff = world.npcs[0].gift
    handoff.update(GIFT_GIVE_SECONDS)
    rows["physical_commit"] = state(world)
    handoff.update(0)
    rows["repeated_handoff_update"] = state(world)
    return rows


def failed_and_unviewed():
    rows = {}
    for label in ("failed", "unviewed"):
        world = world_case()
        meeting = world.start_conversation(*world.npcs[:2], "Constructed lifecycle review")
        meeting.arrived = True
        snapshot = meeting.snapshot(world.tree, world.npcs)
        world = restore_simulation(capture_world(world))
        meeting = world.npcs[0].conversation
        snapshot = meeting.snapshot(world.tree, world.npcs)
        if label == "failed":
            meeting.fail_dialogue("Constructed provider transport failure.")
        else:
            meeting.set_response(resident_response(snapshot, ["I would like to wait here.",
                "I will wait too.", "The shade is pleasant.", "I agree."]), reading=False, dialogue_validation=False)
        observe_active_conversations(world)
        rows[label] = state(world)
    return rows


def through_door():
    from application_cases import conversation_application
    from simulation.player import start_approach
    from simulation.maps import room_location, door_point
    from conversation_cases import latest_player_request
    from application.conversation_results import accept_resident_reply
    from dialogue.models import ActionResponse
    world = world_case()
    alice, bob, carol, *_ = world.npcs
    alice.location, alice.x, alice.y = room_location(alice.room_number), 64, 280
    bob.location, bob.x, bob.y = alice.location, 80, 280
    world.player.location = carol.location = "hallway:1"
    world.player.x, world.player.y = door_point(alice.room_number)
    from simulation.maps import clamp_point
    carol.x, carol.y = clamp_point(carol.location, (100, 212))
    start_approach(world, alice, knock_room=alice.room_number)
    app = conversation_application(world)
    app.requests.submit = lambda *args, **kwargs: True
    app.conversations.open_player_dialogue(alice)
    app.conversations.submit(alice, "I remember a hidden letter.")
    request = latest_player_request(app)
    response = ActionResponse(action="SAY", reply="I hear what you are telling me.")
    accepted = accept_resident_reply(world, request, response, None, (),
                                     visible=True, record_open=True)
    observe_active_conversations(world)
    return dict(acceptance=asdict(accepted), observation=state(world))


def travel_past_conversations():
    from simulation.maps import clamp_point
    world = world_case()
    alice, bob, carol, dana, evan, fay, gina = world.npcs
    carol.location, carol.x, carol.y = "room:7", 64, 280
    for actor in (dana, evan):
        actor.location = "hallway:1"
        actor.x, actor.y = clamp_point(actor.location, (actor.x, 212))
    for actor in (fay, gina):
        actor.location = "hallway:2"
        actor.x, actor.y = clamp_point(actor.location, (actor.x, 212))
    for first, second in ((alice, bob), (dana, evan), (fay, gina)):
        meeting = world.start_conversation(first, second, "Constructed conversation on the route")
        meeting.arrived = True
        snapshot = meeting.snapshot(world.tree, world.npcs)
        meeting.set_response(resident_response(snapshot, ["I would like to wait here.",
            "I will wait here too.", "We can take our time.", "I agree."]), reading=True, dialogue_validation=False)
    start_journey(carol, "garden", (100, 280))
    rows = []
    for _ in range(8):
        if carol.journey:
            update_journey(carol, 10)
            rows.append(dict(location=carol.location, accounts=accounts(world)[carol.name]))
    return dict(transitions=rows, final=state(world))


def retained_requests():
    import review_model
    rows = []
    for label, world, meeting in review_model.scenarios():
        meeting.arrived = True
        snapshot = meeting.snapshot(world.tree, world.npcs)
        if snapshot.get("request_kind") == "conversation":
            snapshot = resident_state(snapshot)
        rows.append(dict(label=label, snapshot=snapshot, prepared=llm.prepare_request("", snapshot)))
    return rows


def observations():
    rows = dict(provider_called=False, speech_source="Constructed review inputs only.")
    for case in (privacy_and_sources, travel_and_eating, handoff_and_refusal, failed_and_unviewed, through_door,
                 travel_past_conversations, retained_requests):
        try:
            rows[case.__name__] = case()
        except Exception as exc:
            rows[case.__name__] = dict(diagnostic=type(exc).__name__, detail=str(exc))
    rows["retained_conversation_reviews"] = effect_observations()
    return rows


if __name__ == "__main__":
    output = Path(__file__).parent / "artifacts" / "area_observation_review.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(observations(), ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(output)
