"""Participant-facing view of a knowledge-rating session. No method names."""

from __future__ import annotations

from mgx.config import public_path


def step_of(state: dict) -> str:
    if state["submitted"] or state["status"] == "ended":
        return "done"
    if state["status"] != "started":
        return "intro"
    if not state["named"]:
        return "naming"
    return "rating"


def participant_view(state: dict) -> dict:
    step = step_of(state)
    view = {
        "session_id": state["session_id"],
        "status": state["status"],
        "step": step,
        "total": len(state["items"]),
        "rated": sum(item["score"] is not None for item in state["items"]),
        "submitted": state["submitted"],
        "cursor": state["cursor"] or 1,
        "persons": [],
        "items": [],
    }
    if step == "naming":
        run_id = state["run_id"]
        view["persons"] = [
            {
                "p": person["p"],
                "faces": [public_path(f"/media/{run_id}/face/{face['unit_id']}") for face in person["faces"]],
            }
            for person in state["persons"]
        ]
    if step == "rating":
        view["items"] = [
            {"order": item["order"], "text": item["display_text"], "score": item["score"]}
            for item in state["items"]
        ]
    return view
