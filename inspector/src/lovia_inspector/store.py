"""The record: one sqlite file in the extension's own directory.

A run's hooks put references on the store's queue and return; one worker
thread serialises, hashes and writes them. It is the only writer, and prunes
and clears on the same thread, so a call still queued never loses a blob to
them. Routes read through connections of their own (WAL).

Content is stored once: each transcript entry and each tool-schema list is a
blob named by the hash of its JSON, and a call keeps the list of hashes it
sent.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import logging
import queue
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lovia.transcript import (
    AssistantTextEntry,
    InputEntry,
    ReasoningEntry,
    ToolCallEntry,
    ToolResultEntry,
    entry_to_dict,
)

log = logging.getLogger("lovia_inspector")

#: How long a call is kept.
DAYS = 7
#: The most the file may hold; past it the oldest runs go.
CAP = 200 * 1024 * 1024
#: An entry whose JSON is longer keeps only the ends of its long strings.
ENTRY_MAX = 256_000
#: How much of each end.
KEEP = 64_000
#: Written bytes between two looks at the file's size.
CHECK_EVERY = 8 * 1024 * 1024
#: Seconds between two prunes of what is past its days.
PRUNE_EVERY = 86_400
#: Seconds of writes one commit takes in: a read waits for its own (``flush``).
COMMIT_AFTER = 1.0
#: A call's list of entries is kept in runs of this many, each stored once:
#: a transcript only grows at its end, so calls share all but the last run.
CHUNK = 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS blobs (
    hash TEXT PRIMARY KEY, body BLOB NOT NULL, size INTEGER NOT NULL,
    kind TEXT NOT NULL, name TEXT
);
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL, run_id TEXT NOT NULL, turn INTEGER,
    started_at REAL NOT NULL, ended_at REAL, status TEXT NOT NULL, model TEXT,
    view BLOB NOT NULL, chunks INTEGER NOT NULL, tools_hash TEXT NOT NULL,
    injected INTEGER NOT NULL,
    input_tokens INTEGER, output_tokens INTEGER, cache_read INTEGER, cache_write INTEGER,
    context_window INTEGER, finish_reason TEXT, retries TEXT, error TEXT,
    out_first INTEGER, out_last INTEGER, returned TEXT
);
CREATE INDEX IF NOT EXISTS calls_by_chat ON calls (session_id, id);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL, run_id TEXT NOT NULL, at REAL NOT NULL,
    after_call_id INTEGER NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS decisions_by_chat ON decisions (session_id, id);
"""


def _dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _stub(part: dict[str, Any]) -> dict[str, Any]:
    """An image or file that carries its bytes, as its size and a hash."""
    data = part.get("data")
    if not isinstance(data, str):
        return part
    kept = {k: v for k, v in part.items() if k != "data" and v is not None}
    return {
        **kept,
        "bytes": len(data) * 3 // 4,
        "sha": hashlib.sha256(data.encode()).hexdigest()[:16],
    }


def _chars(content: Any) -> int:
    if isinstance(content, str):
        return len(content)
    return sum(len(getattr(part, "text", "") or "") for part in content or [])


def project(entry: Any, names: dict[str, str]) -> tuple[str, str | None, int, dict[str, Any]]:
    """An entry as it is stored: its kind, a name (the tool's, or who wrote a
    message), its size in characters, and its JSON without what the model is
    never sent. ``names`` maps the tool call ids seen so far to their tools."""
    if isinstance(entry, ToolResultEntry) and entry.raw is not None:
        entry = dataclasses.replace(entry, raw=None)  # may be any object, and large
    data = entry_to_dict(entry)
    data.pop("raw", None)
    for key in ("content", "parts"):
        if isinstance(data.get(key), list):
            data[key] = [_stub(part) for part in data[key]]
    if isinstance(entry, InputEntry):
        return entry.role, entry.origin, _chars(entry.content), data
    if isinstance(entry, ToolCallEntry):
        names[entry.call_id] = entry.name
        return "tool_call", entry.name, len(entry.arguments), data
    if isinstance(entry, ToolResultEntry):
        return "tool_result", names.get(entry.call_id), len(entry.output), data
    if isinstance(entry, AssistantTextEntry):
        return "assistant", None, len(entry.content), data
    if isinstance(entry, ReasoningEntry):
        return "reasoning", None, len(entry.content), data
    return str(data.get("type", "entry")), None, len(_dumps(data)), data


