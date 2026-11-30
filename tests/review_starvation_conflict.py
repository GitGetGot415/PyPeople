"""Offline food-confrontation observations for manual inspection; no providers or assertions."""

import json
import random
from dataclasses import asdict
from pathlib import Path

from conversation_cases import make_world, capture_world, resident_response, resident_state
from dialogue.models import EscalationChoice, ResidentGift, ConversationPart, AcceptedProposal, DisclosureChoice
from simulation.autonomy import food_priority, social_pair
from simulation.social.relationships import food_refusal, food_grievance
from simulation.social.information import confrontation_verdict
from persistence.snapshots import restore_simulation
from ai import generation as llm
from constants import GIFT_GIVE_SECONDS, EAT_SECONDS, FOOD_REQUEST_RETRY_SECONDS


OUTPUT = Path(__file__).parent / "artifacts" / "starvation_conflict" / "observations.json"


def world_case(*, satisfaction=8, opinion=-100):
    world = make_world("Hungry", "Holder", "Alternative", "Remote")
    hungry, holder, alternative, remote = world.npcs
    for npc in world.npcs:
        npc.social = 65
        npc.decision_remaining = 0
    hungry.social = satisfaction
    hungry.remember_opinion(holder.id, opinion, "I resent the earlier refusal.")
    holder.inventory["fruit"] = 3
    remote.location = f"room:{remote.room_number}"
    world.tree.fruit = 0
    world.publish("food_refused", (hungry, holder), "Holder refused Hungry's request for an apple.")
    hungry.cooldowns[holder.id] = FOOD_REQUEST_RETRY_SECONDS
    return world, hungry, holder, alternative, remote


def observe(world):
    restored = restore_simulation(capture_world(world))
    return dict(inventories={npc.name: npc.inventory.copy() for npc in [world.player, *world.residents]},
        satisfaction={npc.name: npc.social for npc in world.residents},
        opinions={npc.name: npc.opinions for npc in world.npcs},
        player_opinions={npc.name: asdict(npc.player_opinion) for npc in world.npcs},
        archived=[dict(name=n.name, departure=n.departure) for n in world.archived],
        facts=[asdict(f) for f in world.facts if f.kind in ("killing", "apples_taken", "apple_given", "apple_refused")],
        history=[dict(id=r.id, purpose=r.purpose, status=r.status, food_day=r.food_confrontation_day,
                      seized_apples=r.seized_apples, outcomes=r.outcomes, turns=[asdict(t) for t in r.turns],
                      transfers=[asdict(t) for t in r.transfers]) for r in world.history],
        promises=[asdict(p) for p in world.promises],
        restored_inventories={npc.name: npc.inventory.copy() for npc in [restored.player, *restored.residents]})


def start(world, hungry):
    choice = social_pair(world, due={hungry.id})
    if choice is None:
        raise RuntimeError("No social choice available in this arrangement.")
    first, second, purpose, topic, reason, opening, focus, goal = choice
    meeting = world.start_conversation(first, second, topic, purpose=purpose,
                                      opening_kind=opening, focus_claim_id=focus, goal_id=goal)
    for npc in (first, second):
        npc.x, npc.y = npc.destination
        npc.destination = None
    meeting.update(0)
    return meeting, meeting.snapshot(world.tree, world.npcs)


def choice_observations():
    rows = {}
    for label in ("critical_refusal", "urgent_only", "neutral_opinion", "alternative_donor", "tree_available",
                  "unknown_inventory", "all_donors_refused", "source_refused_someone_else"):
        world, hungry, holder, alternative, remote = world_case(
            satisfaction=15 if label == "urgent_only" else 8,
            opinion=0 if label == "neutral_opinion" else -100)
        if label == "alternative_donor":
            alternative.inventory["fruit"] = 2
        if label == "tree_available":
            world.tree.fruit = 1
            food_priority(hungry, world)
        if label == "unknown_inventory":
            # A known earlier refusal can be stale: selection cannot inspect the holder's stock.
            holder.inventory["fruit"] = 0
        if label == "all_donors_refused":
            alternative.inventory["fruit"] = 2
            world.publish("food_refused", (hungry, alternative), "Alternative refused Hungry's request.")
        if label == "source_refused_someone_else":
            hungry.beliefs = [b for b in hungry.beliefs if b.claim_id != food_refusal(hungry, holder)]
            world.publish("food_refused", (alternative, holder), "Holder refused Alternative's request.")
        choice = social_pair(world, due={hungry.id})
        row = dict(choice=dict(purpose=choice[2], target=choice[1].name, topic=choice[3]) if choice else None,
                   activity=hungry.behavior.value, before=observe(world))
        if choice and choice[2] == "confrontation":
            meeting, snapshot = start(world, hungry)
            row["food_confrontation"] = meeting.food_confrontation
            row["choices"] = world.escalation_choices(meeting)
            saved = restore_simulation(capture_world(world))
            row["restored_food_confrontation"] = saved.npcs[0].conversation.food_confrontation
            meeting.cancel("Cancelled for manual review of retry limits.")
            row["another_grievance_today"] = food_grievance(hungry, holder)
        rows[label] = row
    return rows


