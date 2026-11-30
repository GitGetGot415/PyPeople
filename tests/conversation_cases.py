"""Isolated conversation scenarios for optional live reviews."""

import json
from copy import deepcopy
from types import SimpleNamespace

from review_paths import ROOT, configure_imports

configure_imports()

from ai import generation as llm
from ai import contracts as llm_contracts
from dialogue import context as dialogue_context
from dialogue import models as dialogue
from simulation.npc import NPC
from simulation.tree import Tree
from simulation.social.information import remember_description
from simulation.world import Simulation
from persistence.snapshots import capture_simulation


def inspect_request(message, snapshot, correction=""):
    """Inspect prompt/context values without making a provider call."""
    instruction, schema, context = llm_contracts._request_context(message, deepcopy(snapshot), correction)
    return instruction, schema, json.dumps(context, ensure_ascii=False, separators=(",", ":"))


from persistence.characters import load_character
REVIEW_PROFILE = load_character(ROOT / "characters" / "judy.json")


def latest_player_request(app):
    """Most recently submitted direct request in small application scenarios."""
    return next(reversed(app.player_requests.values()), None)


def dialogue_turns(texts):
    return [dialogue.ConversationTurn(
        speaker="initiator" if i % 2 == 0 else "recipient",
        parts=[dialogue.ConversationPart(text=text)]) for i, text in enumerate(texts)]


def make_world(*names, characters=None):
    names = names or ("Judy Judge", "Liam Hill")
    tree = Tree(x=500, y=300, fruit=4)
    characters = ({name: {**deepcopy(REVIEW_PROFILE), "Name": name, "Opinions": {}} for name in names}
                  if characters is None else characters)
    people = [NPC(character=deepcopy(characters[name]), display_name=name,
                  id=f"resident-{i}", x=440 + i * 35, y=350, inventory={"fruit": 0})
              for i, name in enumerate(names)]
    world = Simulation(people, tree, assign_goals=False)
    # Ordinary conversation fixtures are arranged in the garden; actual new
    # Player games start at the first-floor elevator.
    world.player.location = "garden"
    world.player.x, world.player.y = 100, 280
    # Conversation scenarios arrange their resources explicitly, independently
    # of the starting inventory used by a new game.
    world.player.inventory["fruit"] = 0
    world.snake.x, world.snake.y = 460, 350
    for person in people:
        remember_description(person)
    return world


def capture_world(world):
    return capture_simulation(world, camera_offset=(0, 0), camera_zoom=1)


def approach_welcome(world):
    """Advance the greeter's real route and meeting approach without a provider."""
    from simulation.autonomy import arrival_greeter, greet_arrivals
    from simulation.locations import update_journey
    greeter = arrival_greeter(world)
    for _ in range(1200):
        greet_arrivals(world)
        if greeter.journey:
            update_journey(greeter, .1)
        meeting = greeter.conversation
        if meeting:
            meeting.update(.1)
            if meeting.arrived:
                return meeting
    raise RuntimeError("The constructed welcome did not reach its meeting point.")


def resident_case(*names, purpose="chat", arrival_focus=False, characters=None):
    world = make_world(*names, characters=characters)
    conversation = world.start_conversation(*world.npcs[:2], "Discuss our current concern", purpose=purpose,
                                            opening_kind="orientation" if arrival_focus else None)
    conversation.arrived = True
    snapshot = conversation.snapshot(world.tree, world.npcs)
    return world, conversation, snapshot


def orientation_case(*names, characters=None):
    """The actual autonomous arrival focus, including competing routine goals."""
    from simulation.social.records import Goal
    world = make_world(*names, characters=characters)
    first, second = world.npcs[:2]
    first.goal = Goal("routine-apple-goal", "obtain_apple", second.id,
        f"Obtain an apple from {second.name}", "I want to secure an apple while keeping my own resources.",
        "Try flattery and bargaining; keep my self-interest private.", "Respect refusal.", world.day, world.day + 2)
    conversation = world.start_conversation(first, second,
        "Discuss the known surroundings and practical routes",
        origin="autonomous", opening_kind="orientation")
    conversation.arrived = True
    return world, conversation, conversation.snapshot(world.tree, world.npcs)


def resident_response(snapshot, texts, **effects):
    return dialogue.ConversationResponse(
        turns=dialogue_turns(texts),
        initiator_opinion=dialogue.OpinionUpdate(person=snapshot["recipient"]["name"], opinion=0,
                                           reason="I appreciate the clear response."),
        recipient_opinion=dialogue.OpinionUpdate(person=snapshot["initiator"]["name"], opinion=0,
                                           reason="I want to understand their position."),
        **(dict(accepted_proposals=[], disclosures=[], third_party_opinions=[], leverage=[]) | effects))


def resident_state(snapshot, response=None, index=0, *, closing=False, assessment=False, role=None):
    """Construct a minimal accepted prefix for focused stage-input tests."""
    draft = llm._resident_draft()
    if response is not None:
        draft["turns"] = deepcopy(response.turns[:index])
        draft["offers"] = {a.proposal_id: a.offer_turn for a in response.accepted_proposals if a.offer_turn < index}
        draft["accepted_proposals"] = [a for a in response.accepted_proposals if a.accept_turn < index]
        if response.gift and response.gift.offer_turn < index:
            draft["gift"] = response.gift.model_copy(deep=True)
            if draft["gift"].accept_turn is not None and draft["gift"].accept_turn >= index:
                draft["gift"].accept_turn = None
        draft["disclosures"] = [SimpleNamespace(**d.model_dump()) for d in response.disclosures if d.turn < index]
        for d in draft["disclosures"]:
            if d.turn + 1 >= index:
                d.listener_stance = None
        for field in ("third_party_opinions", "leverage"):
            draft[field] = [d for d in getattr(response, field) if d.turn < index]
    return dialogue_context.resident_turn_snapshot(snapshot, draft, closing=closing, assessment=assessment, role=role)


