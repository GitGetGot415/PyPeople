"""Offline observations of food conversations, interrupted commitments, and death knowledge.

Writes material for manual inspection; no providers or expected-result assertions.
"""

import json
import random
from dataclasses import asdict
from pathlib import Path

from conversation_cases import make_world, capture_world, resident_response
from dialogue import models as dialogue
from dialogue.context import resident_turn_snapshot
from ai import generation as llm
from simulation.activity import Behavior
from simulation.autonomy import donor_choice, food_priority, social_pair
from simulation.nutrition import daily_satisfaction_loss, starves_next_day
from simulation.social.records import Promise
from simulation.social.concerns import refresh_concern
from simulation.social.information import information_views
from persistence.snapshots import restore_simulation
from constants import EAT_SECONDS, GIFT_GIVE_SECONDS


OUTPUT = Path(__file__).parent / "artifacts" / "starvation" / "review.json"


def observe(world):
    saved = capture_world(world)
    restored = restore_simulation(saved)
    return dict(day=world.day,
        residents=[dict(name=n.name, satisfaction=n.social, fruit=n.inventory["fruit"],
                        activity=n.behavior.value, reason=n.reason, location=n.location,
                        next_day_loss=daily_satisfaction_loss(n.social), starves_next_day=starves_next_day(n))
                   for n in world.npcs],
        archived=[dict(name=n.name, departure=n.departure) for n in restored.archived],
        promises=[asdict(p) for p in world.promises],
        history=[dict(topic=r.topic, status=r.status, error=r.error, outcomes=r.outcomes,
                      turns=[asdict(t) for t in r.turns], transfers=[asdict(t) for t in r.transfers]) for r in world.history],
        death_facts=[asdict(f) for f in world.facts if f.kind in ("death", "killing")],
        beliefs={n.name: [asdict(b) for b in n.beliefs] for n in world.npcs},
        events=[asdict(event) for event in world.events[-15:]],
        restored_live=[n.name for n in restored.npcs],
        restored_promises=[asdict(p) for p in restored.promises],
        tree_fruit=world.tree.fruit)


def prepare_request(world, requester, donor):
    meeting = world.start_conversation(requester, donor, "Ask for food", purpose="food_request")
    meeting.arrived = True
    meeting.prepare_food_request()
    snapshot = meeting.snapshot(world.tree, world.npcs)
    request = resident_turn_snapshot(snapshot, llm._resident_draft())
    return meeting, snapshot, request


def food_requests():
    rows = {}
    for label, requester_value, donor_value, stock in (
            ("ordinary", 35, 70, 2), ("urgent", 15, 70, 2),
            ("critical", 8, 70, 2), ("donor_needs_last_apple", 8, 8, 1)):
        world = make_world("Requester", "Donor", "Alternative")
        requester, donor, alternative = world.npcs
        requester.social, donor.social, donor.inventory["fruit"] = requester_value, donor_value, stock
        alternative.social, alternative.inventory["fruit"] = 75, 2
        donor.preferences["generosity"] = 1
        world.tree.fruit = 0
        meeting, snapshot, request = prepare_request(world, requester, donor)
        response = resident_response(snapshot, ["Could you share an apple?", "I have considered your request."],
            handoff_thanks=[dialogue.ConversationPart(text="Thank you for the apple.")]
                if meeting.food_outcome == "accepted" else [])
        meeting.set_response(response, reading=True, dialogue_validation=False)
        row = dict(request=request, donor_choice=donor_choice(donor, requester), accepted=observe(world))
        meeting.update(0, reading=False)
        if donor.gift:
            donor.gift.update(GIFT_GIVE_SECONDS)
            donor.gift.finish()
            food_priority(requester, world)
            requester.update(EAT_SECONDS, world.tree)
        else:
            requester.resume_pending = False
            requester.decision_remaining = 0
            choice = social_pair(world, due={requester.id})
            row["next_request"] = dict(requester=choice[0].name, donor=choice[1].name, purpose=choice[2]) if choice else None
        row["after_request"] = observe(world)
        rows[label] = row
    return rows


def promise_survival_meal():
    world = make_world("Hungry", "Recipient")
    giver, receiver = world.npcs
    giver.social, giver.inventory["fruit"] = 8, 1
    meeting = world.start_conversation(giver, receiver, "Promise an apple")
    record = meeting.record
    meeting.cancel("Review arrangement: preserve a pending apple commitment.")
    giver.resume_pending = False
    giver.behavior = Behavior.REST
    giver.location = f"room:{giver.room_number}"
    world.promises.append(Promise("survival-promise", giver.id, receiver.id, record.id,
                                  world.day, world.day + 1, status="pending"))
    before = observe(world)
    food_priority(giver, world)
    giver.update(EAT_SECONDS, world.tree)
    return dict(before=before, after_meal=observe(world))


