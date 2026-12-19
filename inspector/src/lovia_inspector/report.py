"""What the page reads: a chat's calls grouped by the message that started
them, and one call's request as a diff against the call before it. Plain
functions over a connection of the caller's; nothing here writes."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from typing import Any

from .store import read_view, unpack

#: Longest label of a group: the start of its message.
LABEL_MAX = 60
#: A provider's prompt cache is gone after about this long without a call.
CACHE_TTL = 300


def missed(cache_read: int | None, expected: int) -> bool:
    """Whether a call read less than half of what the call before it left in
    the provider's cache."""
    return expected > 0 and (cache_read or 0) * 2 < expected


def _cached(row: Any) -> int:
    return (row["cache_read"] or 0) + (row["cache_write"] or 0)


def _label(message: dict[str, Any]) -> str | None:
    text = " ".join(str(message.get("content") or "").split())
    return (text[: LABEL_MAX - 1] + "…" if len(text) > LABEL_MAX else text) or None


def _took(row: Any) -> float | None:
    return None if row["ended_at"] is None else row["ended_at"] - row["started_at"]


def mark(db: sqlite3.Connection, session_id: str) -> str:
    """Differs once a run has added to the chat's record. Its calls come one
    after another, so the latest one and the latest decision tell."""
    call = db.execute(
        "SELECT id, status, retries FROM calls WHERE session_id = ? ORDER BY id DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    decided = db.execute(
        "SELECT max(id) FROM decisions WHERE session_id = ?", (session_id,)
    ).fetchone()[0]
    return json.dumps([*(call or ()), decided])


def listing(
    db: sqlite3.Connection,
    session_id: str,
    detail: dict[str, Any],
    entry: tuple[str, int] | None,
) -> dict[str, Any]:
    """The chat's calls under the user messages they answer, the framework's
    decisions between them, and the call ``entry`` (a message's place in the
    chat) names. ``detail`` is lovia's own ``GET /api/sessions/{id}``."""
    calls = db.execute(
        "SELECT id, run_id, started_at, ended_at, status, model, input_tokens, cache_read,"
        " cache_write, context_window, finish_reason, retries, out_first, out_last"
        " FROM calls WHERE session_id = ? ORDER BY id",
        (session_id,),
    ).fetchall()
    decisions = db.execute(
        "SELECT after_call_id, kind, data FROM decisions WHERE session_id = ? ORDER BY id",
        (session_id,),
    ).fetchall()
    messages = detail.get("entries") or []
    approvals = detail.get("approvals") or {}

    # Each run's user messages: the person's own, and whatever started it.
    heads: dict[str, list[dict[str, Any]]] = {}
    for m in messages:
        if m.get("role") == "user" and (at := m.get("at")):
            own = heads.setdefault(at["run"], [])
            if not own or m.get("origin") in (None, "user"):
                own.append(m)

    def head(call: Any) -> dict[str, Any] | None:
        own = heads.get(call["run_id"])
        if not own:
            return None
        fit = [m for m in own if m["at"]["first"] <= call["out_first"]]
        return fit[-1] if fit else own[0]

    def sent(call: Any) -> dict[str, Any]:
        """A run that has not finished names no message yet: what its call
        was sent last, when that is a message."""
        view, chunks, injected = db.execute(
            "SELECT view, chunks, injected FROM calls WHERE id = ?", (call["id"],)
        ).fetchone()
        hashes = read_view(db, view, chunks)
        asked = blob(db, hashes[-1 - injected]) if len(hashes) > injected else None
        if asked is None or asked["kind"] != "user":
            return {}
        content = asked["body"]["content"]
        if not isinstance(content, str):
            content = " ".join(part.get("text") or "" for part in content)
        return {"content": content, "origin": asked["name"]}

    def decision(row: Any) -> dict[str, Any]:
        data = json.loads(row["data"])
        if row["kind"] == "approval":
            settled = approvals.get(data["call_id"]) or {}
            return {"kind": "approval", "name": data["name"], "outcome": settled.get("outcome")}
        if row["kind"] == "compaction":
            return {
                "kind": "compaction",
                "before": data["tokens_before"],
                "after": data["tokens_after"],
                "reactive": data["reactive"],
            }
        return {"kind": row["kind"], **data}

    groups: dict[str, dict[str, Any]] = {}
    expected: dict[str | None, int] = {}
    waiting: list[dict[str, Any]] = []  # decisions that shaped the next call
    last: dict[str, Any] | None = None
    d = 0
    for call in calls:
        while d < len(decisions) and decisions[d]["after_call_id"] < call["id"]:
            item = decision(decisions[d])
            (last["items"] if last and item["kind"] == "approval" else waiting).append(item)
            d += 1
        m = head(call)
        key = f"{call['run_id']}:{m['at']['first'] if m else ''}"
        if key not in groups:
            asked = m or sent(call)
            groups[key] = {
                "key": key,
                "label": _label(asked),
                "mine": asked.get("origin") in (None, "user"),
                "entry": {"run": m["at"]["run"], "index": m["at"]["first"]} if m else None,
                "items": [],
                "calls": 0,
            }
        last = groups[key]
        last["calls"] += 1
        flags = []
        if call["status"] == "ok":
            if missed(call["cache_read"], expected.get(call["model"], 0)):
                flags.append("cache")
            expected[call["model"]] = _cached(call)
        if call["finish_reason"] == "length":
            flags.append("length")
        if call["status"] in ("overflow", "failed"):
            flags.append(call["status"])
        if call["retries"]:
            flags.append("retry")
        last["items"] += waiting
        waiting = []
        last["items"].append(
            {
                "kind": "call",
                "id": call["id"],
                "n": last["calls"],
                "status": call["status"],
                "input": call["input_tokens"],
                "cache_read": call["cache_read"],
                "window": call["context_window"],
                "took": _took(call),
                "flags": flags,
            }
        )
    if last is not None:
        last["items"] += waiting + [decision(row) for row in decisions[d:]]

    selected = None
    if entry is not None:
        run, index = entry
        mine = [m for m in messages if (m.get("at") or {}).get("run") == run]
        at = next(
            (n for n, m in enumerate(mine) if m["at"]["first"] <= index <= m["at"]["last"]), None
        )
        named = mine[at] if at is not None else None
        asked = groups.get(f"{run}:{named['at']['first']}") if named else None
        if named and named.get("role") == "user" and asked:
            selected = next(i["id"] for i in asked["items"] if i["kind"] == "call")
        else:
            # A reply is every message up to the next of the user's, and
            # ``index`` its first entry: the call that wrote its end answers.
            if at is not None:
                for m in mine[at:]:
                    if m.get("role") == "user":
                        break
                    index = m["at"]["last"]
            selected = next(
                (
                    c["id"]
                    for c in calls
                    if c["run_id"] == run
                    and c["out_last"] is not None
                    and c["out_first"] <= index <= c["out_last"]
                ),
                None,
            )
    return {
        "session_id": session_id,
        "title": detail.get("title"),
        # A run is going: ask for the mark until it differs from this one.
        "live": detail.get("active_run_id") is not None,
        "mark": mark(db, session_id),
        "groups": list(groups.values()),
        "selected": selected,
        # What a bar is drawn against when a call's window is not known.
        "largest": max((c["input_tokens"] or 0 for c in calls), default=0),
    }