def _cut(value: Any, keep: int) -> Any:
    """``value`` with each long string down to ``keep`` characters at each end."""
    if isinstance(value, str) and len(value) > 2 * keep:
        return f"{value[:keep]}\n[… {len(value) - 2 * keep} …]\n{value[-keep:]}"
    if isinstance(value, list):
        return [_cut(item, keep) for item in value]
    if isinstance(value, dict):
        return {key: _cut(item, keep) for key, item in value.items()}
    return value


def unpack(body: bytes) -> Any:
    return json.loads(zlib.decompress(body))


def _shared(a: list[int], b: list[int]) -> int:
    """How many items the two lists start with in common."""
    low, high = 0, min(len(a), len(b))
    if a[:high] == b[:high]:
        return high
    while low < high:  # slices compare in C: no walk in Python
        mid = (low + high + 1) // 2
        if a[:mid] == b[:mid]:
            low = mid
        else:
            high = mid - 1
    return low


def _pack(hashes: list[str]) -> bytes:
    return bytes.fromhex("".join(hashes))


def _hashes(packed: bytes) -> list[str]:
    text = packed.hex()
    return [text[at : at + 16] for at in range(0, len(text), 16)]


def read_view(db: sqlite3.Connection, view: bytes, chunks: int) -> list[str]:
    """The hashes of the entries a call sent, in order. Its first ``chunks``
    hashes name blobs that each hold :data:`CHUNK` of them."""
    hashes = _hashes(view)
    out: list[str] = []
    for digest in hashes[:chunks]:
        (body,) = db.execute("SELECT body FROM blobs WHERE hash = ?", (digest,)).fetchone()
        out += _hashes(body)
    return out + hashes[chunks:]


@dataclass(eq=False)
class Leg:
    """One core run. ``live`` belongs to the loop, the rest to the worker.

    A call's entries are mostly the last call's, the same objects in the same
    places, so only what follows the part the two share is serialised and
    hashed. ``sent`` holds the last call's entries themselves: while it does,
    none of their ``id``\\ s can pass to a new object.
    """

    session_id: str
    run_id: str
    #: A call is open: the loop's side of it.
    live: bool = False
    #: The leg's latest call, open or closed.
    row: int | None = None
    #: The last call's entries, their ``id``\\ s and their hashes.
    sent: tuple[list[Any], list[int], list[str]] = field(default_factory=lambda: ([], [], []))
    #: The chunks and the tool list already stored, by content.
    stored: dict[bytes, str] = field(default_factory=dict)
    tools: tuple[list[Any], str] | None = None
    names: dict[str, str] = field(default_factory=dict)
    retries: list[dict[str, Any]] = field(default_factory=list)
    epoch: int = -1


