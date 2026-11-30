"""Offline day-skip observations for manual inspection; no providers or assertions."""

import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from conversation_cases import make_world, capture_world
from application.conversation_session import ConversationSession
from dialogue.models import ResidentTurnResponse
from ai.debug import DebugLogs
from persistence.snapshots import restore_simulation
from ai.requests import RequestManager


OUTPUT = Path(__file__).parent / "artifacts" / "day_skip"


def session_for(world):
    manager = RequestManager(1)
    manager.debug_logs = DebugLogs(OUTPUT / "logs")
    return ConversationSession(world, manager, session_id=1, provider="ollama", api_key="",
                               ollama_model="offline", voice_rewrites=False)


def state(world, meeting):
    return dict(day=world.day, active=meeting.active, status=meeting.record.status, error=meeting.record.error,
                turns=meeting.record.transcript, outcomes=list(meeting.record.outcomes),
                participants={p.name: dict(behavior=p.behavior.name if hasattr(p.behavior, "name") else str(p.behavior),
                                           reason=p.reason, busy=p.busy)
                              for p in (meeting.initiator, meeting.recipient)})


def not_started(*, walking=False, snake=False):
    world = make_world()
    meeting = world.start_conversation(world.snake if snake else world.npcs[0], world.npcs[1], "A quiet rest")
    meeting.arrived = not walking
    session = session_for(world)
    row = dict(before=state(world, meeting))
    session.next_day()
    row["after"] = state(world, meeting)
    row["restored_records"] = [r.status for r in restore_simulation(capture_world(world)).history]
    return row


def during_generation(*, snake=False):
    world = make_world()
    meeting = world.start_conversation(world.snake if snake else world.npcs[0], world.npcs[1], "Take a quiet rest")
    meeting.arrived = True
    session = session_for(world)
    entered, resume = Event(), Event()

    def provider(provider, api_key, message, snapshot, model, correction="", online_config=None):
        entered.set()
        resume.wait(10)
        return ResidentTurnResponse(parts=[dict(text="I could use a quiet moment. Would you like to sit here?")])

    with patch("ai.generation._provider_request", provider):
        try:
            session.request_conversation_dialogue(meeting)
            worker = session.requests.workers[(1, meeting.id)]
            row = dict(reached_provider=entered.wait(5), before=state(world, meeting))
            session.next_day()
            row["after"] = dict(state=state(world, meeting), worker_cancelled=worker.control.cancelled.is_set(),
                                tracked_requests=list(session.conversation_requests))
            resume.set()
            worker.thread.join(5)
            replies = session.requests.poll(1)
            for request_id, result, error, failed, rewritten in replies:
                session.accept_result(request_id, result, error, failed, rewritten, session_id=1)
            row["late_replies"] = [dict(id=i, error=error) for i, result, error, failed, rewritten in replies]
            row["after_late_replies"] = state(world, meeting)
            return row
        finally:
            resume.set()
            session.requests.cancel_all()


def day_button(*, bed=False, paused=False):
    import pygame
    from constants import PLAYER_ROOM_LOCATION
    from ui.screens.game import GameScreen
    world = make_world()
    world.mode = "player" if bed else "spectator"
    world.paused = paused
    meeting = world.start_conversation(*world.npcs[:2], "A quiet rest")
    session = session_for(world)
    screen = GameScreen()
    app = SimpleNamespace(simulation=world, conversations=session)
    if bed:
        world.player.location = screen.location = PLAYER_ROOM_LOCATION
        button = screen.bed_advance_button
    else:
        button = screen.clock_button
    event = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=button.rect.center)
    if bed:
        screen.handle_bed_event(app, event)
    else:
        screen.handle_clock_event(app, event)
    return state(world, meeting)


def cancelled_welcome():
    from conversation_cases import approach_welcome
    from simulation.autonomy import awaiting_arrival_greeting, next_arrival_to_greet
    world = make_world()
    world.next_day()
    meeting = approach_welcome(world)
    newcomer = meeting.recipient
    session_for(world).next_day()
    return dict(state=state(world, meeting), awaiting_cancelled_welcome=awaiting_arrival_greeting(newcomer, world),
                next_to_greet=next_arrival_to_greet(world).name if next_arrival_to_greet(world) else None,
                restored_records=[r.status for r in restore_simulation(capture_world(world)).history])


def creation_continues():
    from simulation.activity import Behavior
    from simulation.apartments import enter
    from simulation.autonomy import arrival_greeter
    world = make_world()
    # The greeter leaves any activity to welcome the dawn arrival, so observe someone else.
    creator = next(npc for npc in world.npcs if npc is not arrival_greeter(world))
    with patch.object(creator.rng, "choice", lambda options: Behavior.PAINT):
        enter(creator, world)
    job = creator.creative_job
    before = dict(day=world.day, behavior=str(creator.behavior), job=job.id if job else None)
    session_for(world).next_day()
    return dict(before=before, after=dict(day=world.day, behavior=str(creator.behavior),
                job=creator.creative_job.id if creator.creative_job else None,
                still_creative=bool(creator.creative_job and world.is_creative_job(creator, creator.creative_job))))


def observations():
    cases = dict(queued=lambda: not_started(), walking=lambda: not_started(walking=True),
        snake_queued=lambda: not_started(snake=True),
        generating=lambda: during_generation(), snake_generating=lambda: during_generation(snake=True),
        bed_button=lambda: day_button(bed=True), spectator_button=lambda: day_button(),
        paused_bed_button=lambda: day_button(bed=True, paused=True),
        paused_spectator_button=lambda: day_button(paused=True),
        cancelled_welcome=cancelled_welcome, creation_continues=creation_continues)
    rows = {}
    for label, case in cases.items():
        try:
            rows[label] = case()
        except Exception as exc:
            rows[label] = dict(error=type(exc).__name__, detail=str(exc))
    return rows


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    output = OUTPUT / "observations.json"
    output.write_text(json.dumps(observations(), indent=2, ensure_ascii=False), encoding="utf-8")
    print(output)