# ---------------------------------------------------------------- one call -


def _meta(db: sqlite3.Connection, hashes: list[str]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    wanted = list(dict.fromkeys(hashes))
    for at in range(0, len(wanted), 500):
        part = wanted[at : at + 500]
        marks = ",".join("?" * len(part))
        for row in db.execute(
            f"SELECT hash, size, kind, name FROM blobs WHERE hash IN ({marks})", part
        ):
            found[row["hash"]] = row
    return found


def _split(view: list[str], injected: int, meta: dict[str, Any]) -> tuple[str | None, list[str]]:
    """A view as its system prompt and the entries after it, without the
    ``injected`` ones at its end."""
    system = view[0] if view and view[0] in meta and meta[view[0]]["kind"] == "system" else None
    return system, view[1 if system else 0 : len(view) - injected]


def diff(prev: list[str] | None, cur: list[str]) -> tuple[list[str], dict[str, int] | None]:
    """Each entry of ``cur`` against the call before: ``same``, ``new``, or
    ``replaced`` (it stands where entries of ``prev`` were). With no call
    before, all but the last are ``earlier``. The second value is set when
    the two stop agreeing before ``prev`` ends: where (counted from 1), and
    how many entries of ``prev`` are gone and how many stand in."""
    if prev is None:
        return ["earlier"] * (len(cur) - 1) + ["new"] * min(1, len(cur)), None
    p = 0
    while p < len(prev) and p < len(cur) and prev[p] == cur[p]:
        p += 1
    if p == len(prev):
        return ["same"] * p + ["new"] * (len(cur) - p), None
    # An entry may be sent more than once: each copy in ``prev`` answers one.
    left = Counter(prev[p:])
    rest = cur[p:]
    kept = []
    for h in rest:
        kept.append(left[h] > 0)
        left[h] -= kept[-1]
    dropped = sum(left.values())
    # What comes after the last entry both have was added, not put in place.
    last = max((i for i, k in enumerate(kept) if k), default=0 if dropped else -1)
    states = ["same"] * p + [
        "same" if k else "replaced" if i <= last else "new" for i, k in enumerate(kept)
    ]
    return states, {"at": p + 1, "dropped": dropped, "replaced": states.count("replaced")}


def _tool_names(db: sqlite3.Connection, digest: str) -> list[str] | None:
    row = db.execute("SELECT body FROM blobs WHERE hash = ?", (digest,)).fetchone()
    if row is None:
        return None
    return [
        str(tool.get("name") or (tool.get("function") or {}).get("name"))
        for tool in unpack(row["body"])
    ]


def call_detail(
    db: sqlite3.Connection, call_id: int, expand: bool = False
) -> dict[str, Any] | None:
    """One call: what it cost, and what it sent against the chat's call
    before it. Runs of unchanged entries are one row unless ``expand``."""
    call = db.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
    if call is None:
        return None
    prev = db.execute(
        "SELECT * FROM calls WHERE session_id = ? AND id < ? ORDER BY id DESC LIMIT 1",
        (call["session_id"], call_id),
    ).fetchone()
    view = read_view(db, call["view"], call["chunks"])
    before = read_view(db, prev["view"], prev["chunks"]) if prev else None
    meta = _meta(db, [*view, call["tools_hash"], *(before[:1] if before else [])])
    system, body = _split(view, call["injected"], meta)
    old_system, old_body = _split(before, prev["injected"], meta) if before else (None, None)
    states, parted = diff(old_body, body)

    def row(digest: str, state: str) -> dict[str, Any]:
        known = meta.get(digest)
        if known is None:  # pruned: past its retention
            return {"hash": digest, "state": state, "gone": True}
        return {
            "hash": digest,
            "state": state,
            "kind": known["kind"],
            "name": known["name"],
            "size": known["size"],
        }

    rows: list[dict[str, Any]] = []
    for i, (digest, state) in enumerate(zip(body, states, strict=True)):
        if parted and i == parted["at"] - 1 and parted["dropped"] and not parted["replaced"]:
            rows.append({"state": "dropped", "count": parted["dropped"]})
        if state in ("same", "earlier") and not expand:
            if rows and rows[-1].get("state") == state and "count" in rows[-1]:
                rows[-1]["count"] += 1
            else:
                rows.append({"state": state, "count": 1})
        else:
            rows.append(row(digest, state))
    rows += [row(digest, "injected") for digest in view[len(view) - call["injected"] :]]

    tools: dict[str, Any] = {"hash": call["tools_hash"], "changed": None}
    if call["tools_hash"] in meta:
        tools["count"] = meta[call["tools_hash"]]["size"]
    if prev is not None:
        tools["changed"] = prev["tools_hash"] != call["tools_hash"]
        if tools["changed"]:
            had = _tool_names(db, prev["tools_hash"])
            has = _tool_names(db, call["tools_hash"])
            if had is not None and has is not None:
                tools["added"] = [n for n in has if n not in had]
                tools["removed"] = [n for n in had if n not in has]
    system_changed = None if prev is None else system != old_system

    compaction = db.execute(
        "SELECT data FROM decisions WHERE session_id = ? AND kind = 'compaction'"
        " AND after_call_id >= ? AND after_call_id < ? ORDER BY id DESC LIMIT 1",
        (call["session_id"], prev["id"] if prev else 0, call_id),
    ).fetchone()

    cache = None
    if call["status"] == "ok" and prev is not None:
        warm = db.execute(
            "SELECT cache_read, cache_write FROM calls WHERE session_id = ? AND id < ?"
            " AND status = 'ok' AND model IS ? ORDER BY id DESC LIMIT 1",
            (call["session_id"], call_id, call["model"]),
        ).fetchone()
        if missed(call["cache_read"], _cached(warm) if warm else 0):  # the list's rule
            idle = call["started_at"] - (prev["ended_at"] or prev["started_at"])
            held = {
                "model": prev["model"] != call["model"],
                "tools": tools["changed"],
                "system": system_changed,
                "compaction": parted and compaction,
                "view": parted and not compaction,
                "idle": idle > CACHE_TTL,
            }
            # Every cause that holds; none: the request starts as the last did.
            cache = {"why": [why for why, holds in held.items() if holds], "idle": idle}

    return {
        "id": call["id"],
        "session_id": call["session_id"],
        "run_id": call["run_id"],
        "status": call["status"],
        "model": call["model"],
        "took": _took(call),
        "input": call["input_tokens"],
        "output": call["output_tokens"],
        "cache_read": call["cache_read"],
        "window": call["context_window"],
        "finish_reason": call["finish_reason"],
        "retries": json.loads(call["retries"] or "[]"),
        "error": call["error"],
        # The run went on to another call: an overflow was answered.
        "resent": db.execute(
            "SELECT 1 FROM calls WHERE run_id = ? AND id > ? LIMIT 1", (call["run_id"], call_id)
        ).fetchone()
        is not None,
        "out_first": call["out_first"],
        "returned": json.loads(call["returned"]) if call["returned"] else None,
        "first": prev is None,
        "system": None if system is None else {**row(system, "system"), "changed": system_changed},
        "tools": tools,
        "rows": rows,
        "parted": parted,
        "cache": cache,
        "compaction": json.loads(compaction["data"]) if compaction else None,
    }


def blob(db: sqlite3.Connection, digest: str) -> dict[str, Any] | None:
    row = db.execute("SELECT * FROM blobs WHERE hash = ? AND kind != 'view'", (digest,)).fetchone()
    if row is None:
        return None
    return {
        "kind": row["kind"],
        "name": row["name"],
        "size": row["size"],
        "body": unpack(row["body"]),
    }
