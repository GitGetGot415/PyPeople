"""Offline conversation observations for individual kill cooldowns and interrupted partners."""

import json
from pathlib import Path

from review_player_killing import player_world
from review_player_retaliation import angry_world, meet, RecordedRoll
from review_player_conversations import make_app, arrive, frame, save
from review_garden_conflict import world_case, response
from simulation.player import end_interaction
from persistence.snapshots import restore_simulation
from simulation.social.relationships import confrontation_topic
from simulation.social.records import claim_by_id
from dialogue.models import ActionResponse, EscalationChoice
from application.conversation_results import accept_generated_dialogue
from ai import generation as llm
import pygame


def npc_kill(world, first, target):
    first.remember_opinion(target.id, -100, "I resent the earlier refusal.")
    event = world.publish("food_refused", (first, target), f"{target.name} refused {first.name}'s request for an apple.")
    fact = next(f for f in world.facts if f.source_id == event.id)
    grievance = next(b.claim_id for b in first.beliefs if claim_by_id(world, b.claim_id).fact_id == fact.id)
    meeting = world.start_conversation(first, target, confrontation_topic(first, grievance),
                                        purpose="confrontation", focus_claim_id=grievance)
    meeting.arrived = True
    meeting.snapshot(world.tree, world.npcs)
    result = response(meeting, ["Why did you refuse my request for an apple?", "I meant what I said.",
                                "I remain angry about that.", "Then leave me alone."],
                      attack=EscalationChoice(action="leave", target_id=target.id, grievance_id=grievance, evidence=""))
    meeting.set_response(result, reading=True, dialogue_validation=False)
    meeting.update(0)


def individual_cooldowns():
    world = world_case(7)
    first, first_victim, second, second_victim, third_victim, *others = world.npcs
    npc_kill(world, first, first_victim)
    rows = dict(first_killer_reason=world.killing_unavailable(first, second),
                other_killer_reason=world.killing_unavailable(second, second_victim))
    npc_kill(world, second, second_victim)
    world.mode = "player"
    for index, actor in enumerate(world.residents):
        actor.room_number = 1 if index == 0 else index + 2
    world.player.location, world.player.x, world.player.y = "garden", third_victim.x, third_victim.y
    world.paused = False
    rows["player_reason_after_npc_kills"] = world.player_killing_unavailable(third_victim)
    world.commit_player_killing(third_victim)
    rows["player_second_kill_reason"] = world.player_killing_unavailable(others[0])
    restored = restore_simulation(save(world))
    rows["same_phase_deaths"] = [(f.subject_id, f.object_id, f.day) for f in restored.facts if f.kind == "killing"]
    rows["restored_cooldowns"] = {actor.name: restored.last_killing_day_for(actor.id)
                                  for actor in (restored.npc_by_id(first.id), restored.npc_by_id(second.id), restored.player)}
    return rows


def fresh_murder_retaliation():
    world, accuser = angry_world(next_phase=False)
    rows = dict(before_approach=world.killing_unavailable(accuser, world.player))
    meet(world, accuser)
    restored = restore_simulation(save(world))
    rows.update(alive=restored.player.alive, mode=restored.mode, rolls=accuser.rng.draws,
                deaths=[(f.subject_id, f.object_id, f.day) for f in restored.facts if f.kind == "killing"])
    return rows


