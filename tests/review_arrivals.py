"""Constructed arrival conversations and provider inputs for human inspection.

No provider calls or expected-output gates. Scripted replies are review inputs only.
"""

import json
from pathlib import Path

from conversation_cases import make_world, capture_world, resident_response, resident_state, approach_welcome
from review_garden_conflict import response as conflict_response
from simulation.autonomy import arrival_greeter, awaiting_arrival_greeting
from simulation.area_knowledge import familiarity
from dialogue.models import ResidentTurnResponse, OpinionDirection, EscalationChoice
from simulation.social.relationships import confrontation_topic
from simulation.social.records import claim_by_id
from persistence.snapshots import restore_simulation
from dialogue import validation as dialogue_validation
from ai import generation as llm


def exchange(snapshot, texts):
    stages = []

    def request(state):
        row = dict(kind=state["request_kind"], index=state.get("turn_index"),
                   speaker=state.get("speaker_role"))
        if state["request_kind"] == "resident_turn":
            prepared = llm.prepare_request("", state)
            row.update(familiarity=state["speaker"]["area_knowledge"].get("familiarity"),
                       task=state["task"], instruction=prepared.system_instruction,
                       preceding=state["preceding_turns"])
            result = ResidentTurnResponse(parts=[dict(text=texts[state["turn_index"]])])
        elif state["request_kind"] == "resident_assessment":
            result = dialogue_validation.fallback_assessment(snapshot, state)
        else:
            result = OpinionDirection(change="unchanged")
        stages.append(row)
        return llm.validate_response(result.model_dump_json(), state)

    result = llm._resident_exchange(snapshot, request, lambda *args: None, lambda *args: None)
    return result, dict(stages=stages, response=result.model_dump())


