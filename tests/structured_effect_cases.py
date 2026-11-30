"""Constructed conversation effects for manual maintenance review, without providers."""

from dataclasses import asdict
from copy import deepcopy

from conversation_cases import make_world, resident_case, resident_response, capture_world, approach_welcome
from persistence.snapshots import restore_simulation
from constants import GIFT_GIVE_SECONDS, GIFT_SECONDS, DIALOGUE_TIMEOUT_SECONDS
from dialogue import models as dialogue


def observe(world):
    saved = capture_world(world)
    restored = restore_simulation(saved)
    return dict(saved=saved.model_dump(mode="json"), restored=capture_world(restored).model_dump(mode="json"),
                runtime=dict(activity=type(world.npcs[0].activity_state()).__name__,
                             receipts=[type(t).__name__ for r in restored.history for t in r.transfers],
                             ownership={actor_id: {kind: dict(owner=type(entry.owner).__name__,
                                 parent=type(entry.parent).__name__ if entry.parent is not None else None)
                                 for kind, entry in entries.items()}
                                 for actor_id, entries in world.reservations._actors.items()}))


def meeting(world, first, second):
    conversation = world.start_conversation(first, second, "Review a known account")
    conversation.arrived = True
    return conversation, conversation.snapshot(world.tree, world.npcs)


def gift_and_promise():
    world = make_world()
    first, second = world.npcs
    first.inventory["fruit"] = 2
    conversation, snapshot = meeting(world, first, second)
    proposal = conversation.proposals[0]
    response = resident_response(snapshot, ["I promise to give you one apple by tomorrow.",
        "I accept your promise of one apple by tomorrow.", "I will remember our agreement.", "Thank you for that."],
        accepted_proposals=[dialogue.AcceptedProposal(proposal_id=proposal.id, offer_turn=0, accept_turn=1)])
    conversation.set_response(response, reading=True, dialogue_validation=False)
    rows = dict(accepted_promise=observe(world))
    overdue = restore_simulation(capture_world(world))
    overdue.npcs[0].conversation.finish(overdue.tree)
    for _ in range(2):
        overdue.next_day()
        approach_welcome(overdue).cancel("Finish the welcome before advancing the promise's deadline.")
    rows["broken_promise"] = observe(overdue)
    conversation.finish(world.tree)
    first.conversation_pause_remaining = second.conversation_pause_remaining = 0
    first.conversation_return_remaining = second.conversation_return_remaining = 0
    first.cooldowns.clear()
    second.cooldowns.clear()
    first.resume_pending = second.resume_pending = False
    conversation, snapshot = meeting(world, first, second)
    response = resident_response(snapshot, ["Would you like one apple?", "Yes, thank you, I accept.",
        "I can give it to you now.", "Thank you for sharing."],
        gift=dialogue.ResidentGift(giver_id=first.id, recipient_id=second.id, item="fruit", quantity=1,
                                 offer_turn=0, accept_turn=1),
        handoff_thanks=[dialogue.ConversationPart(text="Thank you for the apple.")])
    conversation.set_response(response, reading=True, dialogue_validation=False)
    rows["accepted_gift"] = observe(world)
    conversation.update(0, reading=False)
    rows["before_transfer"] = observe(world)
    restored = restore_simulation(capture_world(world))
    restored.npcs[0].gift.update(GIFT_GIVE_SECONDS)
    rows["committed_transfer"] = observe(restored)
    again = restore_simulation(capture_world(restored))
    again.npcs[0].gift.update(GIFT_SECONDS)
    rows["finished_thanks"] = observe(again)
    return rows