def partner_confrontation(kind):
    world = player_world()
    victim = world.npcs[0]
    partner = world.snake if kind == "snake" else world.npcs[1]
    partner.player_call_cooldown = 180
    partner.conversation_pause_remaining = 60
    meeting = world.start_conversation(partner, victim, "Talk together in the garden")
    for actor in (partner, victim):
        actor.x, actor.y = actor.destination
        actor.destination = None
    meeting.arrived = True
    meeting.snapshot(world.tree, world.npcs)
    world.player.x, world.player.y = victim.x, victim.y
    app = make_app()
    app._activate_simulation(world)
    app.game.dialogue.show(victim, meeting)
    app.sync_conversation_view()
    app.conversations.kill_resident(victim)
    app.present_conversation_events()
    rows = dict(old_meeting_active=meeting.active, forced_interaction=world.player_interaction.capture(),
                accuser=partner.name, call_cooldown=partner.player_call_cooldown)
    late = response(meeting, ["Hello there.", "Hello."])
    rows["late_old_reply"] = accept_generated_dialogue(meeting, late, None, [], [], reading=False, dialogue_validation=False)
    pending = restore_simulation(save(world))
    rows["saved_approach"] = pending.player_interaction.capture()
    app._activate_simulation(pending)
    restored_partner = pending.actor_by_id(partner.id)
    arrive(app)
    request = app.conversations.player_request(restored_partner)
    opening = ActionResponse(action="SAY", reply="You killed Ada. I saw it happen. Explain yourself.", end_conversation=False)
    accepted = llm.validate_response(opening.model_dump_json(), request.snapshot)
    app.conversations.accept_result(request.id, accepted, None, [], [], session_id=app.session_id)
    frame(app, 0)
    app.game.draw(app)
    pygame.image.save(app.window, str(Path(__file__).parent / "artifacts" / f"murder_partner_{kind}.png"))
    saved = restore_simulation(save(pending))
    rows["spoken"] = dict(panel_actor=app.game.dialogue.actor.name, turns=request.record.transcript,
                          source=request.snapshot["opening_account"],
                          saved_purpose=saved.record_by_id(request.record.id).purpose,
                          alive=saved.player.alive, outcomes=request.record.outcomes)
    app.requests.cancel_all()
    return rows


def furious_partner():
    world = player_world()
    victim, partner = world.npcs[:2]
    partner.player_opinion.opinion = -100
    partner.rng = RecordedRoll(.9)
    meeting = world.start_conversation(partner, victim, "Talk in the garden")
    meeting.arrived = True
    world.commit_player_killing(victim)
    rows = dict(accuser=world.player_interaction.npc_id)
    from simulation.player import update_interaction
    update_interaction(world, 1)
    saved = restore_simulation(save(world))
    rows.update(alive=saved.player.alive, mode=saved.mode, rolls=partner.rng.draws,
                deaths=[(f.subject_id, f.object_id, f.day) for f in saved.facts if f.kind == "killing"])
    return rows


def cooldown_partner():
    world = player_world()
    killer, previous_victim, victim = world.npcs[:3]
    npc_kill(world, killer, previous_victim)
    killer.resume_pending = False
    killer.conversation_return_remaining = killer.conversation_pause_remaining = 0
    killer.player_opinion.opinion = -100
    meeting = world.start_conversation(killer, victim, "Another conversation")
    meeting.arrived = True
    world.player.x, world.player.y = victim.x, victim.y
    world.commit_player_killing(victim)
    from simulation.player import update_interaction
    update_interaction(world, 1)
    source = world.record_by_id(world.player_interaction.record_id)
    restored = restore_simulation(save(world))
    return dict(alive=restored.player.alive, accuser=killer.name, outcomes=source.outcomes,
                interaction=restored.player_interaction.capture())


def main():
    pygame.display.init()
    pygame.font.init()
    output = Path(__file__).parent / "artifacts" / "murder_partners.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = {}
    scenarios = dict(individual_cooldowns=individual_cooldowns, fresh_murder=fresh_murder_retaliation,
                     resident_partner=lambda: partner_confrontation("resident"),
                     snake_partner=lambda: partner_confrontation("snake"), furious_partner=furious_partner,
                     cooldown_partner=cooldown_partner)
    for name, scenario in scenarios.items():
        try:
            rows[name] = scenario()
        except Exception:
            import traceback
            rows[name] = {"diagnostic": traceback.format_exc()}
    output.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    print(output)
    for name, row in rows.items():
        print(name, row.get("diagnostic", "Observations recorded for manual inspection."))
    pygame.quit()


if __name__ == "__main__":
    main()