def completed_confrontations():
    rows = {}
    for label in ("refusal", "future_promise", "immediate_apple", "peaceful", "empty_target", "new_food_source"):
        world, hungry, holder, alternative, remote = world_case(opinion=0 if label == "peaceful" else -100)
        if label == "empty_target":
            holder.inventory["fruit"] = 0
        meeting, snapshot = start(world, hungry)
        effects = dict(escalation=EscalationChoice(action="leave", target_id=holder.id,
                       grievance_id=meeting.grievance_id, evidence=""),
                       disclosures=[DisclosureChoice(turn=0, claim_id=meeting.grievance_id,
                                                     intent="share", listener_stance="believed")])
        texts = ["You refused my apple request. I need an apple before tomorrow.", "I refused because I wanted to keep them.",
                 "I still need an apple now.", "I am keeping my apples."]
        if label == "future_promise":
            proposal = next(p for p in meeting.proposals if p.promisor_id == holder.id)
            texts[1:3] = ["I promise to give you one apple by tomorrow.", "I accept your promise of one apple by tomorrow."]
            effects["accepted_proposals"] = [AcceptedProposal(proposal_id=proposal.id, offer_turn=1, accept_turn=2)]
        if label == "immediate_apple":
            texts[1:3] = ["I offer you one apple now.", "Yes, I accept your apple."]
            effects.update(gift=ResidentGift(giver_id=holder.id, recipient_id=hungry.id,
                            item="fruit", quantity=1, offer_turn=1, accept_turn=2),
                           handoff_thanks=[ConversationPart(text="Thank you for the apple.")])
        response = resident_response(snapshot, texts, **effects)
        response.initiator_opinion.opinion = hungry.opinion_score(holder.id)
        before = observe(world)
        meeting.set_response(response, reading=True, dialogue_validation=False)
        row = dict(before=before, rolled=meeting.escalation.model_dump(), while_reading=observe(world),
                   initiator_request=resident_state(snapshot),
                   recipient_request=resident_state(snapshot, response, index=1, role="recipient"),
                   initiator_assessment=resident_state(snapshot, response, index=4, assessment=True, role="initiator"))
        if label == "refusal":
            restored = restore_simulation(capture_world(world))
            restored_meeting = restored.npcs[0].conversation
            restored_meeting.update(0, reading=False)
            row["restored_commit"] = observe(restored)
            restored_meeting.update(0, reading=False)
            row["restored_second_update"] = observe(restored)
        prepared = llm.prepare_request("", row["recipient_request"])
        row["prepared_recipient"] = prepared
        if label == "new_food_source":
            world.tree.fruit = 1
        meeting.update(0, reading=False)
        row["after_release"] = observe(world)
        if holder.gift:
            holder.gift.update(GIFT_GIVE_SECONDS)
            row["after_actual_handoff"] = observe(world)
            holder.gift.finish()
        if hungry.inventory["fruit"]:
            hungry.resume_pending = False
            food_priority(hungry, world)
            hungry.update(EAT_SECONDS, world.tree)
            row["after_eating"] = observe(world)
        rows[label] = row
    return rows


def player_killing_loot():
    world, hungry, holder, alternative, remote = world_case()
    world.player.location = holder.location
    world.player.x, world.player.y = holder.x, holder.y
    world.player.inventory["fruit"] = 0
    before = observe(world)
    world.commit_player_killing(holder)
    row = dict(before=before, after=observe(world))
    try:
        world.commit_player_killing(holder)
    except ValueError as error:
        row["repeat_attempt"] = str(error)
    row["after_repeat"] = observe(world)
    return row


def staged_apple_offer():
    from dialogue.context import resident_turn_snapshot
    from dialogue.validation import apply_resident_candidate
    from dialogue.models import ResidentTurnResponse, AccountDisclosure, AccountReaction, GiftOffer
    world, hungry, holder, alternative, remote = world_case()
    meeting, snapshot = start(world, hungry)
    draft = llm._resident_draft()
    stages = []
    texts = ["You refused me an apple. I need one before tomorrow.", "I offer you one apple now.",
             "Yes, I accept your apple.", "I will hand it to you when we finish talking."]
    for index, text in enumerate(texts):
        state = resident_turn_snapshot(snapshot, draft)
        effects = {}
        if index == 0:
            effects["disclosures"] = [AccountDisclosure(claim_id=meeting.grievance_id, intent="share")]
        if index == 1:
            effects["gift_offer"] = GiftOffer(recipient_id=hungry.id, item="fruit", quantity=1)
        if index == 2:
            effects["accept_gift"] = True
        reactions = [AccountReaction(disclosure_turn=r["disclosure_turn"], stance="believed")
                     for r in state["pending_reactions"]]
        candidate = ResidentTurnResponse(parts=[ConversationPart(text=text)], reactions=reactions, **effects)
        stage = dict(request=state, prepared=llm.prepare_request("", state), candidate=candidate.model_dump())
        try:
            draft = apply_resident_candidate(snapshot, draft, candidate, state)
            stage["accepted_gift"] = draft["gift"].model_dump() if draft["gift"] else None
        except Exception as error:
            stage["diagnostic"] = str(error)
            stages.append(stage)
            break
        stages.append(stage)
    return stages


def hungry_harvest_impressions():
    rows = {}
    for value in (65, 15, 8):
        world, hungry, holder, alternative, remote = world_case(satisfaction=value, opinion=0)
        world.tree.fruit = 3
        holder.x, holder.y = world.tree.interaction_point
        world.harvest(holder, 3)
        rows[str(value)] = dict(opinion=hungry.opinion_score(holder.id), reasons=hungry.opinions,
                               food_grievance=food_grievance(hungry, holder), state=observe(world))
    return rows


if __name__ == "__main__":
    random.seed(71)
    rows = {}
    for name, scenario in (("choices", choice_observations), ("confrontations", completed_confrontations),
                           ("player_killing", player_killing_loot), ("staged_apple_offer", staged_apple_offer),
                           ("hungry_harvest", hungry_harvest_impressions)):
        try:
            rows[name] = scenario()
        except Exception as exc:
            import traceback
            rows[name] = dict(error=type(exc).__name__, detail=str(exc), diagnostic=traceback.format_exc())
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(rows, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(OUTPUT)
