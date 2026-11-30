"""Offline observations of conversations interrupted by player killings and later witness accounts."""

import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from review_garden_conflict import world_case, confrontation, response, save
from simulation.world import Simulation
from persistence.snapshots import restore_simulation
from dialogue.history import ConversationRecord
from application.conversation_session import ConversationSession
from dialogue.models import DisclosureChoice, ThirdPartyOpinion
from simulation.interactions import PlayerRequest
from simulation.player import start_approach
from simulation.social.relationships import regards_as_dangerous
from simulation.social.records import claim_by_id


def player_world():
    people = world_case(6).npcs
    for npc in people:
        npc.room_number = 0
    world = Simulation(people, assign_goals=False, mode="player")
    world.player.location, world.player.x, world.player.y = "garden", 350, 350
    world.paused = False
    return world


def views(world):
    return {actor.name: dict(player_opinion=asdict(actor.player_opinion),
                             dangerous_player=regards_as_dangerous(actor, world.player))
            for actor in world.actors}


def witness_accounts():
    world = player_world()
    victim, friend, neutral, enemy, remote, other = world.npcs
    friend.remember_opinion(victim.id, 80, "We are friends.")
    enemy.remember_opinion(victim.id, -90, "I strongly dislike them.")
    remote.location, remote.x, remote.y = "room:6", 64, 200
    world.commit_player_killing(victim)
    rows = dict(witness_views=views(world), death=victim.departure,
                same_phase_other_kill=world.player_killing_unavailable(other),
                restored_views=views(restore_simulation(save(world))))
    claim = next(b.claim_id for b in friend.beliefs
                 if next(f for f in world.facts if f.id == claim_by_id(world, b.claim_id).fact_id).kind == "killing")
    remote.location, remote.x, remote.y = "garden", 500, 350
    meeting = world.start_conversation(friend, remote, "Tell someone what the player did", focus_claim_id=claim)
    meeting.arrived = True
    meeting.snapshot(world.tree, world.npcs)
    result = response(meeting, ["The player killed Ada. I saw it happen.", "I believe you. That is awful.",
                               "I wanted you to know.", "I will be careful around the player."],
                      opinion=0, disclosures=[DisclosureChoice(turn=0, claim_id=claim, intent="share",
                                                               listener_stance="believed")])
    result.third_party_opinions = [ThirdPartyOpinion(turn=1, claim_id=claim, subject_id=world.player.id,
                                                    delta=-10, reason="I believe this account of the killing.")]
    meeting.set_response(result, reading=True, dialogue_validation=False)
    meeting.update(0)
    rows.update(report_turns=[asdict(t) for t in meeting.record.turns], report_outcomes=meeting.record.outcomes,
                after_report=views(world), restored_after_report=views(restore_simulation(save(world))))
    return rows


def interrupted_player_reply():
    world = player_world()
    victim = world.npcs[0]
    interaction = start_approach(world, victim)
    interaction.arrive()
    record = ConversationRecord(("You", victim.name), "A pending player reply", "Waiting for reply",
                                participant_ids=[world.player.id, victim.id])
    world.history.append(record)
    interaction.record_id = record.id
    request = PlayerRequest("review-pending-reply", victim, {"_ownership_id": interaction.id}, "Hello", record,
                            victim.command_revision, world.roster_revision)
    victim.player_reply.start(request.id)
    cancelled = []
    requests = SimpleNamespace(cancel=lambda *args: cancelled.append(args), finish=lambda *args: None)
    session = ConversationSession(world, requests, session_id=1, provider="ollama", api_key="", ollama_model="",
                                  voice_rewrites=False, dialogue_validation=False)
    session.player_requests[request.id] = request
    session.open_view(victim)
    session.events.clear()
    session.kill_resident(victim)
    restored = restore_simulation(save(world))
    return dict(interrupted_record=asdict(record), cancelled_requests=cancelled,
                remaining_requests=list(session.player_requests), interaction=world.player_interaction,
                session_events=session.events, archived_after_restore=[n.name for n in restored.archived])


def interrupted_resident_conversation():
    world = player_world()
    victim, partner = world.npcs[:2]
    meeting = world.start_conversation(victim, partner, "An interrupted resident conversation")
    meeting.arrived = True
    meeting.snapshot(world.tree, world.npcs)
    world.commit_player_killing(victim)
    from application.conversation_results import accept_generated_dialogue
    late = response(meeting, ["Hello there.", "Hello."])
    accepted = accept_generated_dialogue(meeting, late, None, [], [], reading=False, dialogue_validation=False)
    restored = restore_simulation(save(world))
    return dict(record=asdict(meeting.record), late_result=str(accepted), active=meeting.active,
                partner_busy=partner.busy, archived_after_restore=[n.name for n in restored.archived])