def kill_judy(world):
    judy, attacker = world.npcs[:2]
    for index, actor in enumerate((judy, attacker)):
        actor.location = "garden"
        actor.x, actor.y = 420 + index * 35, 350
        actor.journey = None
        actor.resume_pending = False
    attacker.remember_opinion(judy.id, -100, "I resent your refusal to share an apple.")
    event = world.publish("food_refused", (attacker, judy), f"{judy.name} refused {attacker.name}'s request for an apple.")
    fact = next(f for f in world.facts if f.source_id == event.id)
    claim = next(b.claim_id for b in attacker.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    meeting = world.start_conversation(attacker, judy, confrontation_topic(attacker, claim),
                                       purpose="confrontation", focus_claim_id=claim)
    for actor in (attacker, judy):
        actor.x, actor.y = actor.destination
        actor.destination = None
    meeting.update(0)
    meeting.snapshot(world.tree, world.npcs)
    result = conflict_response(meeting, ["You refused my request for an apple. Why?", "I meant what I said.",
                                         "I still resent your answer.", "Then leave me alone."],
        attack=EscalationChoice(action="leave", target_id=judy.id, grievance_id=claim, evidence=""))
    meeting.set_response(result, reading=True, dialogue_validation=False)
    meeting.update(0)
    attacker.resume_activity(world)
    return dict(living=[p.name for p in world.npcs], archived=[p.name for p in world.archived],
                greeter=arrival_greeter(world).name if arrival_greeter(world) else None)


def arrival(world):
    world.next_day()
    return world.npcs[-1]


def observations():
    rows = {}
    world = make_world("Judy Judge", "Liam Hill", "Nora Dale")
    newcomer = arrival(world)
    judy = arrival_greeter(world)
    rows["before_welcome"] = familiarity(newcomer)
    restored = restore_simulation(capture_world(world))
    rows["pending_welcome_after_restore"] = familiarity(restored.npc_by_id(newcomer.id))
    meeting = approach_welcome(world)
    snapshot = meeting.snapshot(world.tree, world.npcs)
    result, rows["authored_welcome"] = exchange(snapshot, {
        1: "I remember the elevator, but I don't understand why I was brought here.",
        2: "I don't know what brought us here either. You can use the garden exit on the first floor when you want to go outside.",
        3: "I can find my way to the garden. I still need a moment to take this in."})
    meeting.set_response(result, reading=True)
    rows["accepted_welcome"] = dict(transcript=meeting.record.transcript,
        familiarity=familiarity(newcomer), awaiting=awaiting_arrival_greeting(newcomer, world),
        promises=len(world.promises), disclosures=len(world.disclosures))
    meeting.finish(world.tree)
    for actor in (judy, newcomer):
        actor.resume_activity(world)
    rows["death_after_welcome"] = kill_judy(world)
    rows["welcomed_resident_after_death"] = familiarity(newcomer)
    restored = restore_simulation(capture_world(world))
    rows["welcomed_resident_after_death_restore"] = familiarity(restored.npc_by_id(newcomer.id))

    newcomer = arrival(world)
    rows["unguided_arrival"] = dict(room=newcomer.room_number, arrival_day=newcomer.arrival_day,
        greeter=arrival_greeter(world), reserved=awaiting_arrival_greeting(newcomer, world),
        conversation=newcomer.conversation, familiarity=familiarity(newcomer))
    restored = restore_simulation(capture_world(world))
    rows["unguided_arrival_after_restore"] = familiarity(restored.npc_by_id(newcomer.id))
    partner = world.npcs[0]
    partner.location = newcomer.location
    partner.x, partner.y = newcomer.x + 50, newcomer.y
    partner.cooldowns.clear()
    partner.resume_pending = False
    meeting = world.start_conversation(newcomer, partner, "Talk after arriving without a welcome", origin="autonomous")
    for actor in (newcomer, partner):
        actor.x, actor.y = actor.destination
        actor.destination = None
    meeting.update(0)
    snapshot = meeting.snapshot(world.tree, world.npcs)
    result, rows["unguided_exchange"] = exchange(snapshot, {
        0: "I woke up in an elevator. I don't understand how I got here.",
        1: "I don't know why we're here either. Do you know how to get to the garden?",
        2: "The garden exit is on the first floor, across the bridge. I can find my way there.",
        3: "All right. I could use some company outside."})
    meeting.set_response(result, reading=True)
    rows["unguided_after_speaking"] = familiarity(newcomer)
    restored = restore_simulation(capture_world(world))
    rows["unguided_after_speaking_restore"] = familiarity(restored.npc_by_id(newcomer.id))
    meeting.finish(world.tree)
    for actor in (newcomer, partner):
        actor.resume_activity(world)

    # Inspect the same first-turn rule when a resident or the python speaks first.
    latest = arrival(world)
    for label, other in (("resident_first", partner), ("snake_first", world.snake)):
        other.location = latest.location = "garden"
        other.x, other.y, latest.x, latest.y = 420, 350, 460, 350
        other.resume_pending = latest.resume_pending = False
        other.cooldowns.clear()
        latest.cooldowns.clear()
        meeting = world.start_conversation(other, latest, "Meet a newcomer", origin="autonomous")
        meeting.arrived = True
        snapshot = meeting.snapshot(world.tree, world.npcs)
        response = resident_response(snapshot, ["How are you holding up?", "I don't understand how I arrived here.",
            "Do you know the way to the garden?", "The garden exit is on the first floor."])
        rows[label] = [dict(index=index, familiarity=resident_state(snapshot, response, index=index, role="recipient")
                            ["speaker"]["area_knowledge"]["familiarity"]) for index in (1, 3)]
        meeting.cancel("End constructed input inspection.")

    # Player approaches start with a neutral listening cue; it must not consume the arrival reaction.
    from dialogue.history import ConversationRecord
    from constants import CONVERSATION_COMPLETED
    record = ConversationRecord(("You", latest.name), "Conversation with the player", CONVERSATION_COMPLETED,
                                participant_ids=[world.player.id, latest.id])
    record.add_turn(latest.name, "?", speaker_id=latest.id)
    world.history.append(record)
    rows["player_listening_cue"] = familiarity(latest)
    record.add_turn(latest.name, "I don't understand why I was brought here.", speaker_id=latest.id)
    rows["after_player_reply"] = familiarity(latest)
    return rows


if __name__ == "__main__":
    output = Path(__file__).parent / "artifacts" / "arrivals.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(observations(), indent=2, ensure_ascii=False), encoding="utf-8")
    print(output)
