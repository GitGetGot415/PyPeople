"""Offline review of incoming calls, failed reply recovery, and accusation dialogue.

Exercises save and reload during a call, the handoff to a new caller after a failed
reply, and how accusation prompts, voice rewrites, and witness opinions reflect
what happened.
"""

import json
from dataclasses import asdict
from pathlib import Path

from review_player_conversations import make_app, arrange, arrive, frame, call, prepared_reply, save
from review_player_killing import player_world
from simulation.player import start_call, can_claim, call_reason
from simulation.player_records import PlayerCallReason
from persistence.snapshots import restore_simulation
from simulation.social.records import ConversationConcern, claim_by_id
from dialogue.models import ActionResponse
from ai.contracts import prepare_request
from ai.voice_rewrite import voice_rewrite_snapshot
from dialogue.rules import validate_killing_roles
from dialogue.identity import actor_catalog
from ai import generation as llm
import pygame


def incoming_approach():
    app = make_app()
    world, npc = arrange(app)
    start_call(world, npc, PlayerCallReason(key="review-approach", kind="gift", reference="fruit",
                                          reason="Offer one of my carried apples to the player."))
    phase = world.day
    world.next_day()
    rows = dict(claimed_stage=world.player_interaction.stage, requests_before_arrival=len(app.player_requests),
                phase_before=phase, phase_after=world.day, position_before=(npc.x, npc.y))
    frame(app, .1)
    rows.update(position_after=(npc.x, npc.y), requests_during_approach=len(app.player_requests))
    restored = restore_simulation(save(world))
    rows["restored_approach"] = restored.player_interaction.capture()
    arrive(app)
    request = app.conversations.player_request(npc)
    rows["arrival"] = dict(stage=world.player_interaction.stage, panel=app.game.dialogue.open,
                            generation_pending=npc.generation_pending, spoken_turns=len(request.record.turns))
    saved_pending = save(world)
    app.conversations.accept_result(request.id, prepared_reply(world), None, [], [], session_id=app.session_id)
    frame(app, .1)
    rows["spoken_and_held"] = dict(stage=world.player_interaction.stage, turns=request.record.transcript,
                                    selected=npc.selected, position=(npc.x, npc.y))
    app._activate_simulation(restore_simulation(saved_pending))
    frame(app, 0)
    rows["interruption_after_load"] = dict(generating=app.npcs[1].generation_pending,
        error=app.conversations.record.error, requests=len(app.conversations.player_requests),
        stage=app.simulation.player_interaction.stage)
    app.requests.cancel_all()
    return rows


def failed_reply_handoff():
    app = make_app()
    world, first = arrange(app)
    request = call(app, first)
    old_id = world.player_interaction.id
    app.conversations.accept_result(request.id, None, "Constructed bounded-correction failure.", [], [],
                                     session_id=app.session_id)
    frame(app, .1)
    rows = dict(error=request.record.error, panel_actor=app.game.dialogue.actor.name,
                physical_actor=world.player_interaction.npc_id, selected=first.selected,
                new_call_allowed=can_claim(world), saved_pending=restore_simulation(save(world)).player_interaction.pending_request)
    rows["failed_request"] = dict(generating=first.generation_pending, record_id=request.record.id)
    # Release the physical meeting without closing its panel, reproducing the old stale-view situation.
    app.conversations.end_player_conversation("Constructed external interruption.")
    second = world.npcs[2]
    second.location, second.x, second.y = "garden", 500, 300
    second.inventory["fruit"] = 3
    start_call(world, second, PlayerCallReason(key="review-second", kind="gift", reference="fruit",
                                              reason="Offer one of my carried apples to the player."))
    new_id = world.player_interaction.id
    app.game.close_dialogue()
    rows["dismiss_stale_panel"] = dict(old_interaction=old_id, new_interaction=new_id,
                                       retained_interaction=world.player_interaction.id if world.player_interaction else None,
                                       second_call=asdict(second.player_call) if second.player_call else None)
    arrive(app)
    rows["second_arrival"] = dict(panel_actor=app.game.dialogue.actor.name,
                                   panel_interaction=app.game.dialogue.interaction_id,
                                   physical_interaction=world.player_interaction.id)
    app.requests.cancel_all()
    return rows