def death_during_conversation(*, indoors=False):
    world = make_world("Victim", "Witness", "Remote")
    victim, witness, remote = world.npcs
    victim.social, witness.social, remote.social = 8, 65, 65
    remote.location = f"room:{remote.room_number}"
    if indoors:
        victim.location = witness.location = f"room:{victim.room_number}"
    meeting = world.start_conversation(victim, witness, "An unfinished conversation")
    meeting.arrived = True
    meeting.snapshot(world.tree, world.npcs)
    before = observe(world)
    world.next_day()
    after = observe(world)
    after["bodies"] = world.bodies
    after["ownership"] = {actor_id: list(entries) for actor_id, entries in world.reservations._actors.items()}
    refresh_concern(witness)
    after["witness_concern"] = asdict(witness.current_concern)
    # A remote listener learns only through an explicit accepted disclosure.
    witness.location = remote.location = "garden"
    witness.resume_pending = False
    witness.conversation_pause_remaining = witness.conversation_return_remaining = 0
    witness.cooldowns.clear()
    report = world.start_conversation(witness, remote, "Discuss the witnessed collapse")
    report.arrived = True
    snapshot = report.snapshot(world.tree, world.npcs)
    views = information_views(report.information_context, world)
    return dict(before=before, after=after, report_accounts=views,
                report_request=resident_turn_snapshot(snapshot, llm._resident_draft()))


def interrupted_food_commitments():
    rows = {}
    for label, donor_value, recipient_value, commit_first in (
            ("donor_now_needs_last_apple", 16, 65, False),
            ("recipient_dies_before_handoff", 65, 8, False),
            ("recipient_dies_after_handoff", 65, 8, True)):
        world = make_world("Witness", "Giver", "Recipient")
        witness, donor, recipient = world.npcs
        donor.social, recipient.social, witness.social = donor_value, recipient_value, 65
        donor.inventory["fruit"] = 1
        handoff = donor.give_items(recipient, "fruit", 1)
        world.history.append(handoff.record)
        handoff.arrived = True
        world.promises.append(Promise("death-promise", donor.id, recipient.id, handoff.record.id,
                                      world.day, world.day + 1, status="pending"))
        if commit_first:
            handoff.update(GIFT_GIVE_SECONDS)
        before = observe(world)
        world.next_day()
        handoff.update(GIFT_GIVE_SECONDS)
        rows[label] = dict(before=before, after=observe(world), handoff_error=handoff.record.error)
    return rows


def interrupted_player_reply():
    from types import SimpleNamespace
    from application.conversation_session import ConversationSession
    from dialogue.history import ConversationRecord
    from simulation.interactions import PlayerRequest
    from simulation.player import start_approach
    world = make_world("Victim", "Witness")
    victim, witness = world.npcs
    victim.social, witness.social = 8, 65
    world.player.x, world.player.y = victim.x, victim.y
    interaction = start_approach(world, victim)
    interaction.arrive()
    record = ConversationRecord(("You", victim.name), "A pending player reply", "Waiting for reply",
                                participant_ids=[world.player.id, victim.id])
    world.history.append(record)
    interaction.record_id = record.id
    request = PlayerRequest("starvation-pending", victim, {"_ownership_id": interaction.id}, "How are you?", record,
                            victim.command_revision, world.roster_revision)
    victim.player_reply.start(request.id)
    cancelled = []
    session = ConversationSession(world, SimpleNamespace(cancel=lambda *args: cancelled.append(args)),
        session_id=1, provider="ollama", api_key="", ollama_model="", voice_rewrites=False)
    session.player_requests[request.id] = request
    session.next_day()
    return dict(after=observe(world), remaining_requests=list(session.player_requests),
                cancelled_requests=cancelled, player_interaction=world.player_interaction)


def dying_welcome():
    from conversation_cases import approach_welcome
    world = make_world()
    for npc in world.npcs:
        npc.social = 65
    world.next_day()
    meeting = approach_welcome(world)
    meeting.initiator.social = meeting.recipient.social = 8
    before = observe(world)
    world.next_day()
    return dict(before=before, after=observe(world), welcome_status=meeting.record.status)


def daily_food_context():
    rows = {}
    for value in (100, 81, 80.5, 80, 61, 60.5, 60, 41, 40.5, 40, 21, 20.5, 20, 8.1, 8, 1):
        world = make_world("Resident", "Partner")
        resident = world.npcs[0]
        resident.social = value
        resident.inventory["fruit"] = 0
        before = resident.snapshot(world.tree)
        world.next_day()
        rows[str(value)] = dict(food_context_before=before,
            satisfaction_after=resident.social, departure=resident.departure,
            restored_archived=[n.name for n in restore_simulation(capture_world(world)).archived])
    return rows


if __name__ == "__main__":
    random.seed(43)
    rows = {}
    for name, scenario in (("requests", food_requests), ("survival_meal", promise_survival_meal),
                           ("outdoor_death", death_during_conversation),
                           ("indoor_death", lambda: death_during_conversation(indoors=True)),
                           ("interrupted_commitments", interrupted_food_commitments),
                           ("interrupted_player_reply", interrupted_player_reply),
                           ("dying_welcome", dying_welcome),
                           ("daily_food_context", daily_food_context)):
        try:
            rows[name] = scenario()
        except Exception as exc:
            rows[name] = dict(error=type(exc).__name__, detail=str(exc))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(OUTPUT)