def knowledge():
    from simulation.social.records import ConversationConcern, Goal
    from simulation.social.information import learn_account
    from dialogue.history import ConversationRecord
    from dialogue.context import resident_turn_snapshot
    from dialogue.validation import apply_resident_candidate
    from ai import generation as llm
    world = make_world("Judy Judge", "Liam Hill", "Emma Carter")
    first, second, subject = world.npcs
    second.location = f"room:{second.room_number}"
    event = world.publish("food_refused", (first, subject), "The resident refused an apple request.")
    fact = next(f for f in world.facts if f.source_id == event.id)
    second.location = "garden"
    claim = next(c for c in world.claims if c.fact_id == fact.id and c.originator_id == first.id)
    first.current_concern = ConversationConcern("news", claim.id, 120)
    first.goal = Goal("review-sabotage", "sabotage_relationship", second.id, "Weaken a relationship",
        "A private concern.", "Discuss a known account.", "Respect refusal.", world.day,
        world.day + 2, third_npc_id=subject.id, claim_id=claim.id)
    conversation, snapshot = meeting(world, first, second)
    response = resident_response(snapshot, ["I saw the apple request refused.", "I believe your account.",
        "That is what I remember.", "I will keep it in mind."],
        disclosures=[dialogue.DisclosureChoice(turn=0, claim_id=claim.id, intent="share", listener_stance="believed")],
        third_party_opinions=[dialogue.ThirdPartyOpinion(turn=1, claim_id=claim.id, subject_id=subject.id,
                                                       delta=-4, reason="I think the refusal was unkind.")])
    # Observe the pending-reaction schema and an actual listener-selected stance.
    draft = llm._resident_draft()
    initial = resident_turn_snapshot(snapshot, draft)
    draft = apply_resident_candidate(snapshot, draft, dialogue.ResidentTurnResponse(parts=response.turns[0].parts,
        disclosures=[dialogue.AccountDisclosure(claim_id=claim.id, intent="share")]), initial)
    pending = resident_turn_snapshot(snapshot, draft)
    prepared = llm.prepare_request("", pending)
    before = deepcopy(draft)
    rejected = ""
    try:
        apply_resident_candidate(snapshot, draft, dialogue.ResidentTurnResponse(parts=response.turns[1].parts), pending)
    except ValueError as exc:
        rejected = str(exc)
    conversation.set_response(response, reading=True, dialogue_validation=False)
    rows = dict(pending_request=prepared, rejected_candidate=rejected, accepted_draft_before=before,
                accepted_draft_after=draft, accepted_reputation=observe(world))
    conversation.finish(world.tree)
    # A separate eyewitness claim and a multi-hop retelling retain their real ancestry.
    record = ConversationRecord((second.name, subject.name), "Retell a sourced account", "Completed",
                                participant_ids=[second.id, subject.id])
    world.history.append(record)
    record.add_turn(second.name, "I heard an account of the refused apple.", speaker_id=second.id)
    learn_account(world, second, subject, claim.id, record, 0, "disbelieved")
    rows["multihop_and_firsthand_conflict"] = observe(world)
    # A deliberate denial uses its parent account; it is never substituted for a firsthand claim.
    first.resume_pending = second.resume_pending = False
    first.cooldowns.clear()
    second.cooldowns.clear()
    first.conversation_pause_remaining = second.conversation_pause_remaining = 0
    first.conversation_return_remaining = second.conversation_return_remaining = 0
    first.preferences["generosity"] = 0.1
    conversation, snapshot = meeting(world, first, second)
    denial = next(o for o in conversation.information_context.options if o.parent_claim_id == claim.id)
    response = resident_response(snapshot, ["I deny that the apple request was refused.", "I do not believe that denial.",
        "I understand your doubts.", "I will keep my own view."],
        disclosures=[dialogue.DisclosureChoice(turn=0, claim_id=denial.id, intent="lie", listener_stance="disbelieved")])
    conversation.set_response(response, reading=True, dialogue_validation=False)
    rows["denial_parent_and_assessment_flags"] = observe(world)
    rows["claim_owners"] = [asdict(c) for c in world.claims if c.fact_id == fact.id]
    return rows


def hosted_visit():
    from application_cases import player_application
    from simulation.apartments import offer_invitation, accept_invitation, update_visit, finish_visit
    from dialogue.history import ConversationRecord
    from simulation.locations import update_journey
    world = make_world()
    player_application(world)
    host = world.npcs[0]
    record = ConversationRecord(("You", host.name), "Visit invitation", "Completed",
                                participant_ids=[world.player.id, host.id])
    world.history.append(record)
    record.add_turn(host.name, "Would you like to visit my apartment?", speaker_id=host.id)
    offer = offer_invitation(world, host, record, "home", record.turns[-1].text)
    rows = dict(offered=observe(world))
    accept_invitation(world, offer.id)
    rows["travelling"] = observe(world)
    world = restore_simulation(capture_world(world))
    host = world.npcs[0]
    for _ in range(40):
        for actor in (world.player, host):
            if actor.journey:
                update_journey(actor, 10)
        update_visit(world, 0)
    rows["hosting"] = observe(world)
    # A late entrant sees the meeting, without receiving the accepted invitation.
    from simulation.locations import start_journey
    entrant = world.npcs[1]
    start_journey(entrant, world.visit.location, (64, 280), purpose="review visible hosted meeting")
    for _ in range(12):
        if entrant.journey:
            update_journey(entrant, 10)
    rows["hosting_entrant"] = observe(world)
    finish_visit(world)
    rows["visit_finished"] = observe(world)
    return rows


