"""Compare one-card moves against the same prerequisite checks as the board."""

from __future__ import annotations

import math
import re
from collections.abc import Callable

import engine
from scheduler import DEFAULT_MAX_CREDITS, SUMMER_MAX_CREDITS


def _rows(value, name: str, limit: int) -> list[dict]:
    if not isinstance(value, list) or len(value) > limit or not all(isinstance(r, dict) for r in value):
        raise ValueError(f"Expected at most {limit} {name} records")
    return value


def _label(value, name: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 100 or value.strip() != value:
        raise ValueError(f"Invalid {name}")
    return value


def _code(row: dict) -> str:
    code = engine.normalize_code(_label(row.get("code"), "course code"))
    if code.startswith("PLACEHOLDER") or not re.fullmatch(r"[A-Z]+ [A-Z0-9]{2,6}", code):
        raise ValueError("Invalid course code")
    return code


def _credits(value) -> float:
    # Explicit numeric types exclude JSON booleans. Bounds also reject NaN and infinity.
    if type(value) not in (int, float) or not 0 <= value <= 40:
        raise ValueError("Invalid credit value")
    return value


def preview_moves(plan: dict, check_plan: Callable[[list[dict], list[dict]], dict]) -> dict:
    """Return before/after deltas by card UID, with semesters in board order.

    Only the selected card changes terms. The audit distinguishes attempts by
    (term, code), so separate copies of a course can have different outcomes.
    """
    if not isinstance(plan, dict):
        raise ValueError("Expected a plan")
    uid = _label(plan.get("uid"), "selected uid")
    maximum = _credits(plan.get("max_credits", DEFAULT_MAX_CREDITS))
    if not maximum:
        raise ValueError("max_credits must be positive")
    completed = _rows(plan.get("completed", []), "completed course", 250)
    for row in completed:
        _code(row)
        _credits(row.get("credits", 0))

    # Bound both axes of the repeated audit. Slots use capacity but have no check.
    semesters = _rows(plan.get("semesters"), "semester", 30)
    terms = {}
    cards = {}
    for sem in semesters:
        term = _label(sem.get("term"), "term")
        if term in terms:
            raise ValueError("Duplicate semester")
        terms[term] = _rows(sem.get("courses"), "course", 200)
        for card in terms[term]:
            key = _label(card.get("uid"), "course uid")
            if key in cards or len(cards) >= 200:
                raise ValueError("Expected at most 200 cards with unique uids")
            _credits(card.get("credits"))
            slot = card.get("slot", False)
            if not isinstance(slot, bool) or (slot and card.get("code") is not None):
                raise ValueError("Invalid slot")
            cards[key] = (term, None if slot else _code(card), card)

    if uid not in cards or not cards[uid][1]:
        raise ValueError("Select a course on the board")
    source, code, moving = cards[uid]
    target = _label(plan["to_term"], "destination") if "to_term" in plan else None
    if target and target not in terms:
        raise ValueError("Unknown destination")

    def audit(board):
        checks = check_plan(completed, board)["checks"]
        return {(c["term"], c["code"]): c for c in checks}

    baseline = audit(semesters)
    options = []
    for term in terms:
        if target and target != term:
            continue
        # Always start from the original plan, including when terms are empty.
        candidate = baseline
        destination = terms[term]
        if term != source:
            destination = [*destination, moving]
            board = dict(terms)
            board[source] = [c for c in terms[source] if c["uid"] != uid]
            board[term] = destination
            candidate = audit([{"term": t, "courses": rows} for t, rows in board.items()])

        blocked, resolved, review = [], [], []
        for key, (other_term, other_code, _) in cards.items():
            if key == uid or not other_code:
                continue
            before = baseline[other_term, other_code]
            after = candidate[other_term, other_code]
            if before["ok"] and not after["ok"]:
                blocked.append({"uid": key, "check": after})
            elif (after.get("status") in {"timing_assumed", "placement_assumed"}
                  and before.get("status") != after["status"]):
                review.append({"uid": key, "check": after})
            elif not before["ok"] and after["ok"]:
                resolved.append({"uid": key, "check": before})
            elif not after["ok"] and len(after.get("missing_best_alternative", [])) > len(
                before.get("missing_best_alternative", [])
            ):
                # A course missing one requirement can lose a second. Comparing
                # only the pass bit would silently permit this move in Strict.
                blocked.append({"uid": key, "check": after, "already_blocked": True})

        options.append({
            "term": term,
            "duplicate": any(c["uid"] != uid and cards[c["uid"]][1] == code for c in destination),
            "credits": math.fsum(c["credits"] for c in destination),
            "cap": min(maximum, SUMMER_MAX_CREDITS) if "summer" in term.lower() else maximum,
            "check": candidate[term, code],
            "blocked": blocked,
            "resolved": resolved,
            "review": review,
        })
    return {"uid": uid, "code": code, "from_term": source, "options": options}