class Store:
    def __init__(self, data: Path) -> None:
        self.path = data / "inspector.db"
        self._settings = data / "settings.json"
        self.paused = False
        with contextlib.suppress(OSError, ValueError):
            self.paused = bool(json.loads(self._settings.read_text("utf-8")).get("paused"))
        self._queue: queue.SimpleQueue[Any] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        #: Goes up when blobs are deleted: a leg's cached hashes are unproven.
        self._epoch = 0
        self._pruned = 0.0
        self._grown = 0

    # ------------------------------------------------------------- threads -

    def start(self) -> None:
        """Make the file, so a route can read at once, and start the worker."""
        db = self._connect()
        # No run outlives the server: a call still open was cut with it.
        db.execute("UPDATE calls SET status = 'cut' WHERE status = 'running'")
        db.commit()
        db.close()
        self._thread = threading.Thread(target=self._work, name="lovia-inspector", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            self._queue.put(None)
            self._thread.join()
            self._thread = None

    def put(self, job: Callable[..., None], *args: Any) -> None:
        """Hand ``job(db, *args)`` to the worker. From the loop: one append."""
        self._queue.put((job, args, None))

    def run(self, job: Callable[..., None], *args: Any) -> None:
        """The same, waiting until it is written. Never from the loop."""
        done = threading.Event()
        self._queue.put((job, args, done))
        if not done.wait(60):
            raise TimeoutError("the inspector's writer did not answer")

    def flush(self) -> None:
        """Wait until everything queued so far is written."""
        self.run(lambda db: None)

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self._settings.write_text(json.dumps({"paused": paused}), "utf-8")

    @contextlib.contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """A connection of the caller's own, for one read: everything read
        through it is the record at one moment, so a call is never seen
        without the blobs it names."""
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN")
            yield db
        finally:
            db.close()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        # Before the first table: lets a prune hand pages back to the disk.
        db.execute("PRAGMA auto_vacuum = INCREMENTAL")
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")
        db.executescript(SCHEMA)
        return db

    def _work(self) -> None:
        db = self._connect()
        self._tend(db, force=True)
        due: float | None = None  # when what is written so far is committed
        while True:
            # Wake for the commit, and for the day's prune on an idle server.
            wait = self._pruned + PRUNE_EVERY - time.time()
            if due is not None:
                wait = min(wait, due - time.monotonic())
            try:
                item = self._queue.get(timeout=max(0.0, wait))
            except queue.Empty:
                item = ()
            if item is None:
                break
            done = None
            if item:
                job, args, done = item
                try:
                    job(db, *args)
                except Exception:  # one call's trouble must not end the recording
                    log.exception("inspector: %s", getattr(job, "__name__", job))
                due = due or time.monotonic() + COMMIT_AFTER
            if done is not None or not item or time.monotonic() >= due:
                db.commit()
                self._tend(db)
                due = None
            if done is not None:
                done.set()
        db.commit()
        db.close()

    # -------------------------------------------------------------- writes -

    def _blob(
        self, db: sqlite3.Connection, kind: str, name: str | None, size: int, data: Any
    ) -> str:
        text = _dumps(data)
        raw = text.encode("utf-8", "surrogatepass")
        digest = hashlib.sha256(raw).hexdigest()[:16]
        if db.execute("SELECT 1 FROM blobs WHERE hash = ?", (digest,)).fetchone() is None:
            if len(raw) > ENTRY_MAX:
                # KEEP is bytes: as characters, at this entry's bytes per character.
                data = _cut(data, KEEP * len(text) // len(raw))
                if isinstance(data, dict):
                    data["truncated"] = len(raw)
                raw = _dumps(data).encode("utf-8", "surrogatepass")
            body = zlib.compress(raw)
            db.execute("INSERT INTO blobs VALUES (?, ?, ?, ?, ?)", (digest, body, size, kind, name))
            self._grown += len(body)
        return digest

    def _chunk(self, db: sqlite3.Connection, leg: Leg, packed: bytes) -> str:
        digest = leg.stored.get(packed)
        if digest is None:
            digest = leg.stored[packed] = hashlib.sha256(packed).hexdigest()[:16]
            db.execute(
                "INSERT OR IGNORE INTO blobs VALUES (?, ?, ?, 'view', NULL)",
                (digest, packed, CHUNK),
            )
        return digest

    def open_call(
        self,
        db: sqlite3.Connection,
        leg: Leg,
        at: float,
        turn: int,
        model: str | None,
        injected: int,
        entries: list[Any],
        tools: list[Any],
        out_first: int,
    ) -> None:
        if leg.epoch != self._epoch:
            leg.sent = ([], [], [])
            leg.stored.clear()
            leg.tools = None
            leg.epoch = self._epoch
        ids = list(map(id, entries))
        same = _shared(leg.sent[1], ids)
        hashes = leg.sent[2][:same] + [
            self._blob(db, *project(entry, leg.names)) for entry in entries[same:]
        ]
        leg.sent = (entries, ids, hashes)
        whole = len(hashes) - len(hashes) % CHUNK
        view = [
            self._chunk(db, leg, _pack(hashes[at : at + CHUNK])) for at in range(0, whole, CHUNK)
        ]
        packed = _pack(view + hashes[whole:])
        if leg.tools is None or leg.tools[0] != tools:
            leg.tools = (tools, self._blob(db, "tools", None, len(tools), tools))
        leg.retries = []
        leg.row = db.execute(
            "INSERT INTO calls (session_id, run_id, turn, started_at, status, model, view,"
            " chunks, tools_hash, injected, out_first)"
            " VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?, ?, ?)",
            (
                leg.session_id,
                leg.run_id,
                turn,
                at,
                model,
                packed,
                len(view),
                leg.tools[1],
                injected,
                out_first,
            ),
        ).lastrowid
        self._grown += len(packed)

    def retry(
        self, db: sqlite3.Connection, leg: Leg, attempt: int, delay: float, error: BaseException
    ) -> None:
        leg.retries.append(
            {
                "attempt": attempt,
                "delay": delay,
                "error": type(error).__name__,
                "status": getattr(error, "status_code", None),
                "message": str(error)[:200],
            }
        )
        db.execute("UPDATE calls SET retries = ? WHERE id = ?", (json.dumps(leg.retries), leg.row))

    def close_call(
        self,
        db: sqlite3.Connection,
        leg: Leg,
        status: str,
        took: float,
        error: BaseException | None = None,
        usage: Any = None,
        window: int | None = None,
        finish: str | None = None,
        out_last: int | None = None,
        produced: Iterable[Any] = (),
    ) -> None:
        returned = {"text": 0, "calls": 0}
        for entry in produced:
            if isinstance(entry, AssistantTextEntry):
                returned["text"] += len(entry.content)
            elif isinstance(entry, ToolCallEntry):
                returned["calls"] += 1
        db.execute(
            "UPDATE calls SET status = ?, ended_at = started_at + ?, error = ?,"
            " input_tokens = ?, output_tokens = ?, cache_read = ?, cache_write = ?,"
            " context_window = ?, finish_reason = ?, out_last = ?, returned = ? WHERE id = ?",
            (
                status,
                took,
                None if error is None else (str(error) or type(error).__name__)[:1000],
                getattr(usage, "input_tokens", None),
                getattr(usage, "output_tokens", None),
                getattr(usage, "cache_read_tokens", None),
                getattr(usage, "cache_write_tokens", None),
                window,
                finish,
                out_last,
                json.dumps(returned) if status == "ok" else None,
                leg.row,
            ),
        )

    def decide(
        self, db: sqlite3.Connection, leg: Leg, at: float, kind: str, data: dict[str, Any]
    ) -> None:
        """A decision of the framework's, filed after the chat's latest call."""
        packed = json.dumps(data)
        # A run resumed at a call it had asked about asks about it again.
        if (
            kind == "approval"
            and db.execute(
                "SELECT 1 FROM decisions WHERE session_id = ? AND kind = 'approval' AND data = ?",
                (leg.session_id, packed),
            ).fetchone()
        ):
            return
        after = leg.row
        if after is None:
            after = db.execute(
                "SELECT max(id) FROM calls WHERE session_id = ?", (leg.session_id,)
            ).fetchone()[0]
        db.execute(
            "INSERT INTO decisions (session_id, run_id, at, after_call_id, kind, data)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (leg.session_id, leg.run_id, at, after or 0, kind, packed),
        )

    # ------------------------------------------------------------- deletes -

    def forget(self, db: sqlite3.Connection, session_ids: list[str] | None) -> None:
        """Delete those chats' records; ``None``: every chat's."""
        for table in ("calls", "decisions"):
            if session_ids is None:
                db.execute(f"DELETE FROM {table}")
            else:
                db.executemany(
                    f"DELETE FROM {table} WHERE session_id = ?", [(s,) for s in session_ids]
                )
        self._sweep(db)

    def rewound(
        self, db: sqlite3.Connection, session_id: str, kept: dict[str, int], before: float
    ) -> None:
        """The chat was rewound: delete the calls it cut. ``kept`` is each
        run's last entry still in the chat; a call goes when what it produced
        starts past it (one that produced nothing stays while the entry
        before it does). Calls from ``before`` on, and one still open, belong
        to a run that started since. With them go their runs' decisions since
        the last call that stays: what shaped a call now gone (a compaction),
        and what was asked about one (an approval)."""
        rows = db.execute(
            "SELECT id, run_id, out_first, started_at, coalesce(out_last, -1) FROM calls"
            " WHERE session_id = ? AND status != 'running' AND started_at < ?",
            (session_id, before),
        ).fetchall()

        def cut(row: Any) -> bool:
            _, run, first, _, last = row
            still = kept.get(run, -1)
            return first > still if last >= first else first > still + 1

        gone = [row for row in rows if cut(row)]
        if not gone:
            return
        db.executemany("DELETE FROM calls WHERE id = ?", [(row[0],) for row in gone])
        for run in {row[1] for row in gone}:
            last = max((row[0] for row in rows if row[1] == run and row not in gone), default=-1)
            db.execute(
                "DELETE FROM decisions WHERE session_id = ? AND run_id = ? AND at < ?"
                " AND (after_call_id > ? OR (after_call_id = ? AND kind != 'approval'))",
                (session_id, run, before, last, last),
            )
        self._sweep(db)

    def _sweep(self, db: sqlite3.Connection) -> None:
        """Delete the blobs no call names any more."""
        live: set[str] = set()
        chunks: set[str] = set()
        for view, n, tools_hash in db.execute("SELECT view, chunks, tools_hash FROM calls"):
            hashes = _hashes(view)
            chunks.update(hashes[:n])
            live.update(hashes[n:])
            live.add(tools_hash)
        for digest in chunks:
            live.update(read_view(db, bytes.fromhex(digest), 1))
        live |= chunks
        gone = [(h,) for (h,) in db.execute("SELECT hash FROM blobs") if h not in live]
        if gone:
            db.executemany("DELETE FROM blobs WHERE hash = ?", gone)
            self._epoch += 1

    @staticmethod
    def used(db: sqlite3.Connection) -> int:
        """Bytes the file holds, without the pages it has free."""
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        free = db.execute("PRAGMA freelist_count").fetchone()[0]
        return int((pages - free) * db.execute("PRAGMA page_size").fetchone()[0])

    def _tend(self, db: sqlite3.Connection, force: bool = False) -> None:
        """Prune at start, then once a day, or when the file may be past its cap."""
        now = time.time()
        if not force and now - self._pruned < PRUNE_EVERY:
            if self._grown < CHECK_EVERY:
                return
            self._grown = 0
            if self.used(db) <= CAP:
                return
        self._pruned, self._grown = now, 0
        try:
            self.prune(db, now)
        except Exception:
            log.exception("inspector: prune")

    def prune(self, db: sqlite3.Connection, now: float, cap: int = CAP) -> None:
        cutoff = now - DAYS * 86_400
        db.execute("DELETE FROM calls WHERE started_at < ?", (cutoff,))
        db.execute("DELETE FROM decisions WHERE at < ?", (cutoff,))
        self._sweep(db)
        while self.used(db) > cap:
            runs = db.execute(
                "SELECT run_id FROM calls GROUP BY run_id ORDER BY min(id)"
            ).fetchall()
            if not runs:
                break
            oldest = runs[: max(1, len(runs) // 10)]  # the oldest tenth at a time
            for table in ("calls", "decisions"):
                db.executemany(f"DELETE FROM {table} WHERE run_id = ?", oldest)
            self._sweep(db)
        db.commit()
        # It frees a page per row it returns: read them all.
        db.execute("PRAGMA incremental_vacuum").fetchall()
        db.commit()
