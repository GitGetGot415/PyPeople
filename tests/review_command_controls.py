"""Constructed command conversations and lifecycle observations for human review.

No providers, expected-output comparisons, or assertions. Speech here is review
input only; the running game always generates its own command responses.
"""

import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from conversation_cases import make_world, capture_world
from application_cases import player_application
from dialogue.models import ActionIntent, ActionResponse, PlayerIntent
from application.conversation_results import apply_pending_action
from application.conversation_session import ConversationSession
from persistence.snapshots import restore_simulation
from simulation.player_commands import COMMAND_LABELS
from ai import generation as llm


def scenario():
    world = make_world()
    world.npcs[0].inventory["fruit"] = 3
    app = player_application(world)
    app.conversations.open_player_dialogue(world.npcs[0])
    return app, world, world.npcs[0], world.npcs[1]


def action_button(app, action):
    _, buttons = app.game.actions.layout(app)
    return next(button for button, value, _, _ in buttons if value == action)


def state(world):
    return dict(inventory={p.id: p.inventory for p in [*world.npcs, world.player]},
                opinions={p.id: dict(residents=deepcopy(p.opinions), player=asdict(p.player_opinion)) for p in world.npcs},
                activities={p.id: dict(behavior=p.behavior, owner=p.owner, target=p.target_id) for p in world.npcs},
                records=[dict(id=r.id, transcript=r.transcript, status=r.status, error=r.error,
                              outcomes=r.outcomes, transfers=[asdict(t) for t in r.transfers]) for r in world.history],
                pending=[asdict(action) for action in world.pending_actions])


def exchange(action, route, *, change=None, refusal=False):
    app, world, npc, target = scenario()
    message = {"GO_TO_TREE": "Could you go to the tree?", "TALK_TO_NPC": f"Please talk to {target.name}.",
               "GIVE_ITEM": f"Please give {target.name} two apples.", "EAT": "Please eat an apple."}[action]
    intent = ActionIntent(action=action, target=target.id if action in ("TALK_TO_NPC", "GIVE_ITEM") else "",
                          item="fruit" if action == "GIVE_ITEM" else "", quantity=2 if action == "GIVE_ITEM" else 0)
    session = app.conversations
    session.submit(npc, message if route == "verbal" else "", command=intent.model_dump() if route == "control" else None)
    request = session.player_request(npc)
    stages = []
    selected = intent.model_dump()

    def generate(snapshot):
        stages.append(snapshot.get("request_kind", "reply"))
        if snapshot.get("request_kind") == "intent":
            # A constructed interpretation lets human review inspect downstream
            # behavior without depending on a provider's current wording.
            return llm.validate_response(PlayerIntent(**selected, message_type="COMMAND").model_dump_json(), snapshot)
        reply = ActionResponse(**(ActionIntent(action="SAY").model_dump() if refusal else selected),
            reply="I would rather keep these apples." if refusal else "I will do that.")
        return llm.validate_response(reply.model_dump_json(), snapshot)

    row = dict(route=route, request=selected, stages=stages, before=deepcopy(state(world)))
    saved = capture_world(world)
    restored = restore_simulation(saved)
    loaded_session = ConversationSession(restored, app.requests, session_id=2, provider="ollama", api_key="", ollama_model="offline")
    row["restored_before_open"] = dict(worker=restored.npcs[0].player_reply.request_id,
                                        selected=restored.npcs[0].selected)
    loaded_session.open_player_dialogue(restored.npcs[0])
    row["interrupted_generation"] = dict(error=loaded_session.record.error,
        pending_request=restored.player_interaction.pending_request, generating=restored.npcs[0].generation_pending,
        selected=restored.npcs[0].selected)
    reply_snapshot = deepcopy(request.snapshot)
    result = llm._individual_reply(reply_snapshot, generate)
    if route == "control" and action == "GIVE_ITEM":
        prepared = llm.prepare_request("", reply_snapshot)
        row["prepared_reply"] = dict(instruction=prepared.system_instruction, messages=prepared.messages,
                                     schema=prepared.response_schema)
    if change == "inventory":
        npc.inventory["fruit"] = 0
    elif change == "recipient":
        target.selected = True
    session.accept_result(request.id, result, None, [], [], session_id=app.session_id)
    row["accepted"] = deepcopy(state(world))
    if world.pending_actions:
        restored = restore_simulation(capture_world(world))
        row["saved_action"] = dict(actions=[asdict(a) for a in restored.pending_actions],
            selected=restored.npcs[0].selected, worker=restored.npcs[0].player_reply.request_id)
        session.end_player_conversation()
        action = world.pending_actions.pop(0)
        _, error, _ = apply_pending_action(world, action, lambda *_: 0)
        row["execution_error"] = error
        gift = npc.gift
        if gift:
            row["before_physical_delivery"] = deepcopy(state(world))
            gift.arrived = True
            gift.initiator.destination = None
            from constants import GIFT_GIVE_SECONDS
            gift.update(GIFT_GIVE_SECONDS)
            row["after_physical_delivery"] = deepcopy(state(world))
    row["after"] = deepcopy(state(world))
    return row