def lifecycle():
    world, conversation, snapshot = resident_case()
    original = [asdict(s) for s in conversation.saved_states]
    conversation.initiator.update_cooldowns(0.25)
    rows = dict(suspended_before=original, suspended_after=[asdict(s) for s in conversation.saved_states])
    conversation.cancel("Constructed cancellation during generation.")
    rows["cancelled"] = observe(world)
    world, conversation, snapshot = resident_case()
    conversation.update(DIALOGUE_TIMEOUT_SECONDS, reading=True)
    rows["viewed_generation_timeout"] = observe(world)
    return rows


def unread_and_deferred():
    from application_cases import player_application
    from conversation_cases import latest_player_request
    from application.conversation_results import accept_resident_reply, apply_pending_action
    rows = {}
    for label, message, result in (
        ("unread_gift", "Do you have any apples?", dialogue.ActionResponse(action="SAY",
         reply="Would you like one apple?", gift_offer=dialogue.GiftOffer(recipient_id="player", item="fruit", quantity=1))),
        ("deferred_tree_visit", "Please visit the tree.", dialogue.ActionResponse(action="GO_TO_TREE", reply="I will visit the tree."))):
        world = make_world()
        npc = world.npcs[0]
        npc.inventory["fruit"] = 2
        app = player_application(world)
        app.conversations.open_player_dialogue(npc)
        app.conversations.submit(npc, message)
        request = latest_player_request(app)
        if result.gift_offer:
            result.gift_offer.recipient_id = world.player.id
        if result.action != "SAY":
            result._authorized_intent = result.model_dump(include=set(dialogue.ActionIntent.model_fields))
        world.player_interaction.pending_request = None
        acceptance = accept_resident_reply(world, request, result, None, (),
                                           visible=False, record_open=True)
        rows[label] = dict(acceptance=acceptance, state=observe(world))
        if world.pending_actions:
            restored = restore_simulation(capture_world(world))
            action = restored.pending_actions.pop(0)
            apply_pending_action(restored, action, lambda *actors: 0)
            rows[label]["applied_after_restore"] = observe(restored)
    return rows


def player_handoffs():
    from application_cases import player_application
    from dialogue.history import ConversationRecord
    from simulation.transfers import Handoff
    rows = {}
    for direction in ("to_player", "from_player"):
        world = make_world()
        npc = world.npcs[0]
        npc.inventory["fruit"] = world.player.inventory["fruit"] = 2
        app = player_application(world)
        record = ConversationRecord(("You", npc.name), "Accepted physical gift", "Accepted",
                                    participant_ids=[world.player.id, npc.id])
        world.history.append(record)
        giver, recipient = (npc, world.player) if direction == "to_player" else (world.player, npc)
        handoff = Handoff(giver, recipient, "fruit", 1, record)
        rows[direction] = dict(accepted=observe(world))
        handoff.update(GIFT_GIVE_SECONDS)
        rows[direction]["committed"] = observe(world)
        rows[direction]["player_request"] = app.conversations.player_snapshot(npc, "Thank you.")
        restored = restore_simulation(capture_world(world))
        session = type(app.conversations)(restored, app.requests, session_id=1, provider="ollama", api_key="",
                                          ollama_model="offline")
        rows[direction]["restored_request"] = session.player_snapshot(restored.npcs[0], "Thank you.")
        restored.npcs[0].gift.update(GIFT_SECONDS)
        rows[direction]["finished"] = observe(restored)
    return rows


def stale_results():
    rows = {}
    for cause in ("knowledge", "actor", "roster"):
        world, conversation, snapshot = resident_case()
        response = resident_response(snapshot, ["We can stay near the garden.", "I would like to wait here.",
            "I will keep the tree in sight.", "That seems sensible to me."])
        world.npcs[0].inventory["fruit"] = 1
        if cause == "knowledge":
            world.npcs[0].beliefs[0].stance = "uncertain"
        elif cause == "actor":
            world.npcs[0].command_revision += 1
        else:
            world.roster_revision += 1
        row = dict(request_inventory=snapshot["initiator"]["inventory"],
                   live_inventory=world.npcs[0].inventory.copy())
        try:
            conversation.set_response(response, reading=True, dialogue_validation=False)
            row["history"] = asdict(conversation.record)
        except ValueError as exc:
            row["rejection"] = str(exc)
        row["state"] = observe(world)
        rows[cause] = row
    return rows


