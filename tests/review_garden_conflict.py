"""Constructed conversation observations for human review; no provider or assertions."""

import json
from dataclasses import asdict
from pathlib import Path
from copy import deepcopy

from review_paths import ROOT, configure_imports

configure_imports()

from persistence.characters import load_character
from simulation.npc import NPC
from simulation.world import Simulation
from persistence.snapshots import capture_simulation, restore_simulation
from dialogue.models import ConversationResponse, ConversationTurn, ConversationPart, OpinionUpdate, EscalationChoice, DisclosureChoice, ActionResponse
from simulation.social.records import claim_by_id


def world_case(count=4):
    template = load_character(ROOT / "characters" / "judy.json")
    people = []
    for i, name in enumerate(("Ada", "Ben", "Cora", "Dev", "Eli", "Finn", "Gray")[:count]):
        character = deepcopy(template)
        character.update(Name=name, Opinions={}, Background="")
        people.append(NPC(character=character, id=f"review-{i}", display_name=name,
                          x=340 + i * 48, y=350))
    world = Simulation(people, assign_goals=False, mode="spectator")
    world.snake.x, world.snake.y = 620, 350
    return world


def snake_opening(text, subject="Ada"):
    """The python's account opening must accuse its subject; harvest-count inputs add one so counts stay observable."""
    return f"{text} That was selfish of {subject}."


def save(world):
    return capture_simulation(world, camera_offset=(0, 0), camera_zoom=1)


def observation(world):
    return dict(living=[n.name for n in world.npcs], archived=[dict(name=n.name, departure=n.departure,
        inventory=n.inventory, memories=[asdict(m) for m in n.memories]) for n in world.archived],
        stock=world.tree.fruit, day=world.day,
        cooldowns={actor.name: world.last_killing_day_for(actor.id) for actor in [world.player, *world.residents]},
        facts=[asdict(f) for f in world.facts], claims=[asdict(c) for c in world.claims],
        disclosures=[asdict(d) for d in world.disclosures], history=[asdict(r) for r in world.history],
        beliefs={a.name: [asdict(b) for b in a.beliefs] for a in world.actors},
        opinions={a.name: a.opinions for a in world.actors}, bodies=len(world.bodies))


def response(meeting, texts, *, attack=None, opinion=-100, disclosures=()):
    # The game rolls leave or attack from the committed view; -100 makes the attack certain, -60 or above rules it out.
    if meeting.grievance_id and not disclosures:
        disclosures = [DisclosureChoice(turn=0, claim_id=meeting.grievance_id, intent="share", listener_stance="believed")]
    return ConversationResponse(turns=[ConversationTurn(speaker="initiator" if i % 2 == 0 else "recipient",
        parts=[ConversationPart(text=text)]) for i, text in enumerate(texts)],
        initiator_opinion=OpinionUpdate(person=meeting.recipient.name, opinion=opinion, reason="I distrust that answer."),
        recipient_opinion=OpinionUpdate(person=meeting.initiator.name, opinion=-20, reason="I want space after this exchange."),
        escalation=attack, accepted_proposals=[], disclosures=list(disclosures), third_party_opinions=[], leverage=[])