def interpretation_observations():
    app, world, npc, target = scenario()
    snapshot = app.conversations.player_snapshot(npc)
    rows = {}
    for label, message, raw in (
        ("ordinary_question", f"Have you talked to {target.name}?", PlayerIntent(action="TALK_TO_NPC", target=target.id, message_type="QUESTION")),
        ("polite_player_gift", "Could I have an apple?", PlayerIntent(action="GIVE_ITEM", target=target.id, item="fruit", quantity=1, message_type="COMMAND")),
        ("ambiguous_work", f"Give your painting to {target.name}.", PlayerIntent(action="GIVE_ITEM", target=target.id, item="unknown-work", quantity=1, message_type="COMMAND")),
        ("ambiguous_name", "Please talk to Liam.", PlayerIntent(action="TALK_TO_NPC", target=target.id, message_type="COMMAND")),
    ):
        current = {**llm.intent_snapshot(snapshot), "_player_message": message}
        if label == "ambiguous_name":
            current["other_npcs"].append({**current["other_npcs"][0], "npc_id": "other-liam", "npc_name": "Liam Stone"})
        try:
            result = llm.validate_response(raw.model_dump_json(), current)
            rows[label] = dict(intent=result.model_dump(), clarification=result._clarification)
        except ValueError as exc:
            rows[label] = dict(diagnostic=str(exc))
    return rows


def work_observations(route):
    from constants import ART_SIZE, GIFT_GIVE_SECONDS
    from simulation.creations import Creation
    app, world, npc, _ = scenario()
    # Identical titles still identify distinct possessions. Include enough works
    # to inspect selection beyond the bounded prompt context.
    from constants import PLAYER_CONTEXT_WORK_LIMIT
    for index in range(PLAYER_CONTEXT_WORK_LIMIT + 1):
        world.creations.append(Creation(id=f"review-work-{index}", job_id=f"review-job-{index}",
            creator_id=npc.id, owner_id=npc.id, title="Garden Window", kind="art", day=world.day,
            payload={"pixels": [[0] * ART_SIZE for _ in range(ART_SIZE)]}))
    work = world.creations[-1]
    intent = ActionIntent(action="GIVE_ITEM", target=world.player.id, item=work.id, quantity=1)
    message = f"Please give me {work.id}."
    app.conversations.submit(npc, message if route == "verbal" else "", command=intent.model_dump() if route == "control" else None)
    request = app.conversations.player_request(npc)
    stages = []

    def generate(snapshot):
        stages.append(snapshot.get("request_kind", "reply"))
        raw = (PlayerIntent(**intent.model_dump(), message_type="COMMAND") if snapshot.get("request_kind") == "intent" else
               ActionResponse(**intent.model_dump(), reply="I will give you Garden Window."))
        return llm.validate_response(raw.model_dump_json(), snapshot)

    result = llm._individual_reply(deepcopy(request.snapshot), generate)
    app.conversations.accept_result(request.id, result, None, [], [], session_id=app.session_id)
    row = dict(stages=stages, selected_id=work.id, owners_before={w.id: w.owner_id for w in world.creations},
               supplied_work_ids=[w["id"] for w in request.snapshot["owned_works"]])
    restored = restore_simulation(capture_world(world))
    row["restored_actions"] = [asdict(a) for a in restored.pending_actions]
    app.conversations.end_player_conversation()
    action = world.pending_actions.pop(0)
    _, error, _ = apply_pending_action(world, action, lambda *_: 0)
    row["execution_error"] = error
    if npc.gift:
        npc.gift.arrived = True
        npc.gift.update(GIFT_GIVE_SECONDS)
    row["owners_after"] = {w.id: w.owner_id for w in world.creations}
    row["history"] = deepcopy(state(world))["records"]
    return row