def news_opening_and_rewrite():
    world = player_world()
    victim, witness = world.npcs[:2]
    world.commit_player_killing(victim)
    fact = next(f for f in world.facts if f.kind == "killing")
    claim = next(b.claim_id for b in witness.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    witness.current_concern = ConversationConcern("news", claim, 100)
    world.player.x, world.player.y = witness.x - 60, witness.y
    app = make_app()
    app._activate_simulation(world)
    reason = call_reason(world, witness)
    start_call(world, witness, reason)
    arrive(app)
    request = app.conversations.player_request(witness)
    prepared = prepare_request("", request.snapshot)
    rows = dict(reason=asdict(reason), system=prepared.system_instruction, messages=prepared.messages,
                proposed_replies=[])
    for text in ("You killed Ada. I saw it happen, and I want an explanation.",
                 "I harvested apples from the tree, and visiting is travel only.",
                 "I killed Ada to protect myself."):
        candidate = ActionResponse(action="SAY", reply=text, end_conversation=False)
        try:
            accepted = llm.validate_response(candidate.model_dump_json(), request.snapshot)
            diagnostic = accepted.reply
        except ValueError as exc:
            diagnostic = str(exc)
        rows["proposed_replies"].append(dict(text=text, diagnostic=diagnostic))
    pending = restore_simulation(save(world))
    app._activate_simulation(pending)
    frame(app, 0)
    rows["restored_focus"] = app.conversations.player_snapshot(pending.npc_by_id(witness.id)).get("opening_account")
    rows["restored_failure"] = dict(error=app.conversations.record.error,
        generating=pending.npc_by_id(witness.id).generation_pending,
        requests=len(app.conversations.player_requests))
    snake = world.snake.snapshot(world.tree, world.player.id)
    snake["player_id"] = world.player.id
    style = voice_rewrite_snapshot(ActionResponse(action="SAY", reply="The garden is a lovely place.",
                                                   end_conversation=False), snake)
    rows["rewrite_payload"] = prepare_request("", style).messages
    app.requests.cancel_all()
    return rows


def murder_relationships():
    rows = []
    for opinion in (30, 0, -40, -60, -100):
        world = player_world()
        victim, witness = world.npcs[:2]
        witness.remember_opinion(victim.id, opinion, "Constructed prior relationship.")
        world.commit_player_killing(victim)
        rows.append(dict(opinion_of_victim=opinion, opinion_of_killer=witness.player_opinion.opinion,
                         saved_opinion=restore_simulation(save(world)).npc_by_id(witness.id).player_opinion.opinion,
                         record_outcomes=world.record_by_id(victim.departure["conversation_id"]).outcomes))
    return {"relationships": rows}


def murder_actor_grounding():
    world = player_world()
    victim, speaker, listener = world.npcs[:3]
    catalog = actor_catalog(world)
    account = dict(subject_id=world.player.id, object_id=victim.id)
    rows = []
    for text in ("Player killed Ada.", "I killed Ada.", "You killed Ada.",
                 "I'm not proud, but I killed Ada.", "I did not kill Ada.",
                 "If I killed Ada, that would be wrong.", 'He said, "I killed Ada."'):
        try:
            validate_killing_roles(text, account, speaker.id, listener.id, catalog)
            diagnostic = "No role issue detected."
        except ValueError as exc:
            diagnostic = str(exc)
        rows.append(dict(text=text, diagnostic=diagnostic))
    return {"speech": rows}


def main():
    pygame.display.init()
    pygame.font.init()
    rows = {}
    for scenario in (incoming_approach, failed_reply_handoff, news_opening_and_rewrite,
                     murder_relationships, murder_actor_grounding):
        try:
            rows[scenario.__name__] = scenario()
        except Exception:
            import traceback
            rows[scenario.__name__] = {"diagnostic": traceback.format_exc()}
    output = Path(__file__).parent / "artifacts" / "player_call_recovery_and_accusations.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    print(output)
    for name, row in rows.items():
        print(name, row.get("diagnostic", "Observations recorded for manual inspection."))
    pygame.quit()


if __name__ == "__main__":
    main()