def confrontation():
    world = world_case()
    first, target, friend, remote = world.npcs
    remote.location = "room:4"
    remote.x, remote.y = 64, 200
    first.remember_opinion(target.id, -90, "I resent the earlier refusal and want an explanation.")
    friend.remember_opinion(target.id, 80, "I value our friendship.")
    event = world.publish("food_refused", (first, target), f"{target.name} refused {first.name}'s request for an apple.")
    fact = next(f for f in world.facts if f.source_id == event.id)
    claim = next(b.claim_id for b in first.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    from simulation.social.relationships import confrontation_topic
    meeting = world.start_conversation(first, target, confrontation_topic(first, claim), purpose="confrontation", focus_claim_id=claim)
    for actor in (first, target):
        actor.x, actor.y = actor.destination
        actor.destination = None
    meeting.update(0)
    meeting.snapshot(world.tree, world.npcs)
    # The model's assessment always carries leave; the game then rolls leave or attack from the committed view.
    choice = EscalationChoice(action="leave", target_id=target.id, grievance_id=claim, evidence="")
    return world, meeting, choice


def conflict_review():
    world, meeting, choice = confrontation()
    rows = {"before_acceptance": observation(world)}
    meeting.dialogue.dialogue_state = "pending"
    unfinished = restore_simulation(save(world))
    rows["unfinished_restored_state"] = unfinished.npcs[0].conversation.dialogue.dialogue_state
    result = response(meeting, ["You refused my request for an apple. Why?", "I meant what I said.",
                      "I still resent your answer.", "Then leave me alone."], attack=choice)
    meeting.set_response(result, reading=True, dialogue_validation=False)
    rows["accepted_while_reading"] = observation(world)
    ready = save(world)
    from persistence.models import SimulationState
    cancelled = ready.model_dump(mode="json")
    next(r for r in cancelled["history"] if r["id"] == meeting.record.id)["status"] = "Cancelled"
    try:
        SimulationState.model_validate(cancelled)
        rows["cancelled_record_with_attack"] = "Parsed"
    except ValueError as exc:
        rows["cancelled_record_with_attack"] = str(exc)
    restored = restore_simulation(ready)
    rows["accepted_restored_decision"] = restored.npcs[0].conversation.escalation.model_dump()
    restored.npcs[0].conversation.update(0)
    rows["committed_restored"] = observation(restored)
    rows["committed_reloaded"] = observation(restore_simulation(save(restored)))
    meeting.update(0, reading=True)
    rows["still_reading"] = observation(world)
    meeting.update(0)
    meeting.update(0)
    rows["released_once"] = observation(world)
    from application.conversation_results import accept_generated_dialogue
    rows["late_worker_result"] = accept_generated_dialogue(meeting, result, None, [], [],
                                                         reading=False, dialogue_validation=False)
    rows["save_after_death"] = save(world).model_dump(mode="json")
    return rows


def peaceful_and_cancelled():
    rows = {}
    for label in ("peaceful", "cancelled", "stale_revision", "separated"):
        world, meeting, choice = confrontation()
        result = response(meeting, ["You refused my request for an apple. Why?", "I meant what I said.",
                                  "I can hear your explanation.", "I had only one apple and needed it."],
                          attack=choice, opinion=-30 if label == "peaceful" else -100)
        meeting.set_response(result, reading=True, dialogue_validation=False)
        if label == "cancelled":
            meeting.cancel("The meeting was interrupted before release.")
        elif label == "stale_revision":
            meeting.recipient.command_revision += 1
        elif label == "separated":
            meeting.recipient.location = "room:2"
        meeting.update(0)
        rows[label] = observation(world)
    return rows


def harvest_report():
    world = world_case()
    collector, listener = world.npcs[:2]
    listener.location, listener.x, listener.y = "room:2", 64, 200
    listener.character["Background"] = "I lost a blue locket before arriving."
    from simulation.social.information import remember_description
    remember_description(listener)
    collector.x, collector.y = world.tree.interaction_point
    world.harvest(collector, 3)
    listener.location, listener.x, listener.y = "garden", 480, 350
    fact = next(f for f in world.facts if f.kind == "harvest")
    claim = next(b.claim_id for b in world.snake.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    meeting = world.start_conversation(world.snake, listener, "Discuss a witnessed harvest", focus_claim_id=claim)
    for actor in (world.snake, listener):
        actor.x, actor.y = actor.destination
        actor.destination = None
    meeting.update(0)
    snapshot = meeting.snapshot(world.tree, world.npcs)
    from ai import generation as llm
    from ai import contracts as llm_contracts
    from dialogue import context as dialogue_context
    state = dialogue_context.resident_turn_snapshot(snapshot, llm._resident_draft())
    instruction, schema, payload = llm_contracts._request_context("", state, "")
    rows = {"speaker_view": payload, "schema": schema, "instruction": instruction}
    from dialogue.models import ResidentTurnResponse, AccountDisclosure
    rows["harvest_speech"] = {}
    for label, text in (("exact_with_stock_remaining", "Ada harvested three apples. That leaves one apple on the tree."),
                        ("without_count", "Ada picked apples from the tree.")):
        candidate = ResidentTurnResponse(parts=[ConversationPart(text=snake_opening(text))],
            disclosures=[AccountDisclosure(claim_id=claim, intent="share")])
        try:
            accepted = llm.validate_response(candidate.model_dump_json(), state)
            rows["harvest_speech"][label] = accepted.model_dump()
        except ValueError as exc:
            rows["harvest_speech"][label] = {"diagnostic": str(exc)}
    result = response(meeting, ["Ada harvested three apples. I wonder what that leaves for everyone else.",
        "Taking apples is allowed. I do not know what you imply.", "You can judge that for yourself.", "I will ask Ada directly."],
        opinion=0, disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share", listener_stance="believed")])
    meeting.set_response(result, reading=True, dialogue_validation=False)
    rows["reading"] = observation(world)
    restored = restore_simulation(save(world))
    restored.snake.conversation.update(0)
    rows["restored_finished"] = observation(restored)
    return rows


def depleted_harvest_reports():
    """Observe cumulative and unnumbered speech about separate one-apple pickups."""
    from ai import generation as llm
    from dialogue.context import resident_turn_snapshot
    from dialogue.validation import validate_speech_grounding
    from dialogue.models import ResidentTurnResponse, AccountDisclosure

    rows = {}
    for label in ("snake_to_collector", "snake_to_resident", "collector_to_resident"):
        world = world_case()
        collector, resident = world.npcs[:2]
        collector.x, collector.y = world.tree.interaction_point
        while world.tree.fruit:
            world.harvest(collector, 1)
        speaker = collector if label == "collector_to_resident" else world.snake
        listener = collector if label == "snake_to_collector" else resident
        fact = next(f for f in world.facts if f.kind == "harvest")
        claim = next(b.claim_id for b in speaker.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
        meeting = world.start_conversation(speaker, listener, "Discuss the depleted apple tree", focus_claim_id=claim)
        for actor in (speaker, listener):
            actor.x, actor.y = actor.destination
            actor.destination = None
        meeting.update(0)
        state = resident_turn_snapshot(meeting.snapshot(world.tree, world.npcs), llm._resident_draft())
        subject = "I" if speaker is collector else "You" if listener is collector else collector.name
        # Naming the empty apple tree alone does not tell the harvest; the act is told, just without a count.
        unnumbered = ("You took the apples, and now the apple tree has none."
                      if listener is collector else f"{subject} took all the apples from the tree.")
        cumulative = f"{subject} took all four apples from the tree. There are none left."
        row = dict(pickups=[asdict(f) for f in world.facts if f.kind == "harvest"],
                   carried_apples=collector.inventory.copy(), stock=world.tree.fruit,
                   account_focus=state["speaker"].get("account_focus"), speech={})
        for wording, text in (("without_count", unnumbered), ("cumulative_count", cumulative)):
            diagnostics = {}
            try:
                validate_speech_grounding(text, state)
                diagnostics["focus_only"] = text
            except ValueError as exc:
                diagnostics["focus_only"] = {"diagnostic": str(exc)}
            candidate = ResidentTurnResponse(parts=[ConversationPart(text=snake_opening(text, "you" if listener is collector else collector.name) if speaker is world.snake else text)],
                disclosures=[AccountDisclosure(claim_id=claim, intent="share")])
            try:
                diagnostics["with_disclosure"] = llm.validate_response(candidate.model_dump_json(), state).model_dump()
            except ValueError as exc:
                diagnostics["with_disclosure"] = {"diagnostic": str(exc)}
            row["speech"][wording] = diagnostics
        result = response(meeting, [unnumbered, "I can see the tree is empty.", cumulative,
            "We will have to think about how to share what we have."], opinion=0,
            disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share", listener_stance="believed")])
        meeting.set_response(result, reading=True)
        row["reading"] = observation(world)
        restored = restore_simulation(save(world))
        restored.participant_by_id(speaker.id).conversation.update(0)
        row["restored_finished"] = observation(restored)
        rows[label] = row
    return rows


def player_snake():
    from simulation.player import start_approach, update_interaction, end_interaction
    from simulation.player_story import player_question_opening
    from application.conversation_session import ConversationSession
    from simulation.interactions import PlayerRequest
    from application.conversation_results import accept_resident_reply
    world = world_case()
    world.mode = "player"
    for i, actor in enumerate(world.npcs):
        actor.room_number = 1 if i == 0 else i + 2
    world.player.location = "garden"
    world.player.x, world.player.y = 570, 350
    start_approach(world, world.snake)
    update_interaction(world, 1)
    record = player_question_opening(world, world.snake)
    session = ConversationSession(world, None, session_id="review", provider="ollama", api_key="", ollama_model="unused")
    snapshot = session.player_snapshot(world.snake, "What do you think of Ada?")
    from ai import generation as llm
    harvest_diagnostics = {}
    for label, text in (("python_collects", "I recently harvested an apple from the tree."),
                        ("python_witnesses", "I saw Ada take apples from the tree.")):
        candidate = ActionResponse(action="SAY", reply=text)
        try:
            harvest_diagnostics[label] = llm.validate_response(candidate.model_dump_json(), snapshot).model_dump()
        except ValueError as exc:
            harvest_diagnostics[label] = {"diagnostic": str(exc)}
    snapshot["_ownership_id"] = world.player_interaction.id
    request = PlayerRequest("review-reply", world.snake, snapshot, "What do you think of Ada?", record,
                            world.snake.command_revision, world.roster_revision)
    record.add_turn("You", request.message, speaker_id=world.player.id)
    outcome = accept_resident_reply(world, request, ActionResponse(action="SAY", reply="I have not heard enough to judge Ada."),
                                    None, [], visible=True, record_open=True)
    rows = {"accepted": asdict(outcome), "context": snapshot, "conversation": observation(world),
            "harvest_attribution": harvest_diagnostics}
    rows["restored"] = observation(restore_simulation(save(world)))
    end_interaction(world)
    rows["closed"] = observation(world)
    return rows


def repeated_harvest_world(*, listener_witness=False):
    world = world_case(count=7)
    collector, other, listener = world.npcs[:3]
    if not listener_witness:
        listener.location = "room:3"
    collector.x, collector.y = world.tree.interaction_point
    for _ in range(6):
        world.harvest(collector, 1)
    other.x, other.y = world.tree.interaction_point
    world.harvest(other, 1)
    listener.location = "garden"
    return world, collector, listener


def late_observer():
    """A resident outside for only the final pickup holds a separate, smaller harvest account."""
    world = world_case(count=7)
    collector, late = world.npcs[:2]
    late.location = "room:3"
    collector.x, collector.y = world.tree.interaction_point
    while world.tree.fruit > 1:
        world.harvest(collector, 1)
    late.location = "garden"
    world.harvest(collector, 1)
    return world, late.beliefs


def snake_harvest_attribution():
    from ai import generation as llm
    from constants import SNAKE_NAME
    from dialogue.context import resident_turn_snapshot
    from dialogue.rules import validate_snake_perspective
    from dialogue.models import ResidentTurnResponse, AccountDisclosure
    from simulation.social.information import witnessed_harvests

    world, collector, listener = repeated_harvest_world()
    fact = next(f for f in world.facts if f.kind == "harvest")
    claim = next(b.claim_id for b in world.snake.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    meeting = world.start_conversation(world.snake, listener, "Question the collector's generosity", focus_claim_id=claim)
    for actor in (world.snake, listener):
        actor.x, actor.y = actor.destination
        actor.destination = None
    meeting.update(0)
    snapshot = meeting.snapshot(world.tree, world.npcs)
    state = resident_turn_snapshot(snapshot, llm._resident_draft())
    rows = {"first_turn": asdict(llm.prepare_request("", state)), "speech": {}, "perspective": {}}
    for label, text in (("python_collects", "You might be interested in knowing that I recently harvested 1 apple from the tree."),
                        ("witnessed_majority", "Ada took six apples from the tree, while Ben took one. I call that greedy; what does it leave for you?"),
                        ("accurate_most", "Ada took most of the apples from the tree. Ben took one."),
                        ("no_forced_count", "Ada kept picking apples from the tree. I wonder how much she cares about anyone else.")):
        candidate = ResidentTurnResponse(parts=[ConversationPart(text=snake_opening(text))],
            disclosures=[AccountDisclosure(claim_id=claim, intent="share")])
        try:
            rows["speech"][label] = llm.validate_response(candidate.model_dump_json(), state).model_dump()
        except ValueError as exc:
            rows["speech"][label] = {"diagnostic": str(exc)}
    for label, role, text in (
            ("listener_adopts_error", "listener", "You've harvested an apple from the tree."),
            ("named_python_collects", "speaker", f"{SNAKE_NAME} harvested an apple from the tree."),
            ("collector_correctly_addressed", "speaker", "You took six apples from the tree."),
            ("human_collects", "listener", "I harvested six apples from the tree."),
            ("witness", "speaker", "I saw you harvest apples from the tree."),
            ("denial", "speaker", "I have never harvested an apple from the tree."),
            ("empty_harvest", "speaker", "I collected no apples from the tree."),
            ("quotation", "speaker", 'Ada said, "I harvested six apples from the tree."'),
            ("reported_mistake", "listener", "You claimed you harvested an apple, but you cannot collect fruit."),
            ("unrelated_collection", "speaker", "I collected evidence about who picked the apples."),
            ("hypothetical", "speaker", "If I harvested apples from the tree, you would be surprised.")):
        try:
            validate_snake_perspective(text, snake_role=role)
            rows["perspective"][label] = text
        except ValueError as exc:
            rows["perspective"][label] = {"diagnostic": str(exc)}
    texts = ["Ada took six apples from the tree; Ben took one. That looks greedy to me.",
             "I want to hear Ada's explanation before I judge her.",
             "The tree is empty now. I wonder whether she spared a thought for you.",
             "I will ask her about it myself."]
    meeting.set_response(response(meeting, texts, opinion=0,
        disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share", listener_stance="uncertain")]), reading=True)
    rows["reading"] = observation(world)
    restored = restore_simulation(save(world))
    restored.snake.conversation.update(0)
    rows["restored_finished"] = observation(restored)
    late_world, late_beliefs = late_observer()
    rows["limited_observer_totals"] = list(witnessed_harvests(late_world, late_beliefs).values())
    rows["listener_witnessed_totals"] = list(witnessed_harvests(world, listener.beliefs).values())
    world, collector, _ = repeated_harvest_world()
    world.snake.decision_remaining = 0
    world.snake.update(0.1)
    selected = world.snake.conversation
    rows["autonomous_choice"] = {"listener": selected.recipient.name, "topic": selected.topic,
                                 "focus": claim_by_id(world, selected.focus_claim_id).subject_id,
                                 "collector": collector.id}
    selected.cancel("Finish this constructed conversation observation.")
    world.next_day()
    from conversation_cases import approach_welcome
    approach_welcome(world).cancel("Finish the intervening welcome before inspecting the next harvest.")
    collector.resume_activity(world)
    collector.location = "garden"
    collector.x, collector.y = world.tree.interaction_point
    world.harvest(collector, 1)
    rows["totals_across_phases"] = list(witnessed_harvests(world, world.snake.beliefs).values())
    return rows


def harvest_framing_effects():
    from ai import generation as llm
    from dialogue.models import ThirdPartyOpinion
    from dialogue.context import resident_turn_snapshot
    from simulation.social.relationships import apply_opinion_effects

    rows = {}
    for label, witness in (("witness", True), ("nonwitness", False)):
        world, collector, listener = repeated_harvest_world(listener_witness=witness)
        fact = next(f for f in world.facts if f.kind == "harvest")
        claim = next(b.claim_id for b in world.snake.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
        meeting = world.start_conversation(world.snake, listener, "Discuss whether the collector was greedy", focus_claim_id=claim)
        for actor in (world.snake, listener):
            actor.x, actor.y = actor.destination
            actor.destination = None
        meeting.update(0)
        snapshot = meeting.snapshot(world.tree, world.npcs)
        result = response(meeting, ["Ada took six apples from the tree; Ben took one. That looks greedy to me.",
            "That makes me trust Ada less; I needed an apple too.",
            "I wonder whether she thought of you at all.", "I will ask her why she took so many."], opinion=0,
            disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share", listener_stance="believed")])
        result.third_party_opinions = [ThirdPartyOpinion(turn=1, claim_id=claim, subject_id=collector.id,
            delta=-1, reason="I distrust Ada's generosity after discussing how many apples she took.")]
        draft = llm._resident_draft()
        draft["turns"], draft["disclosures"] = result.turns[:1], result.disclosures
        state = resident_turn_snapshot(snapshot, draft)
        row = {"permitted_opinions": state["choices"]["third_party_opinions"],
               "before": listener.opinion_score(collector.id)}
        meeting.set_response(result, reading=True)
        apply_opinion_effects(listener)
        row["after"] = listener.opinion_score(collector.id)
        row["reading"] = observation(world)
        restored = restore_simulation(save(world))
        restored.snake.conversation.update(0)
        row["restored_finished"] = observation(restored)
        meeting.update(0)
        for actor in (world.snake, listener):
            actor.cooldowns.clear()
            actor.conversation_pause_remaining = actor.conversation_return_remaining = 0
        again = world.start_conversation(world.snake, listener, "Revisit the same account", focus_claim_id=claim)
        again.arrived = True
        repeated = response(again, [t.text for t in result.turns], opinion=0, disclosures=result.disclosures)
        repeated.third_party_opinions = result.third_party_opinions
        try:
            llm.validate_response(repeated.model_dump_json(), again.snapshot(world.tree, world.npcs))
            row["repeated_assessment"] = repeated.model_dump()
        except ValueError as exc:
            row["repeated_assessment"] = {"diagnostic": str(exc)}
        rows[label] = row
    return rows


def harvest_numeric_grounding():
    """Observe explicit counts against seven witnessed pickups and an empty tree."""
    from ai import generation as llm
    from dialogue.models import ResidentTurnResponse, AccountDisclosure
    from dialogue.context import resident_turn_snapshot
    from dialogue.validation import validate_speech_grounding

    world = world_case(count=7)
    collector, listener = world.npcs[:2]
    collector.x, collector.y = world.tree.interaction_point
    while world.tree.fruit:
        world.harvest(collector, 1)
    fact = next(f for f in world.facts if f.kind == "harvest")
    claim = next(b.claim_id for b in world.snake.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    prior = world.start_conversation(world.snake, collector, "Discuss the whole harvest", focus_claim_id=claim)
    prior.arrived = True
    prior.snapshot(world.tree, world.npcs)
    prior.set_response(response(prior, ["I saw you take all seven apples from the tree.", "I got there first.",
        "That leaves no apples on the tree for anyone else.", "I can decide whether to share."], opinion=0,
        disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share", listener_stance="believed")]), reading=False)
    world.snake.conversation_pause_remaining = world.snake.conversation_return_remaining = 0
    meeting = world.start_conversation(world.snake, listener, "Discuss the same harvest with another resident", focus_claim_id=claim)
    meeting.arrived = True
    snapshot = meeting.snapshot(world.tree, world.npcs)
    state = resident_turn_snapshot(snapshot, llm._resident_draft())
    rows = {"prepared": asdict(llm.prepare_request("", state)), "speech": {}, "complete_conversations": {},
            "earlier_conversation": asdict(prior.record)}
    cases = (
        ("invented_remainder", "You witnessed Ada harvest 1 apple from the tree, leaving 7 apples behind."),
        ("minimized_total", "Ada took only one apple from the tree."),
        ("correct_total_wrong_stock", "Ada took seven apples from the tree, leaving seven apples behind."),
        ("current_stock", "The tree has seven apples now."),
        ("correct_total_and_stock", "Ada took all seven apples from the tree. There are zero apples left."),
        ("without_numbers", "Ada took all the apples from the tree. The tree is empty."),
        ("individual_pickups", "Ada picked one apple at a time across seven pickups. The tree is empty."),
        ("lower_bound", "I saw Ada take at least one apple from the tree."),
        ("hypothetical", "If Ada took one apple, there would still be six apples on the tree."),
        # The python has no account of Ada's words, so the quoted count is attributed to the listener's remark.
        ("quotation", 'You said, "Ada picked one apple from the tree." The tree is empty now.'),
        ("past_stock", "The tree had seven apples before Ada's first pickup."),
        ("left_behind_word_order", "Ada left behind seven apples on the tree."),
        ("unnumbered_wrong_stock", "The tree still has apples."),
        ("weakened_full_stock", "Ada took most of the apples from the tree."),
        ("hypothetical_framing_of_actual_event", "I saw Ada harvest 7 apples from the tree, leaving none for others. You might wonder why someone would take most of the fruit, but that's what happened."),
        ("denied_full_stock", "Ada did not take all the apples."),
        ("pronoun_denial", "She didn't take all the apples."),
        ("qualitative_leftovers", "I saw Ada harvest 7 apples, leaving some for others."),
    )
    for label, text in cases:
        candidate = ResidentTurnResponse(parts=[ConversationPart(text=snake_opening(text))],
            disclosures=[AccountDisclosure(claim_id=claim, intent="share")])
        try:
            rows["speech"][label] = llm.validate_response(candidate.model_dump_json(), state).model_dump()
        except ValueError as exc:
            rows["speech"][label] = {"diagnostic": str(exc)}
        result = response(meeting, [text, "I want to hear Ada's explanation.",
            "You can decide what you think of her.", "I will talk to her about it."], opinion=0,
            disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share", listener_stance="believed")])
        try:
            rows["complete_conversations"][label] = llm.validate_response(result.model_dump_json(), snapshot).model_dump()
        except ValueError as exc:
            rows["complete_conversations"][label] = {"diagnostic": str(exc)}
    rows["followups"] = {}
    opening = "Ada took all seven apples from the tree. There are zero apples left."
    reply = "That seems unfair to everyone else."
    for label, text in (("weakened", "Ada took most of the apples from the tree."),
                        ("denial", "She didn't take all the apples."),
                        ("leftovers", "I saw Ada harvest 7 apples, leaving some for others."),
                        ("preserved_fact", "The entire stock went to Ada; no apples remain on the tree.")):
        result = response(meeting, [opening, reply, text, "I will talk to her about it."], opinion=0,
            disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share", listener_stance="believed")])
        draft = llm._resident_draft()
        draft["turns"], draft["disclosures"] = result.turns[:2], result.disclosures
        followup = resident_turn_snapshot(snapshot, draft)
        row = {}
        candidate = ResidentTurnResponse(parts=[ConversationPart(text=text)])
        try:
            row["individual_turn"] = llm.validate_response(candidate.model_dump_json(), followup).model_dump()
        except ValueError as exc:
            row["individual_turn"] = {"diagnostic": str(exc)}
        try:
            row["complete_conversation"] = llm.validate_response(result.model_dump_json(), snapshot).model_dump()
        except ValueError as exc:
            row["complete_conversation"] = {"diagnostic": str(exc)}
        rows["followups"][label] = row
    other_phase = deepcopy(state)
    other_phase["day"] += 1
    other_phase["environment"]["tree"]["fruit"] = 4
    rows["new_phase"] = {}
    for label, text in (("past_harvest_current_stock", "Ada harvested seven apples yesterday. The tree has four apples now."),
                        ("past_focus_invented_present_stock", "The tree has seven apples now.")):
        try:
            validate_speech_grounding(text, other_phase)
            rows["new_phase"][label] = text
        except ValueError as exc:
            rows["new_phase"][label] = {"diagnostic": str(exc)}
    collector_state = deepcopy(state)
    collector_state["speaker"]["actor_id"] = collector.id
    collector_state["speaker"]["name"] = collector.name
    collector_state["speaker"]["kind"] = "human resident"
    rows["carried_fruit"] = {}
    for text in ("I have seven apples left after visiting the tree.", "There are seven apples left in my bag.",
                 "I can give two carried apples to Ben, leaving some for others."):
        try:
            validate_speech_grounding(text, collector_state)
            rows["carried_fruit"][text] = text
        except ValueError as exc:
            rows["carried_fruit"][text] = {"diagnostic": str(exc)}
    from simulation.social.information import witnessed_harvests, harvest_account_view
    late_world, late_beliefs = late_observer()
    limited_account = deepcopy(state["speaker"]["account_focus"])
    limited_account["harvest_context"] = list(witnessed_harvests(late_world, late_beliefs).values())
    rows["limited_observer_account"] = harvest_account_view(limited_account, tree_stock=0,
                                                           current_time={"day": world.day})
    try:
        validate_speech_grounding("I like most fruit.", state)
        rows["unrelated_preference"] = "I like most fruit."
    except ValueError as exc:
        rows["unrelated_preference"] = {"diagnostic": str(exc)}
    from application.conversation_session import ConversationSession
    session = ConversationSession(world, None, session_id="review", provider="ollama", api_key="", ollama_model="unused")
    player_snapshot = session.player_snapshot(world.snake, "What happened to the apples?")
    rows["player_replies"] = {}
    for label, text in cases[:6]:
        candidate = ActionResponse(action="SAY", reply=text)
        try:
            rows["player_replies"][label] = llm.validate_response(candidate.model_dump_json(), player_snapshot).model_dump()
        except ValueError as exc:
            rows["player_replies"][label] = {"diagnostic": str(exc)}
    result = response(meeting, ["Ada took all seven apples from the tree. It is empty now.",
        "I want to hear Ada's explanation.", "You can decide what you think of her.", "I will talk to her about it."], opinion=0,
        disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share", listener_stance="believed")])
    meeting.set_response(result, reading=True)
    rows["reading"] = observation(world)
    restored = restore_simulation(save(world))
    restored.snake.conversation.update(0)
    rows["restored_finished"] = observation(restored)
    return rows



def retelling_and_cooldowns():
    from types import SimpleNamespace
    from dialogue.models import ThirdPartyOpinion
    from simulation.social.information import trim_information
    from simulation.social.relationships import regards_as_dangerous
    world, source, choice = confrontation()
    source.set_response(response(source, ["You refused my request for an apple. Why?", "I meant what I said.",
        "I remain angry about that.", "Then leave me alone."], attack=choice), reading=True, dialogue_validation=False)
    source.update(0)
    killer, friend, remote = world.npcs
    fact = next(f for f in world.facts if f.kind == "killing")
    witness_claim = next(b.claim_id for b in friend.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    friend.remember_opinion(killer.id, -90, "I am angry about Ben's killing.")
    revenge = world.start_conversation(friend, killer, "Ask about the killing", purpose="confrontation", focus_claim_id=witness_claim)
    revenge.arrived = True
    revenge.snapshot(world.tree, world.npcs)
    rows = {"same_phase_revenge": world.escalation_choices(revenge)}
    revenge.cancel("End this constructed eligibility inspection without spoken effects.")
    remote.location, remote.x, remote.y = "garden", 300, 350
    friend.resume_pending = killer.resume_pending = False
    meeting = world.start_conversation(friend, remote, "Share witnessed news", focus_claim_id=witness_claim)
    meeting.arrived = True
    meeting.snapshot(world.tree, world.npcs)
    result = response(meeting, ["Ada killed Ben. I saw it happen.", "I believe your account of Ada killing Ben.",
                               "I wanted you to know what I saw.", "I will be careful around Ada."],
                      opinion=0, disclosures=[DisclosureChoice(turn=0, claim_id=witness_claim, intent="share", listener_stance="believed")])
    result.third_party_opinions = [ThirdPartyOpinion(turn=1, claim_id=witness_claim, subject_id=killer.id,
        delta=-6, reason="I believe this report and am wary of Ada.")]
    meeting.set_response(result, reading=True, dialogue_validation=False)
    meeting.update(0)
    rows["first_report"] = observation(world)
    rows["listener_avoidance"] = regards_as_dangerous(remote, killer)
    second = world.start_conversation(world.snake, remote, "Discuss the same event again")
    second.arrived = True
    snake_claim = next(b.claim_id for b in world.snake.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    second.focus_claim_id = snake_claim
    second.snapshot(world.tree, world.npcs)
    replay = response(second, ["Ada killed Ben. I saw it happen.", "I have already heard that account.",
        "It is something to consider.", "I will keep my own judgment."], opinion=0,
        disclosures=[DisclosureChoice(turn=0, claim_id=snake_claim, intent="share", listener_stance="believed")])
    replay.third_party_opinions = [ThirdPartyOpinion(turn=1, claim_id=snake_claim, subject_id=killer.id, delta=-6,
        reason="I heard about the same death again.")]
    try:
        second.set_response(replay, reading=True, dialogue_validation=False)
        rows["repeated_assessment"] = "Accepted"
    except ValueError as exc:
        rows["repeated_assessment"] = str(exc)
    second.cancel("End the report inspection.")
    event = world.publish("food_refused", (killer, remote), f"{remote.name} refused {killer.name}'s request for an apple.")
    grievance_fact = next(f for f in world.facts if f.source_id == event.id)
    grievance = next(b.claim_id for b in killer.beliefs if claim_by_id(world, b.claim_id).fact_id == grievance_fact.id)
    killer.remember_opinion(remote.id, -90, "I resent the refusal.")
    potential = SimpleNamespace(initiator=killer, recipient=remote, purpose="confrontation", grievance_id=grievance,
                                information_context=None, food_confrontation=False)
    rows["killer_same_phase"] = world.escalation_choices(potential)
    from conversation_cases import approach_welcome
    for npc in world.npcs:
        npc.social = 65  # Keep this cooldown conversation review independent of starvation.
    world.next_day()
    approach_welcome(world).cancel("Finish the welcome before inspecting the killer's daily cooldown.")
    rows["killer_after_one_phase"] = world.escalation_choices(potential)
    world.next_day()
    approach_welcome(world).cancel("Finish the next welcome before inspecting the killer's cooldown.")
    rows["killer_after_two_phases"] = world.escalation_choices(potential)
    trim_information(world)
    rows["cooldowns_after_trimming"] = {actor.name: world.last_killing_day_for(actor.id) for actor in [world.player, *world.residents]}
    rows["restored_after_reports"] = observation(restore_simulation(save(world)))
    return rows


def archive_cleanup():
    from simulation.social.records import Promise, Goal
    from simulation.actions import PendingAction
    from dialogue.history import ConversationRecord
    from simulation.creations import Creation
    from constants import ART_SIZE
    world, meeting, choice = confrontation()
    killer, victim, friend, remote = world.npcs
    victim.inventory["fruit"] = 4
    record = ConversationRecord((victim.name, friend.name), "A retained apple agreement", "Finished",
                               participant_ids=[victim.id, friend.id])
    record.add_turn(victim.name, "I promise to give you one apple by tomorrow.", speaker_id=victim.id)
    record.add_turn(friend.name, "I accept your promise of one apple by tomorrow.", speaker_id=friend.id)
    world.history.append(record)
    world.promises.append(Promise("review-promise", victim.id, friend.id, record.id, world.day, world.day + 1))
    victim.goal = Goal("review-goal", "help_with_apple", friend.id, "Give Cora an apple", "I want to help.",
                       "Offer an actual apple.", "Respect refusal.", world.day, world.day + 1)
    work = Creation(id="review-owned-work", job_id="review-owned-job", creator_id=victim.id, owner_id=victim.id,
        title="Garden", kind="art", day=world.day,
        payload={"pixels": [[0] * ART_SIZE for _ in range(ART_SIZE)]})
    world.creations.append(work)
    world.pending_actions.append(PendingAction(friend.id, "TALK_TO_NPC", friend.command_revision,
                                                target_id=victim.id, record=record.id))
    # Re-capture the newly arranged commitments before accepting a generated reply.
    meeting.snapshot(world.tree, world.npcs)
    meeting.set_response(response(meeting, ["You refused my request for an apple. Why?", "I meant what I said.",
        "I still resent that answer.", "Then leave me alone."], attack=choice), reading=True, dialogue_validation=False)
    meeting.update(0)
    restored = restore_simulation(save(world))
    return dict(after=observation(restored), promises=[asdict(p) for p in restored.promises],
                accepted_actions=[asdict(a) for a in restored.pending_actions], works=[w.model_dump() for w in restored.creations],
                victim_goal=asdict(restored.archived[0].goal))


def protected_population():
    world = world_case(count=2)
    first, target = world.npcs
    first.remember_opinion(target.id, -95, "I resent the earlier refusal.")
    event = world.publish("food_refused", (first, target), "Ben refused Ada's request for an apple.")
    fact = next(f for f in world.facts if f.source_id == event.id)
    claim = next(b.claim_id for b in first.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    meeting = world.start_conversation(first, target, "Ask about the refusal", purpose="confrontation", focus_claim_id=claim)
    meeting.arrived = True
    return {"population": world.population, "choices": meeting.snapshot(world.tree, world.npcs)["escalation_choices"]}


def resource_speech():
    from simulation.activity import Behavior
    world = world_case()
    world.mode = "player"
    for i, actor in enumerate(world.npcs):
        actor.room_number = 1 if i == 0 else i + 2
    world.player.location = "garden"
    world.player.x, world.player.y = world.tree.interaction_point
    world.harvest(world.player, 2)
    first, second = world.npcs[:2]
    first.begin_activity(Behavior.GO_TO_TREE, world, world.tree.id, "A requested tree visit", owner="player_task")
    first.update(10, world.tree)
    rows = {"after_visit": {"stock": world.tree.fruit, "resident_inventory": first.inventory.copy(),
                            "player_inventory": world.player.inventory.copy()}}
    world.harvest(first, world.tree.fruit)
    meeting = world.start_conversation(first, second, "Discuss the actual apples and stock")
    for actor in (first, second):
        actor.x, actor.y = actor.destination
        actor.destination = None
    meeting.update(0)
    snapshot = meeting.snapshot(world.tree, world.npcs)
    result = response(meeting, ["I collected two apples from the tree.", "The tree is empty now.",
                              "I can keep these apples for later.", "That sounds sensible."], opinion=0)
    result.initiator_opinion.reason = "I appreciated the practical discussion."
    result.recipient_opinion.reason = "I understand the situation."
    meeting.set_response(result, reading=False)
    rows["speaker_inventory"] = snapshot["initiator"]["inventory"]
    rows["tree_stock_in_speech_context"] = snapshot["initiator"]["tree_fruit"]
    rows["accepted"] = observation(world)
    rows["restored"] = observation(restore_simulation(save(world)))
    return rows

def main():
    rows = {}
    for name, scenario in (("harvest_report", harvest_report), ("depleted_harvest_reports", depleted_harvest_reports),
                           ("snake_harvest_attribution", snake_harvest_attribution),
                           ("harvest_framing_effects", harvest_framing_effects),
                           ("harvest_numeric_grounding", harvest_numeric_grounding),
                           ("conflict", conflict_review),
                           ("peaceful_and_cancelled", peaceful_and_cancelled), ("player_snake", player_snake),
                           ("retelling_and_cooldowns", retelling_and_cooldowns), ("archive_cleanup", archive_cleanup), ("protected_population", protected_population), ("resource_speech", resource_speech)):
        try:
            rows[name] = scenario()
        except Exception:
            import traceback
            rows[name] = {"diagnostic": traceback.format_exc()}
    output = Path(__file__).parent / "artifacts" / "garden_conflict.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    print(output)
    for name, row in rows.items():
        print(name, row.get("diagnostic", "Observations recorded for manual inspection."))


if __name__ == "__main__":
    main()