def give_apple_observations():
    import pygame
    from constants import GIFT_GIVE_SECONDS, GIFT_THANKS_SECONDS
    from review_conversation_panels import click

    pygame.display.init()

    def give_apple(app):
        game = app.game
        game.handle_event(app, click(game.actions_button))
        game.handle_event(app, click(action_button(app, "apple")))

    def observe(world, npc):
        record = world.history[-1]
        return dict(player_fruit=world.player.inventory["fruit"], resident_fruit=npc.inventory["fruit"],
            player_opinion=asdict(npc.player_opinion),
            stage=world.player_interaction.stage if world.player_interaction else None,
            player_giving=world.player.giving, resident_thanking=npc.thanking,
            generating=npc.generation_pending,
            transcript=record.transcript, status=record.status, error=record.error,
            transfers=[asdict(t) for t in record.transfers])

    app, world, npc, _ = scenario()
    world.player.inventory["fruit"] = 2
    app.present_conversation_events()
    app.game.update_player_pages(app)
    submitted = []
    app.requests.submit = lambda *args, **kwargs: submitted.append(kwargs) or True
    rows = dict(before=observe(world, npc), enabled=app.game.can_give_apple(app))
    give_apple(app)
    rows["clicked"] = dict(**observe(world, npc), dialogue_open=app.game.dialogue.open)
    restored = restore_simulation(capture_world(world))
    rows["restored_start"] = observe(restored, restored.npcs[0])
    for label, current in (("original", world), ("restored", restored)):
        resident = current.npcs[0]
        handoff = resident.gift
        handoff.update(GIFT_GIVE_SECONDS)
        rows[f"{label}_transferred"] = observe(current, resident)
        committed = restore_simulation(capture_world(current))
        rows[f"{label}_restored_transfer"] = observe(committed, committed.npcs[0])
        committed.npcs[0].gift.update(GIFT_THANKS_SECONDS)
        rows[f"{label}_restored_finished"] = observe(committed, committed.npcs[0])
        handoff.update(GIFT_THANKS_SECONDS)
        handoff.update(GIFT_GIVE_SECONDS)
        rows[f"{label}_finished"] = observe(current, resident)
        restore_simulation(capture_world(current))
    app.conversations.schedule_acknowledgments(paused=False, simulation_active=True)
    rows["provider_submissions"] = submitted
    rows["after_acknowledgments"] = observe(world, npc)
    for label in ("empty_inventory", "paused", "pending_reply"):
        other_app, other_world, other_npc, _ = scenario()
        other_world.player.inventory["fruit"] = 0 if label == "empty_inventory" else 1
        other_world.paused = label == "paused"
        if label == "pending_reply":
            other_app.conversations.submit(other_npc, "Could we talk?")
        other_app.present_conversation_events()
        other_app.game.update_player_pages(other_app)
        enabled = other_app.game.can_give_apple(other_app)
        give_apple(other_app)
        rows[label] = dict(**observe(other_world, other_npc), enabled=enabled,
                           handoff=other_npc.gift is not None)
        other_app.requests.cancel_all()
    app.requests.cancel_all()
    return rows


def apple_opinion_observations():
    from constants import GIFT_GIVE_SECONDS, GIFT_THANKS_SECONDS
    from simulation.transfers import Handoff, commit_transfer

    def observe(world, giver, recipient):
        return dict(opinion=recipient.opinion_score(giver.id),
            other_opinions={n.id: deepcopy(n.opinions) for n in world.npcs},
            giver_fruit=giver.inventory["fruit"], recipient_fruit=recipient.inventory["fruit"],
            outcomes=list(world.history[-1].outcomes),
            receipts=sum(len(r.transfers) for r in world.history))

    rows = {}
    for kind in ("player", "resident"):
        for initial in (0, 98):
            world = make_world()
            giver = world.player if kind == "player" else world.npcs[0]
            recipient = world.npcs[0] if kind == "player" else world.npcs[1]
            giver.inventory["fruit"] = 4
            recipient.preferences["sociability"] = 0
            if kind == "player":
                recipient.player_opinion.opinion = initial
            else:
                recipient.remember_opinion(giver.id, initial, "My earlier impression.")
            rounds = []
            for index in range(2):
                if kind == "player":
                    app = player_application(world)
                    app.conversations.open_player_dialogue(recipient)
                    app.conversations.give_player_apple(recipient)
                else:
                    handoff = Handoff(giver, recipient, "fruit", 1, already_met=True)
                    world.history.append(handoff.record)
                row = dict(before_delivery=observe(world, giver, recipient))
                world = restore_simulation(capture_world(world))
                giver = world.participant_by_id(giver.id)
                recipient = world.npc_by_id(recipient.id)
                handoff = recipient.gift
                row["restored_before_delivery"] = observe(world, giver, recipient)
                handoff.update(GIFT_GIVE_SECONDS)
                row["delivered"] = observe(world, giver, recipient)
                commit_transfer(world, handoff)
                row["repeated_commit"] = observe(world, giver, recipient)
                world = restore_simulation(capture_world(world))
                giver = world.participant_by_id(giver.id)
                recipient = world.npc_by_id(recipient.id)
                row["restored_after_delivery"] = observe(world, giver, recipient)
                recipient.gift.update(GIFT_THANKS_SECONDS)
                row["finished"] = observe(world, giver, recipient)
                rounds.append(row)
            rows[f"{kind}_starting_{initial}"] = rounds
    world = make_world()
    giver, recipient = world.npcs
    giver.inventory["fruit"] = 1
    handoff = Handoff(giver, recipient, "fruit", 1, already_met=True)
    world.history.append(handoff.record)
    handoff.finish("Cancelled before delivery.")
    rows["cancelled"] = observe(world, giver, recipient)
    return rows