def food_requests():
    rows = {}
    for label, stock, social, generosity in (("accepted", 3, 100, 1), ("last_apple", 1, 8, 0),
                                              ("refused", 2, 0, 0), ("unavailable", 0, 100, 1)):
        world = make_world()
        requester, donor = world.npcs
        requester.social = 35
        donor.inventory["fruit"], donor.social = stock, social
        donor.preferences["generosity"] = generosity
        conversation = world.start_conversation(requester, donor, "Ask for one apple", purpose="food_request")
        conversation.arrived = True
        conversation.prepare_food_request()
        snapshot = conversation.snapshot(world.tree, world.npcs)
        response = resident_response(snapshot, ["Could you share an apple?", "I have considered your request.",
                                               "Thank you for answering.", "I heard you."],
            handoff_thanks=[dialogue.ConversationPart(text="Thank you for the apple.")]
                if conversation.food_outcome == "accepted" else [])
        conversation.set_response(response, reading=True, dialogue_validation=False)
        row = dict(outcome=conversation.food_outcome, accepted=observe(world))
        conversation.update(0, reading=False)
        row["released_reading"] = observe(world)
        if donor.gift:
            donor.gift.update(GIFT_GIVE_SECONDS)
            row["committed"] = observe(world)
            donor.gift.finish("Interrupted after commit for review.")
            row["interrupted_after_commit"] = observe(world)
        rows[label] = row
    return rows


def work_and_directed_gifts():
    from application_cases import player_application
    from application.conversation_results import apply_pending_action
    from simulation.creations import Creation
    from constants import ART_SIZE
    rows = {}
    for path in ("resident_offer", "directed_after_close", "directed_while_meeting"):
        directed = path != "resident_offer"
        world = make_world("Judy Judge", "Liam Hill", "Emma Carter")
        giver, recipient, creator = world.npcs
        work = Creation(id="review-work", job_id="review-job", creator_id=creator.id, owner_id=creator.id,
            title="Garden Window", kind="art", day=world.day,
            payload={"pixels": [[0] * ART_SIZE for _ in range(ART_SIZE)]})
        world.creations.append(work)
        earlier = creator.give_items(giver, work.id, 1)
        world.history.append(earlier.record)
        earlier.arrived = True
        earlier.initiator.destination = None
        earlier.update(GIFT_SECONDS)
        if directed:
            app = player_application(world)
            app.conversations.open_player_dialogue(giver)
            app.conversations.submit(giver, f"Give Garden Window to {recipient.name}.")
            request = app.conversations.player_request(giver)
            result = dialogue.ActionResponse(action="GIVE_ITEM", target=recipient.id, item=work.id, quantity=1,
                                             reply="I will give that work to them.")
            result._authorized_intent = dict(action="GIVE_ITEM", target=recipient.id, item=work.id, quantity=1)
            app.conversations.accept_result(request.id, result, None, (), (), session_id=app.session_id)
            if path == "directed_after_close":
                app.conversations.end_player_conversation()
            action = world.pending_actions.pop(0)
            _, error, _ = apply_pending_action(world, action, lambda *actors: 0)
            if error:
                rows[path] = dict(application_error=error, state=observe(world))
                continue
        else:
            conversation, snapshot = meeting(world, giver, recipient)
            conversation.set_response(resident_response(snapshot, ["Would you like Garden Window?", "I accept Garden Window.",
                "I will hand it over.", "Thank you for sharing."], gift=dialogue.ResidentGift(
                    giver_id=giver.id, recipient_id=recipient.id, item=work.id, quantity=1, offer_turn=0, accept_turn=1)),
                reading=True, dialogue_validation=False)
            conversation.update(0, reading=False)
        handoff = giver.gift
        row = dict(before_commit=observe(world))
        handoff.arrived = True
        handoff.initiator.destination = None
        handoff.update(GIFT_GIVE_SECONDS)
        row["committed"] = observe(world)
        rows[path] = row
    return rows


