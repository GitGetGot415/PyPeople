"""Inspect current conversation prompts; optionally sample a configured local provider."""
import argparse
import json
from pathlib import Path
from dataclasses import asdict
from review_garden_conflict import world_case, confrontation, observation, repeated_harvest_world
from simulation.social.records import claim_by_id
from ai import generation as llm


def scenarios():
    world = world_case()
    first, second = world.npcs[:2]
    yield "ordinary", world, world.start_conversation(first, second, "Talk about life here")
    world, collector, listener = repeated_harvest_world()
    claim = next(b.claim_id for b in world.snake.beliefs if claim_by_id(world, b.claim_id).subject_id == collector.id)
    yield "snake_repeated_harvest", world, world.start_conversation(world.snake, listener,
          "Use the witnessed harvest to provoke distrust of the collector", focus_claim_id=claim)
    world = world_case(count=7)
    collector = world.npcs[0]
    collector.x, collector.y = world.tree.interaction_point
    while world.tree.fruit:
        world.harvest(collector, 1)
    claim = next(b.claim_id for b in world.snake.beliefs if claim_by_id(world, b.claim_id).subject_id == collector.id)
    yield "snake_empty_tree", world, world.start_conversation(world.snake, world.npcs[1],
          "Discuss the collector taking all the apples", focus_claim_id=claim)
    world, meeting, _ = confrontation()
    yield "confrontation", world, meeting


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--model", default=llm.DEFAULT_OLLAMA_MODEL)
    args = parser.parse_args()
    rows = {}
    for label, world, meeting in scenarios():
        for actor in (meeting.initiator, meeting.recipient):
            if actor.destination is not None:
                actor.x, actor.y = actor.destination
                actor.destination = None
        meeting.update(0)
        snapshot = meeting.snapshot(world.tree, world.npcs)
        from dialogue.context import resident_turn_snapshot
        prepared = llm.prepare_request("", resident_turn_snapshot(snapshot, llm._resident_draft()))
        row = dict(snapshot=snapshot, first_turn=asdict(prepared), provider_called=args.live)
        if args.live:
            try:
                result = llm.request_response("ollama", "", "Write this conversation", snapshot, ollama_model=args.model)
                row["generated"] = result.model_dump()
                meeting.set_response(result, reading=True)
                row["held_effects"] = observation(world)
                meeting.update(0)
                row["released_effects"] = observation(world)
            except Exception as exc:
                row["diagnostic"] = str(exc)
        rows[label] = row
    output = Path(__file__).parent / "artifacts" / "current_conversations.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