def individual_npc_cooldowns():
    world, meeting, choice = confrontation()
    world.mode = "player"
    for index, npc in enumerate(world.npcs):
        npc.room_number = 1 if index == 0 else index + 2
    world.player.location, world.player.x, world.player.y = "garden", 350, 350
    world.paused = False
    result = response(meeting, ["Why did you refuse my request for an apple?", "I meant what I said.",
                                "I remain angry about that.", "Then leave me alone."], attack=choice)
    meeting.set_response(result, reading=True, dialogue_validation=False)
    world.player.x, world.player.y = world.npcs[2].x, world.npcs[2].y
    world.commit_player_killing(world.npcs[2])
    rows = {"npc_choices_after_player_kill": world.escalation_choices(meeting)}
    meeting.update(0)
    rows.update(npc_outcomes=meeting.record.outcomes, archived=[n.name for n in world.archived])
    world.next_day()
    rows["player_next_phase_reason"] = world.player_killing_unavailable(world.npcs[0])
    rows["restored_archived"] = [n.name for n in restore_simulation(save(world)).archived]
    other_world, other_meeting, other_choice = confrontation()
    other_meeting.set_response(response(other_meeting, ["Why did you refuse my request for an apple?", "I meant what I said.",
                                                       "I remain angry about that.", "Then leave me alone."],
                                                attack=other_choice), reading=True, dialogue_validation=False)
    other_meeting.update(0)
    other_world.mode = "player"
    other_world.player.location, other_world.player.x, other_world.player.y = "garden", 350, 350
    other_world.paused = False
    rows["player_reason_after_npc_kill"] = other_world.player_killing_unavailable(other_world.npcs[0])
    return rows


def indoor_conversation():
    world, meeting, choice = confrontation()
    for actor in (meeting.initiator, meeting.recipient):
        actor.location, actor.x, actor.y = "hallway:1", 100, 200
    return dict(npc_choices=world.escalation_choices(meeting),
                rule=world.killing_unavailable(meeting.initiator, meeting.recipient))


def conversation_controls():
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    import pygame
    from application.app import Application
    pygame.init()
    app = Application()
    app.provider = "ollama"
    rows = {}
    output = Path(__file__).parent / "artifacts"
    output.mkdir(parents=True, exist_ok=True)
    for label in ("garden", "indoors", "snake", "resident_initiator", "resident_recipient",
                  "resident_reading", "resident_paused", "snake_conversation"):
        world = player_world()
        app._activate_simulation(world)
        target = world.snake if label == "snake" else world.npcs[0]
        meeting = None
        if label == "indoors":
            world.player.location = target.location = "hallway:1"
            world.player.x, world.player.y = 200, 100
            target.x, target.y = 300, 100
        if label.startswith("resident_") or label == "snake_conversation":
            first, second = world.npcs[:2]
            if label == "snake_conversation":
                second = world.snake
            meeting = world.start_conversation(first, second, "A conversation interrupted from its Actions menu")
            meeting.arrived = True
            meeting.snapshot(world.tree, world.npcs)
            if label == "resident_reading":
                meeting.set_response(response(meeting, ["Hello there.", "Hello."], opinion=0),
                                     reading=True, dialogue_validation=False)
            else:
                app.conversation_requests[meeting.id] = meeting
            target = second if label == "resident_recipient" else first
            app.game.dialogue.show(target, meeting)
            world.paused = label == "resident_paused"
        else:
            interaction = start_approach(world, target)
            interaction.arrive()
            app.conversations.open_player_dialogue(target)
            app.present_conversation_events()
        app.game.location = world.player.location
        app.game.draw(app)
        app.game.handle_event(app, pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1,
                                                     pos=app.game.actions_button.rect.center))
        app.game.draw(app)
        pygame.image.save(app.window, str(output / f"kill_control_{label}.png"))
        row = dict(target=target.name, actions=app.game.actions.available(app),
                   menu_open=app.game.actions.menu)
        _, buttons = app.game.actions.layout(app)
        kill_button = next(button for button, value, _, _ in buttons if value == "kill")
        app.game.handle_event(app, pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1,
                                                     pos=kill_button.rect.center))
        row["confirmation"] = app.game.actions.menu
        row["alive_before_confirmation"] = target.alive
        if app.game.actions.menu == "confirm_kill":
            app.game.draw(app)
            _, buttons = app.game.actions.layout(app)
            confirm = next(button for button, value, _, _ in buttons if value == "confirm")
            app.game.handle_event(app, pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1,
                                                         pos=confirm.rect.center))
        app.game.draw(app)
        pygame.image.save(app.window, str(output / f"kill_result_{label}.png"))
        row.update(dialogue_open=app.game.dialogue.open, notice=app.game.save_message,
                   archived=[n.name for n in world.archived],
                   pending_conversations=list(app.conversation_requests),
                   interrupted_status=meeting.record.status if meeting else None,
                   archived_after_restore=[n.name for n in restore_simulation(save(world)).archived])
        rows[label] = row
        app.conversations.shutdown()
    pygame.quit()
    return rows


def main():
    rows = {}
    for scenario in (witness_accounts, interrupted_player_reply, interrupted_resident_conversation,
                     individual_npc_cooldowns, indoor_conversation, conversation_controls):
        try:
            rows[scenario.__name__] = scenario()
        except Exception:
            import traceback
            rows[scenario.__name__] = {"diagnostic": traceback.format_exc()}
    output = Path(__file__).parent / "artifacts" / "player_killing.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    print(output)
    for name, row in rows.items():
        print(name, row.get("diagnostic", "Observations recorded for manual inspection."))


if __name__ == "__main__":
    main()