def player_request_lifecycle():
    from application_cases import player_application
    rows = {}
    for cause in ("accepted", "cancelled", "actor_changed", "previous_session", "unowned", "shutdown", "saved_interruption"):
        world = make_world()
        app = player_application(world)
        npc = world.npcs[0]
        session = app.conversations
        session.open_player_dialogue(npc)
        session.submit(npc, "Can we wait here?")
        request = session.player_request(npc)
        row = dict(pending=observe(world))
        if cause == "cancelled":
            session.cancel_request(request.id, "Cancelled for conversation review.")
        elif cause == "shutdown":
            session.shutdown()
        elif cause == "saved_interruption":
            restored = restore_simulation(capture_world(world))
            session = type(session)(restored, app.requests, session_id=2, provider="ollama", api_key="", ollama_model="offline")
            npc = restored.npcs[0]
            session.open_player_dialogue(npc)
            row["interruption"] = dict(error=session.record.error, requests=len(session.player_requests),
                                       generating=npc.generation_pending)
            row["restored"] = observe(restored)
        else:
            if cause == "actor_changed":
                npc.command_revision += 1
            elif cause == "unowned":
                from simulation.player import end_interaction
                end_interaction(world, "Ownership ended before reply.")
                session.cancel_unowned()
            session.accept_result(request.id, dialogue.ActionResponse(action="SAY", reply="We can wait here."),
                None, (), (), session_id=app.session_id + (cause == "previous_session"))
        row["after"] = observe(world)
        row["events"] = [(kind, value) for kind, value in session.events if kind in ("reply", "message")]
        rows[cause] = row
    return rows


def reading_and_rewrites():
    from application_cases import conversation_application
    from dialogue.history import rewrite_validation_error
    rows = {}
    for label in ("unviewed", "done", "close", "snake_unviewed", "snake_done", "snake_close"):
        ending = label.removeprefix("snake_")
        if label.startswith("snake_"):
            from review_garden_conflict import world_case
            world = world_case()
            conversation = world.start_conversation(world.snake, world.npcs[0], "Discuss the garden")
            conversation.arrived = True
            snapshot = conversation.snapshot(world.tree, world.npcs)
        else:
            world, conversation, snapshot = resident_case()
        response = resident_response(snapshot, ["We can wait in the garden.", "I will stay here.",
                                               "The tree is nearby.", "I can see it."])
        rewritten = [[f"I am {conversation.recipient.name}."]] + [[turn.text] for turn in response.turns[1:]]
        diagnostic = rewrite_validation_error(response.turns[0].parts, rewritten[0],
            speaker=conversation.initiator.name, listener=conversation.recipient.name)
        conversation.set_response(response, reading=ending != "unviewed", rewritten_parts=rewritten,
                                  dialogue_validation=False)
        row = dict(diagnostic=diagnostic, completed_generation=observe(world))
        if ending != "unviewed":
            app = conversation_application(world)
            app.game.dialogue.conversation = conversation
            app.game.dialogue.pages = [None]  # A final displayed page for dismissal only.
            app.game.dialogue.open = True
            if ending == "done":
                app.game.advance_conversation(app)
            else:
                app.game.close_dialogue(notify=False)
            conversation.update(0, reading=app.game.dialogue.conversation is conversation)
            row["released"] = observe(world)
        rows[label] = row
    return rows


def player_offers():
    from application_cases import player_application
    rows = {}
    for direction in ("to_player", "from_player"):
        world = make_world()
        npc = world.npcs[0]
        npc.inventory["fruit"] = world.player.inventory["fruit"] = 2
        app = player_application(world)
        session = app.conversations
        session.open_player_dialogue(npc)
        if direction == "to_player":
            session.submit(npc, "Would you share an apple?")
            result = dialogue.ActionResponse(action="SAY", reply="Would you like one apple?",
                gift_offer=dialogue.GiftOffer(recipient_id=world.player.id, item="fruit", quantity=1))
        else:
            session.submit(npc, "How are you feeling about the garden?")
            request = session.player_request(npc)
            session.accept_result(request.id, dialogue.ActionResponse(action="SAY",
                reply="I appreciate the company here.", end_conversation=False), None, (), (),
                session_id=app.session_id)
            session.offer_player_item(npc, "fruit", 1)
            result = dialogue.ActionResponse(action="SAY", reply="Yes, I accept the apple.", gift_acceptance=True)
        request = session.player_request(npc)
        row = dict(offered=observe(world), snapshot=request.snapshot)
        session.accept_result(request.id, result, None, (), (), session_id=app.session_id)
        if direction == "to_player":
            row["waiting_for_explicit_acceptance"] = observe(world)
            session.accept_gift_offer()
        row["accepted"] = observe(world)
        npc.gift.update(GIFT_GIVE_SECONDS)
        row["committed"] = observe(world)
        row["acknowledgments"] = [asdict(a) for a in world.player_acknowledgments]
        npc.gift.update(GIFT_SECONDS)
        session.schedule_acknowledgments(paused=False, simulation_active=True)
        row["acknowledgment_snapshot"] = session.player_request(npc).snapshot
        rows[direction] = row
    return rows


