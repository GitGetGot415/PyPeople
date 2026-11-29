"""Judy's arrival story and the incoming introduction in Player mode."""

from dialogue.arrival import (
    PLAYER_WELCOME_REASON, STARTING_ENCOUNTER_SUMMARY, STARTING_EXPERIENCE, welcome_text,
)
from simulation.player_records import PlayerCallReason
from constants import ARRIVAL_LOCATION, STARTING_DAY, CONVERSATION_COMPLETED


PLAYER_START_ENCOUNTER = "player-start-encounter"


def starting_encounter(world, resident_id=None):
    """The authored first-day meeting, retained as ordinary firsthand knowledge."""
    return next((fact for fact in world.facts if fact.source_id == PLAYER_START_ENCOUNTER
                 and fact.kind == "snake_claim"
                 and (resident_id is None or fact.object_id == resident_id)), None)


def starting_dialogue_context(world, resident_id):
    return STARTING_EXPERIENCE if starting_encounter(world, resident_id) else ""


def remember_starting_encounter(world, resident):
    from simulation.social.information import add_fact

    if starting_encounter(world, resident.id) is None:
        add_fact(world, "snake_claim", world.snake, resident, PLAYER_START_ENCOUNTER, None,
                 STARTING_ENCOUNTER_SUMMARY.format(resident=resident.name), [resident, world.snake])


def prepare_welcome(world, greeter, newcomer):
    """Choose the opening from the starting roster and committed conversation history."""
    # Starting residents already know Judy, including those who left before this welcome.
    met = {person.id for person in (*world.npcs, *world.archived) if person.arrival_day == STARTING_DAY}
    for record in world.history:
        if record.includes(greeter) and any(turn.speaker_id == greeter.id and turn.text.strip() != "?"
                                            for turn in record.turns):
            met.update(record.participant_ids)
    met.difference_update((greeter.id, world.snake.id))
    if newcomer.id in met:
        return ""
    if not met:
        remember_starting_encounter(world, greeter)
    return welcome_text(greeter.character["Name"], len(met), world.day - greeter.arrival_day)


def prepare_player_start(world):
    """Set the player's arrival day and give Judy her prior encounter."""
    from simulation.maps import door_point

    resident = world.npcs[0]
    remember_starting_encounter(world, resident)
    world.day = STARTING_DAY + len(world.npcs)
    resident.location = ARRIVAL_LOCATION
    resident.x, resident.y = door_point(resident.room_number)


def start_player_introduction(world):
    from simulation.player import start_call

    judy = world.npcs[0]
    start_call(world, judy, PlayerCallReason(key=f"introduction:{judy.id}", kind="introduction",
                               reference=world.player.id, reason=PLAYER_WELCOME_REASON))


def valid_introduction_call(world, npc, call, *, interaction):
    return (call.reference == world.player.id and call.key == f"introduction:{npc.id}"
            and starting_encounter(world, npc.id) is not None
            and bool(interaction and interaction.kind == "resident"
                     and interaction.npc_id == npc.id and interaction.incoming))


def player_question_opening(world, npc):
    """A player-initiated meeting starts with an immediate, neutral question mark."""
    from dialogue.history import ConversationRecord
    from dialogue.identity import actor_catalog, name_forms
    from simulation.maps import active_player
    from simulation.player import clear_call, owns_resident

    if not active_player(world) or not owns_resident(world, npc):
        return None
    text = "?"
    record = world.record_by_id(world.player_interaction.record_id)
    if record is None:
        record = ConversationRecord(("You", npc.name), "Conversation with the player", CONVERSATION_COMPLETED,
                                    origin="autonomous" if world.player_interaction.incoming else "player",
                                    participant_ids=[world.player.id, npc.id])
        record.intended_subjects = {"You": "Talking to this resident.", npc.name: "Listen to the player."}
        record.name_forms = name_forms(actor_catalog(world))
        world.history.append(record)
    record.status = CONVERSATION_COMPLETED
    record.error = ""
    record.add_turn(npc.name, text, [{"text": text, "emotion": {"name": "neutral", "intensity": 0}}], speaker_id=npc.id)
    world.player_interaction.record_id = record.id
    world.player_interaction.pending_request = None
    from simulation.interactions import observe_conversation
    observe_conversation(world, record, world.player, npc, accepted=True)
    npc.reply, npc.rewritten_reply, npc.player_reply.closing = text, "", False
    npc.set_emotion("neutral", 0)
    if not npc.unread_player_reply:
        clear_call(npc)
    return record