def picker_observations(output):
    import pygame
    from review_player_conversations import make_app, arrive
    from review_player_paging import click, read_to_reply
    pygame.display.init()
    pygame.font.init()
    app = make_app()
    arrive(app)
    read_to_reply(app)
    game = app.game
    world = app.simulation
    row = dict(before_requests=len(app.conversations.player_requests), before_turns=len(app.conversations.record.turns))
    click(app, game.actions_button)
    pygame.image.save(app.window, output / "actions-menu.png")
    click(app, action_button(app, "request"))
    row["root_labels"] = [b.label for b, _, _ in game.dialogue.picker["buttons"]]
    pygame.image.save(app.window, output / "command-picker.png")
    _, _, _, cancel = game.actions.picker_footer()
    click(app, cancel)
    row["cancelled"] = dict(requests=len(app.conversations.player_requests),
                            turns=len(app.conversations.record.turns), conversation_open=game.dialogue.open,
                            focused=game.prompt_input.active, picker=game.dialogue.picker)
    world.npcs[0].inventory["fruit"] = 3
    click(app, game.actions_button)
    click(app, action_button(app, "request"))
    give = next(button for button, value, _ in game.dialogue.picker["buttons"] if value["action"] == "GIVE_ITEM")
    click(app, give)
    row["recipient_labels"] = [b.label for b, _, _ in game.dialogue.picker["buttons"]]
    you = next(button for button, value, _ in game.dialogue.picker["buttons"] if value["target"] == world.player.id)
    click(app, you)
    apples = game.dialogue.picker["buttons"][0][0]
    click(app, apples)
    row["quantity_labels"] = [b.label for b, _, _ in game.dialogue.picker["buttons"]]
    pygame.image.save(app.window, output / "command-quantity.png")
    click(app, game.actions.picker_footer()[-1])
    row["after_second_cancel"] = dict(requests=len(app.conversations.player_requests),
        fruit=world.npcs[0].inventory["fruit"], player_fruit=world.player.inventory["fruit"])
    app.requests.cancel_all()
    pygame.quit()
    return row


def generation_observations():
    from review_garden_conflict import world_case
    from dialogue.models import ResidentTurnResponse, ResidentAssessment, ConversationPart, OpinionDirection, OpinionReason
    rows = {}
    for family in ("resident", "snake"):
        world = world_case()
        first = world.snake if family == "snake" else world.npcs[0]
        meeting = world.start_conversation(first, world.npcs[1], "Discuss the garden")
        meeting.arrived = True
        snapshot = meeting.snapshot(world.tree, world.npcs)
        states = []
        lines = ("I would like a little company.", "I can stay for a while.", "That sounds pleasant.", "We can talk here.")
        def request(state):
            states.append({key: value for key, value in state.items() if not key.startswith("_")})
            if state["request_kind"] == "opinion_direction":
                return OpinionDirection(change="better")
            if state["request_kind"] == "resident_assessment":
                return ResidentAssessment(opinion=OpinionReason(person=state["opinion_target"], reason="I appreciated the company."))
            return ResidentTurnResponse(parts=[ConversationPart(text=lines[state["turn_index"]])])
        try:
            result = llm._resident_exchange(snapshot, request, lambda *args: None, lambda *args: None)
            rows[family] = dict(states=states, response=result.model_dump())
        except Exception as exc:
            rows[family] = dict(states=states, diagnostic=str(exc))
    return rows


if __name__ == "__main__":
    output = Path(__file__).parent / "artifacts" / "command_consolidation"
    output.mkdir(parents=True, exist_ok=True)
    rows = {}
    for action in COMMAND_LABELS:
        for route in ("control", "verbal"):
            try:
                rows[f"{action}_{route}"] = exchange(action, route)
            except Exception as exc:
                rows[f"{action}_{route}"] = dict(diagnostic=type(exc).__name__, detail=str(exc))
    for change in ("inventory", "recipient", "refusal"):
        for route in ("control", "verbal"):
            rows[f"gift_{change}_{route}"] = exchange("GIVE_ITEM", route, change=change, refusal=change == "refusal")
    rows["interpretations"] = interpretation_observations()
    rows["works"] = {route: work_observations(route) for route in ("control", "verbal")}
    rows["give_apple"] = give_apple_observations()
    rows["apple_opinions"] = apple_opinion_observations()
    rows["picker"] = picker_observations(output)
    rows["generation"] = generation_observations()
    (output / "commands.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output / "commands.json")