def request_cancellation():
    from threading import current_thread
    from pathlib import Path
    from ai.debug import DebugLogs, RequestControl
    from ai.requests import RequestManager, RequestWorker
    manager = RequestManager(max_requests=1)
    manager.debug_logs = DebugLogs(Path(__file__).parent / "artifacts" / "conversation_logs")
    log = manager.prepare(1, "ollama", {"name": "Judy"}, request_id="cancelled-conversation")
    control = RequestControl(manager.admission)
    manager.workers[(1, "cancelled-conversation")] = RequestWorker(
        current_thread(), 1, 1, "You & Judy", "Conversation", 0, log=log, control=control)

    def counts():
        return dict(displayed_calls=manager.active_calls, admitted_calls=manager.admission.active,
                    available_slots=manager.available_slots, workers=len(manager.workers))

    with manager.admission.call(control):
        rows = dict(generating=counts())
        manager.cancel(1, "cancelled-conversation")
        rows["cancelled_while_disconnecting"] = counts()
        manager.results.put((1, "cancelled-conversation", None, "Late cancelled reply", {}, [], [], control))
        rows["late_replies"] = manager.poll(1)
    rows["disconnected"] = counts()
    return rows


def rejection_observations(rows):
    from persistence.models import SimulationState
    sources = dict(travel=rows["hosted_visit"]["travelling"]["saved"],
        receipt=rows["gift_and_promise"]["committed_transfer"]["saved"],
        knowledge=rows["knowledge"]["denial_parent_and_assessment_flags"]["saved"],
        unread=rows["unread_and_deferred"]["unread_gift"]["state"]["saved"])
    edits = (
        ("missing_journey_default", "travel", lambda d: d["player"]["journey"].pop("fast")),
        ("numeric_string_journey", "travel", lambda d: d["player"]["journey"].update(elapsed="0")),
        ("missing_suspended_default", "travel", lambda d: d["visit"]["saved_state"].pop("resume_pending")),
        ("missing_opinion_field", "unread", lambda d: d["npcs"][0]["player_opinion"].pop("reason")),
        ("missing_reply_call_field", "unread", lambda d: d["npcs"][0]["player_call"].pop("gift_offer")),
        ("missing_transfer_authorization", "receipt", lambda d: next(r for r in d["history"] if r["transfers"]).update(transfer_intent=None)),
        ("boolean_receipt_quantity", "receipt", lambda d: next(r for r in d["history"] if r["transfers"])["transfers"][0].update(quantity=True)),
        ("missing_disclosure_source", "knowledge", lambda d: d["disclosures"][-1].update(source_disclosure_id="missing-source")),
        ("missing_snapshot_options", "knowledge", lambda d: d["conversations"][0]["information_context"].update(options=[])),
    )
    observations = {}
    for label, source, change in edits:
        value = deepcopy(sources[source])
        change(value)
        try:
            parsed = SimulationState.model_validate(value)
            observations[label] = dict(parsed=parsed.model_dump(mode="json"))
        except Exception as exc:
            observations[label] = dict(exception=type(exc).__name__, detail=str(exc))
    return observations


def effect_observations():
    rows = {}
    for case in (gift_and_promise, knowledge, hosted_visit, lifecycle, unread_and_deferred,
                 player_handoffs, stale_results, food_requests, work_and_directed_gifts,
                 player_request_lifecycle, reading_and_rewrites, player_offers, request_cancellation):
        try:
            rows[case.__name__] = case()
        except Exception as exc:
            rows[case.__name__] = dict(error=type(exc).__name__, detail=str(exc))
    rows["rejections"] = rejection_observations(rows)
    return rows
