"""Offline observations of incoming accusations, player deaths and conversation continuity; no providers or assertions."""

import json
import random
from dataclasses import asdict
from pathlib import Path

from review_player_killing import player_world
from review_player_conversations import make_app, arrive, frame, save
from simulation.player import start_call, start_approach, update_interaction, call_reason, end_interaction
from persistence.snapshots import restore_simulation
from dialogue.history import ConversationRecord
from simulation.social.records import Promise, claim_by_id
from simulation.actions import PendingAction
from dialogue.models import ActionResponse
from ai.contracts import prepare_request
from simulation.social.information import trim_information
from ai import generation as llm
import pygame


class RecordedRoll(random.Random):
    def __init__(self, value):
        super().__init__(0)
        self.value, self.draws = value, []

    def random(self):
        self.draws.append(self.value)
        return self.value


def angry_world(opinion=-100, *, next_phase=True, roll=0.9):
    world = player_world()
    victim, accuser = world.npcs[:2]
    world.commit_player_killing(victim)
    if next_phase:
        world.next_day()
    accuser.player_opinion.opinion = opinion
    accuser.rng = RecordedRoll(roll)
    return world, accuser


def meet(world, accuser, *, incoming=True):
    if incoming:
        start_call(world, accuser, call_reason(world, accuser))
    else:
        start_approach(world, accuser)
    update_interaction(world, 1)


def describe(world, accuser):
    return dict(alive=world.player.alive, mode=world.mode, draws=accuser.rng.draws,
                interaction=world.player_interaction.capture() if world.player_interaction else None,
                deaths=[asdict(f) for f in world.facts if f.kind == "killing"],
                npc_last_killing_phase=world.last_killing_day_for(accuser.id), bodies=len(world.bodies))


def immediate_attack():
    world, accuser = angry_world()
    start_call(world, accuser, call_reason(world, accuser))
    rows = dict(kill_before_arrival=world.player_killing_unavailable(accuser))
    world.paused = True
    update_interaction(world, 1)
    rows["paused"] = dict(stage=world.player_interaction.stage, draws=accuser.rng.draws.copy())
    world.paused = False
    update_interaction(world, 1)
    rows["after_arrival"] = describe(world, accuser)
    restored = restore_simulation(save(world))
    rows["restored"] = dict(alive=restored.player.alive, mode=restored.mode,
                             npc_last_killing_phase=restored.last_killing_day_for(accuser.id),
                             attempt_another_kill=restored.killing_unavailable(restored.npcs[0], restored.npcs[1]))
    trim_information(world)
    rows["after_memory_trimming"] = dict(npc_last_killing_phase=world.last_killing_day_for(accuser.id),
                                        saved_mode=restore_simulation(save(world)).mode)
    return rows


def failed_roll_and_counterkill():
    world, accuser = angry_world(-61)
    meet(world, accuser)
    rows = dict(after_arrival=describe(world, accuser))
    world.begin_incoming_conversation(accuser, world.player_interaction)
    update_interaction(world, .1)
    rows["same_encounter_draws"] = accuser.rng.draws.copy()
    restored = restore_simulation(save(world))
    restored_accuser = restored.npc_by_id(accuser.id)
    restored_accuser.rng = RecordedRoll(0)
    update_interaction(restored, .1)
    restored.begin_incoming_conversation(restored_accuser, restored.player_interaction)
    rows["reload"] = dict(draws=restored_accuser.rng.draws, alive=restored.player.alive)
    world.commit_player_killing(accuser)
    rows["counterkill"] = dict(alive=world.player.alive, archived=[n.name for n in world.archived],
                               interaction=world.player_interaction,
                               saved_archived=[n.name for n in restore_simulation(save(world)).archived])
    return rows


def player_initiated():
    world, accuser = angry_world()
    meet(world, accuser, incoming=False)
    rows = dict(after_arrival=describe(world, accuser))
    world.commit_player_killing(accuser)
    rows["player_first_action"] = dict(alive=world.player.alive, archived=[n.name for n in world.archived],
                                       saved_mode=restore_simulation(save(world)).mode)
    return rows


