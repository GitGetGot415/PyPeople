"""Offline conversation observations for the structured-record maintenance change.

Writes review inputs and observations for manual inspection; no expected results.
"""

import argparse
import json
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from pathlib import Path
from types import SimpleNamespace

from conversation_cases import capture_world, orientation_case, resident_case, resident_state
from ai import generation as llm
from persistence.models import SimulationState
from persistence.snapshots import restore_simulation


def stage_material(label, snapshot):
    """Provider material for the same captured conversation, including retries."""
    from conversation_cases import dialogue_turns
    from dialogue import context as dialogue_context
    draft = llm._resident_draft()
    states = [dialogue_context.resident_turn_snapshot(snapshot, draft, **options)
              for options in ({}, {"role": "recipient"}, {"assessment": True},
                              {"role": "recipient", "assessment": True})]
    if snapshot.get("purpose") == "food_request":
        states.append(dialogue_context.resident_turn_snapshot(snapshot, draft, thanks=True))
    draft["turns"] = dialogue_turns(["Would you like to wait here?"])
    states.append(dialogue_context.resident_turn_snapshot(snapshot, draft, closing=True))
    return [dict(kind=state["request_kind"], role=state.get("speaker_role"),
                 prepared=llm.prepare_request("", state), settings=llm.transport_settings(state),
                 corrected=llm.prepare_request("", state, correction="Constructed correction for inspection."),
                 corrected_settings=llm.transport_settings(state, correction="Constructed correction for inspection."))
            for state in states]


def encode(value):
    if isinstance(value, type):
        return value.__name__
    if is_dataclass(value):
        return asdict(value)
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, SimpleNamespace):
        return vars(value)
    raise TypeError(type(value).__name__)


def observations(source=None):
    if source is not None:
        rows = json.loads(source.read_text(encoding="utf-8"))
        for label, row in rows.items():
            snapshot = row["snapshot"]
            request = resident_state(snapshot)
            row.update(request=request, prepared=llm.prepare_request("", request), settings=llm.transport_settings(request))
            row["stages"] = stage_material(label, snapshot)
            restored = restore_simulation(SimulationState.model_validate(row["saved"]))
            row["restored"] = capture_world(restored).model_dump(mode="json")
        return rows
    rows = {}
    for label, construct in (("resident", resident_case), ("orientation", orientation_case),
                             ("food_request", lambda: resident_case(purpose="food_request"))):
        world, interaction, snapshot, *_ = construct()
        request = resident_state(snapshot)
        saved = capture_world(world)
        row = dict(snapshot=snapshot, request=request,
                   prepared=llm.prepare_request("", request),
                   settings=llm.transport_settings(request), saved=saved.model_dump(mode="json"))
        row["stages"] = stage_material(label, snapshot)
        try:
            restored = restore_simulation(saved)
            row["restored"] = capture_world(restored).model_dump(mode="json")
        except ValueError as exc:
            row["restore_error"] = str(exc)
        invalid = deepcopy(saved.model_dump(mode="json"))
        invalid["history"][0]["participant_ids"][0] = "missing-actor"
        try:
            SimulationState.model_validate(invalid)
        except ValueError as exc:
            row["invalid_reference"] = str(exc)
        rows[label] = row
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path, help="Reprepare and restore previously captured inputs for manual comparison.")
    parser.add_argument("--effects", action="store_true", help="Observe constructed accepted effects, unfinished saves and restoration.")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(Path(__file__).resolve().parent / "artifacts"):
        parser.error("--output must stay inside tests/artifacts/.")
    if args.effects and args.source:
        parser.error("Choose --effects or --source.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.effects:
        from structured_effect_cases import effect_observations
        result = effect_observations()
    else:
        result = observations(args.source)
    args.output.write_text(json.dumps(result, default=encode, ensure_ascii=False, indent=2), encoding="utf-8")