def restricted_encounters():
    rows = {}
    for label in ("same_phase_retaliation", "indoors", "leave_after_miss", "no_believed_grievance"):
        world, accuser = angry_world(-61 if label == "leave_after_miss" else -100,
                                     next_phase=label != "same_phase_retaliation")
        if label == "indoors":
            from simulation.maps import clamp_point
            world.player.location = accuser.location = "hallway:1"
            world.player.x, world.player.y = clamp_point("hallway:1", (200, 100))
            accuser.x, accuser.y = clamp_point("hallway:1", (300, 100))
        if label == "no_believed_grievance":
            for belief in accuser.beliefs:
                if claim_by_id(world, belief.claim_id).subject_id == world.player.id:
                    belief.stance = "disbelieved"
            start_approach(world, accuser, incoming=True)
            update_interaction(world, 1)
        else:
            meet(world, accuser)
        rows[label] = describe(world, accuser)
        if label == "leave_after_miss":
            end_interaction(world)
            rows[label]["after_end"] = dict(alive=world.player.alive, draws=accuser.rng.draws,
                                             interaction=world.player_interaction)
        rows[label]["restored_alive"] = restore_simulation(save(world)).player.alive
    return rows


def death_cancels_commitments():
    world, accuser = angry_world()
    giver = world.npcs[2]
    source = ConversationRecord((giver.name, "You"), "An accepted apple commitment", "Completed",
                                 participant_ids=[giver.id, world.player.id])
    source.add_turn(giver.name, "I promise to give you one apple by tomorrow.", speaker_id=giver.id)
    source.add_turn("You", "I accept your promise.", speaker_id=world.player.id)
    world.history.append(source)
    world.promises.append(Promise("retaliation-promise", giver.id, world.player.id, source.id,
                                   world.day, world.day + 2))
    world.pending_actions.append(PendingAction(giver.id, "GIVE_ITEM", giver.command_revision,
                                               target_id=world.player.id, record=source.id, item="fruit", quantity=1))
    meet(world, accuser)
    restored = restore_simulation(save(world))
    return dict(promises=[asdict(p) for p in restored.promises], pending=[asdict(a) for a in restored.pending_actions],
                calls=[n.player_call for n in restored.npcs], mode=restored.mode)


def accusation_continuity():
    world, accuser = angry_world(-61)
    app = make_app()
    app._activate_simulation(world)
    start_call(world, accuser, call_reason(world, accuser))
    arrive(app)
    request = app.conversations.player_request(accuser)
    opening = ActionResponse(action="SAY", reply="You killed Ada. I saw you do it, and I want an explanation.", end_conversation=False)
    app.conversations.accept_result(request.id, opening, None, [], [], session_id=app.session_id)
    frame(app, 0)
    snapshot = app.conversations.player_snapshot(accuser, "I am so cool.")
    snapshot["request_intent"] = dict(action="SAY", target="", item="", quantity=0)
    rows = dict(draws=accuser.rng.draws.copy(), account=snapshot.get("conversation_account"),
                prepared_messages=prepare_request("I am so cool.", snapshot).messages, replies=[])
    for text in ("That does not explain why you killed Ada.", "I don't recall anything about Ada.",
                 "I didn't see anything happen to Ada.", "I don't know why you killed Ada.",
                 "I don't know anything about Ada's childhood."):
        try:
            response = llm.validate_response(ActionResponse(action="SAY", reply=text, end_conversation=False).model_dump_json(), snapshot)
            diagnostic = response.reply
        except ValueError as exc:
            diagnostic = str(exc)
        rows["replies"].append(dict(text=text, diagnostic=diagnostic))
    rows["saved_confrontation"] = restore_simulation(save(world)).record_by_id(request.record.id).purpose
    app.requests.cancel_all()
    return rows


def player_death_ui():
    world, accuser = angry_world()
    app = make_app()
    app._activate_simulation(world)
    start_call(world, accuser, call_reason(world, accuser))
    accuser.x, accuser.y = world.player_interaction.point
    app.update(.1)
    app.game.draw(app)
    pygame.image.save(app.window, str(Path(__file__).parent / "artifacts" / "player_death.png"))
    rows = dict(alive=world.player.alive, mode=world.mode, notice=app.game.save_message,
                panel_open=app.game.dialogue.open, player_requests=list(app.player_requests))
    app.requests.cancel_all()
    return rows


def main():
    pygame.display.init()
    pygame.font.init()
    output = Path(__file__).parent / "artifacts" / "player_retaliation.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = {}
    for scenario in (immediate_attack, failed_roll_and_counterkill, player_initiated, restricted_encounters,
                     death_cancels_commitments, accusation_continuity, player_death_ui):
        try:
            rows[scenario.__name__] = scenario()
        except Exception:
            import traceback
            rows[scenario.__name__] = {"diagnostic": traceback.format_exc()}
    output.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    print(output)
    for name, row in rows.items():
        print(name, row.get("diagnostic", "Observations recorded for manual inspection."))
    pygame.quit()


if __name__ == "__main__":
    main()
