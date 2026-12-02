"""The memory system: raw buffer, long-term records, secrets vault, and forgetting.

Every record and vault entry keeps a `source_ref` back to where it came from
("buffer:<id>" or "direct:<id>"), so forgetting can cascade.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from .crypto import Crypto
from .db import Database
from .vectors import Index, keyword_score

KINDS = ("person", "commitment", "event", "fact")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class BufferLine:
    id: int
    ts: float
    session: str
    source: str
    speaker: str
    text: str

    @property
    def ref(self) -> str:
        return f"buffer:{self.id}"


@dataclass
class Record:
    id: str
    kind: str
    data: dict[str, Any]
    source_ref: str
    created: float
    updated: float
    due_ts: float | None = None
    status: str | None = None
    last_mentioned: float | None = None
    review_state: str | None = None
    review_since: float | None = None
    notify_state: set[str] = field(default_factory=set)

    @property
    def ref(self) -> str:
        return f"record:{self.id}"

    def text(self, tz=None) -> str:
        d = self.data
        if self.kind == "person":
            parts = [d.get("name", "?")]
            if d.get("relation"):
                parts.append(f"({d['relation']})")
            details = d.get("details") or []
            if details:
                parts.append("- " + "; ".join(details))
            return " ".join(parts)
        if self.kind == "commitment":
            due = ""
            if self.due_ts:
                due = " (due " + datetime.fromtimestamp(self.due_ts, tz).strftime("%a %d %b %H:%M") + ")"
            state = "" if self.status in (None, "open") else f" [{self.status}]"
            if d.get("kind") == "reminder":
                return f"Reminder: {d.get('what', '')}{due}{state}"
            owner = "I" if d.get("owner") == "me" else d.get("owner", "someone")
            to = d.get("to") or ""
            to_txt = "" if not to else (" to me" if to == "me" else f" to {to}")
            return f"{owner} promised{to_txt}: {d.get('what', '')}{due}{state}"
        if self.kind == "event":
            people = ", ".join(d.get("people") or [])
            when = f" on {d['when']}" if d.get("when") else ""
            with_ = f" with {people}" if people else ""
            return f"{d.get('what', '')}{when}{with_}"
        about = f" (about {d['about']})" if d.get("about") else ""
        return f"{d.get('text', '')}{about}"

    def public(self, tz=None) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "data": self.data,
            "text": self.text(tz),
            "due_ts": self.due_ts,
            "status": self.status,
            "last_mentioned": self.last_mentioned,
            "review_state": self.review_state,
            "source_ref": self.source_ref,
            "created": self.created,
        }


@dataclass
class VaultEntry:
    id: str
    text: str
    said_by: str
    source_ref: str
    created: float

    @property
    def ref(self) -> str:
        return f"vault:{self.id}"


class Memory:
    def __init__(self, db: Database, crypto: Crypto, index: Index):
        self.db = db
        self.crypto = crypto
        self.index = index

    # ------------------------------------------------------------------ buffer
    def append(self, text: str, session: str = "default", source: str = "typed",
               speaker: str = "owner", ts: float | None = None) -> BufferLine:
        ts = ts or time.time()
        cur = self.db.execute(
            "INSERT INTO buffer(ts, session, source, speaker, text_enc) VALUES (?,?,?,?,?)",
            (ts, session, source, speaker, self.crypto.encrypt(text)),
        )
        return BufferLine(cur.lastrowid, ts, session, source, speaker, text)

    def _line(self, row) -> BufferLine:
        return BufferLine(row["id"], row["ts"], row["session"], row["source"], row["speaker"],
                          self.crypto.decrypt(row["text_enc"]))

    def buffer_line(self, line_id: int) -> BufferLine | None:
        row = self.db.one("SELECT * FROM buffer WHERE id=?", (line_id,))
        return self._line(row) if row else None

    def buffer_recent(self, limit: int = 50, session: str | None = None) -> list[BufferLine]:
        if session:
            rows = self.db.query("SELECT * FROM buffer WHERE session=? ORDER BY id DESC LIMIT ?", (session, limit))
        else:
            rows = self.db.query("SELECT * FROM buffer ORDER BY id DESC LIMIT ?", (limit,))
        return [self._line(r) for r in reversed(rows)]

    def buffer_unextracted(self, limit: int = 200) -> list[BufferLine]:
        rows = self.db.query(
            "SELECT * FROM buffer WHERE extracted=0 AND speaker!='ash' ORDER BY id LIMIT ?", (limit,))
        return [self._line(r) for r in rows]

    def mark_extracted(self, ids: Iterable[int]) -> None:
        for i in ids:
            self.db.execute("UPDATE buffer SET extracted=1 WHERE id=?", (i,))

    def buffer_search(self, query: str, days: float = 7, k: int = 8) -> list[BufferLine]:
        since = time.time() - days * 86400
        lines = [self._line(r) for r in self.db.query("SELECT * FROM buffer WHERE ts>=? ORDER BY id", (since,))]
        scored = [(keyword_score(query, l.text), l) for l in lines]
        scored = [s for s in scored if s[0] > 0]
        scored.sort(key=lambda s: s[0], reverse=True)
        return sorted((l for _, l in scored[:k]), key=lambda l: l.id)

    def buffer_context(self, line_id: int, before: int = 2, after: int = 2) -> list[BufferLine]:
        rows = self.db.query(
            "SELECT * FROM buffer WHERE id BETWEEN ? AND ? ORDER BY id", (line_id - before, line_id + after))
        return [self._line(r) for r in rows]

    def last_activity_ts(self, exclude_ash: bool = True) -> float | None:
        sql = "SELECT MAX(ts) AS t FROM buffer" + (" WHERE speaker!='ash'" if exclude_ash else "")
        row = self.db.one(sql)
        return row["t"] if row and row["t"] else None

    def purge_buffer(self, older_than_days: float) -> int:
        cutoff = time.time() - older_than_days * 86400
        return self.db.execute("DELETE FROM buffer WHERE ts < ?", (cutoff,)).rowcount

    # ----------------------------------------------------------------- records
    def _record(self, row) -> Record:
        return Record(
            id=row["id"], kind=row["kind"], data=self.crypto.decrypt_json(row["data_enc"]),
            source_ref=row["source_ref"], created=row["created"], updated=row["updated"],
            due_ts=row["due_ts"], status=row["status"], last_mentioned=row["last_mentioned"],
            review_state=row["review_state"], review_since=row["review_since"],
            notify_state=set(filter(None, (row["notify_state"] or "").split(","))),
        )

    def add_record(self, kind: str, data: dict[str, Any], source_ref: str, *, due_ts: float | None = None,
                   status: str | None = None) -> Record:
        if kind not in KINDS:
            raise ValueError(f"unknown record kind {kind}")
        now = time.time()
        rid = new_id(kind[:3])
        name_key = self.crypto.index(data["name"]) if kind == "person" and data.get("name") else None
        if kind == "commitment" and status is None:
            status = "open"
        last_mentioned = now if kind == "person" else None
        self.db.execute(
            """INSERT INTO records(id, kind, data_enc, name_key, due_ts, status, last_mentioned,
               source_ref, created, updated) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (rid, kind, self.crypto.encrypt_json(data), name_key, due_ts, status, last_mentioned,
             source_ref, now, now),
        )
        rec = self.get_record(rid)
        assert rec
        self.index.upsert(rid, rec.text())
        return rec

    def get_record(self, rid: str) -> Record | None:
        row = self.db.one("SELECT * FROM records WHERE id=?", (rid,))
        return self._record(row) if row else None

    def update_record(self, rid: str, *, data: dict[str, Any] | None = None, **cols: Any) -> Record:
        rec = self.get_record(rid)
        if not rec:
            raise KeyError(rid)
        sets, params = ["updated=?"], [time.time()]
        if data is not None:
            sets.append("data_enc=?")
            params.append(self.crypto.encrypt_json(data))
            if rec.kind == "person" and data.get("name"):
                sets.append("name_key=?")
                params.append(self.crypto.index(data["name"]))
        for col, val in cols.items():
            if col not in {"due_ts", "status", "last_mentioned", "review_state", "review_since", "notify_state"}:
                raise ValueError(col)
            if col == "notify_state" and isinstance(val, set):
                val = ",".join(sorted(val))
            sets.append(f"{col}=?")
            params.append(val)
        params.append(rid)
        self.db.execute(f"UPDATE records SET {', '.join(sets)} WHERE id=?", tuple(params))
        rec = self.get_record(rid)
        assert rec
        self.index.upsert(rid, rec.text())
        return rec

    def list_records(self, kind: str | None = None, status: str | None = None) -> list[Record]:
        sql, params = "SELECT * FROM records WHERE 1=1", []
        if kind:
            sql += " AND kind=?"
            params.append(kind)
        if status:
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY COALESCE(due_ts, created)"
        return [self._record(r) for r in self.db.query(sql, tuple(params))]

    def delete_record(self, rid: str) -> bool:
        n = self.db.execute("DELETE FROM records WHERE id=?", (rid,)).rowcount
        self.index.remove(rid)
        return n > 0

    def search(self, query: str, kinds: Iterable[str] | None = None, k: int = 8) -> list[Record]:
        kinds = set(kinds or KINDS)

        def candidates():
            for r in self.list_records():
                if r.kind in kinds:
                    yield r.id, r.text()

        hits = self.index.query(query, k * 3, candidates)
        out: list[Record] = []
        for rid, _ in hits:
            rec = self.get_record(rid)
            if rec and rec.kind in kinds:
                out.append(rec)
            if len(out) >= k:
                break
        return out

    # ---------------------------------------------------------------- persons
    def find_person(self, name: str) -> Record | None:
        if not name:
            return None
        row = self.db.one("SELECT * FROM records WHERE kind='person' AND name_key=?", (self.crypto.index(name),))
        if row:
            return self._record(row)
        matches = self.find_people(name)
        return matches[0] if len(matches) == 1 else None

    def find_people(self, name: str) -> list[Record]:
        """Loose match: full name, first name or alias, case-insensitive."""
        needle = " ".join(name.lower().split())
        out = []
        for p in self.list_records("person"):
            names = [p.data.get("name", "")] + list(p.data.get("aliases") or [])
            for n in names:
                n = n.lower()
                if n == needle or n.split(" ")[0] == needle or needle.split(" ")[0] == n:
                    out.append(p)
                    break
        return out

    def upsert_person(self, name: str, source_ref: str, *, relation: str | None = None,
                      details: Iterable[str] = (), phone: str | None = None, email: str | None = None,
                      aliases: Iterable[str] = ()) -> Record:
        existing = self.find_person(name)
        now = time.time()
        if existing:
            data = dict(existing.data)
            if relation and not data.get("relation"):
                data["relation"] = relation
            known = list(data.get("details") or [])
            for d in details:
                if d and d not in known:
                    known.append(d)
            data["details"] = known
            for key, val in (("phone", phone), ("email", email)):
                if val:
                    data[key] = val
            als = set(data.get("aliases") or [])
            als.update(a for a in aliases if a and a.lower() != data.get("name", "").lower())
            data["aliases"] = sorted(als)
            return self.update_record(existing.id, data=data, last_mentioned=now,
                                      review_state=None, review_since=None)
        data = {"name": name.strip(), "relation": relation or "", "details": [d for d in details if d],
                "aliases": sorted(set(aliases))}
        if phone:
            data["phone"] = phone
        if email:
            data["email"] = email
        return self.add_record("person", data, source_ref)

    def touch_person(self, rid: str) -> None:
        self.update_record(rid, last_mentioned=time.time(), review_state=None, review_since=None)

    # ------------------------------------------------------------------- vault
    def vault_add(self, text: str, said_by: str, source_ref: str) -> VaultEntry:
        vid = new_id("vlt")
        now = time.time()
        self.db.execute(
            "INSERT INTO vault(id, text_enc, said_by_enc, source_ref, created) VALUES (?,?,?,?,?)",
            (vid, self.crypto.encrypt(text), self.crypto.encrypt(said_by or ""), source_ref, now),
        )
        return VaultEntry(vid, text, said_by, source_ref, now)

    def _vault(self, row) -> VaultEntry:
        return VaultEntry(row["id"], self.crypto.decrypt(row["text_enc"]), self.crypto.decrypt(row["said_by_enc"]),
                          row["source_ref"], row["created"])

    def vault_list(self) -> list[VaultEntry]:
        return [self._vault(r) for r in self.db.query("SELECT * FROM vault ORDER BY created")]

    def vault_search(self, query: str, k: int = 5) -> list[VaultEntry]:
        entries = self.vault_list()
        if not query.strip():
            return entries[-k:]
        scored = [(keyword_score(query, f"{e.text} {e.said_by}"), e) for e in entries]
        return [e for s, e in sorted(scored, key=lambda s: s[0], reverse=True) if s > 0][:k]

    def vault_buffer_lines(self, line_ids: Iterable[int], said_by: str = "") -> list[VaultEntry]:
        """Move transcript lines into the vault, so a buffer search can't surface them.

        Anything already extracted from those lines is deleted too: the vault is the only copy.
        """
        moved = []
        for lid in line_ids:
            line = self.buffer_line(lid)
            if not line:
                continue
            moved.append(self.vault_add(line.text, said_by, line.ref))
            for rec in self.records_from(line.ref):
                self.delete_record(rec.id)
            self.db.execute("DELETE FROM buffer WHERE id=?", (lid,))
        return moved

    # ----------------------------------------------------------------- forget
    def records_from(self, source_ref: str) -> list[Record]:
        return [self._record(r) for r in self.db.query("SELECT * FROM records WHERE source_ref=?", (source_ref,))]

    def forget(self, ref: str) -> dict[str, Any]:
        """Delete an item and everything derived from it. Returns what was removed (counts only)."""
        removed = {"buffer": 0, "records": 0, "vault": 0}
        kind, _, ident = ref.partition(":")
        sources: list[str] = []
        if kind == "buffer":
            sources.append(ref)
        elif kind == "record":
            rec = self.get_record(ident)
            if rec:
                removed["records"] += int(self.delete_record(rec.id))
                if rec.source_ref.startswith("buffer:"):
                    # The raw words would still reveal it, so the source line goes as well.
                    sources.append(rec.source_ref)
                elif rec.source_ref.startswith("direct:"):
                    sources.append(rec.source_ref)
        elif kind == "vault":
            row = self.db.one("SELECT source_ref FROM vault WHERE id=?", (ident,))
            removed["vault"] += self.db.execute("DELETE FROM vault WHERE id=?", (ident,)).rowcount
            if row and row["source_ref"].startswith("buffer:"):
                sources.append(row["source_ref"])
        else:
            raise ValueError(f"cannot forget {ref!r}")

        for src in sources:
            for rec in self.records_from(src):
                removed["records"] += int(self.delete_record(rec.id))
            removed["vault"] += self.db.execute("DELETE FROM vault WHERE source_ref=?", (src,)).rowcount
            if src.startswith("buffer:"):
                removed["buffer"] += self.db.execute(
                    "DELETE FROM buffer WHERE id=?", (int(src.split(":")[1]),)).rowcount
        return removed

    def describe(self, ref: str) -> str:
        """Short human description of an item, for 'I'm about to forget X'."""
        kind, _, ident = ref.partition(":")
        if kind == "buffer":
            line = self.buffer_line(int(ident))
            return f'what was said: "{line.text}"' if line else "that line"
        if kind == "record":
            rec = self.get_record(ident)
            return rec.text() if rec else "that item"
        if kind == "vault":
            return "a private item"
        return ref

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict[str, int]:
        out = {"buffer": self.db.one("SELECT COUNT(*) c FROM buffer")["c"],
               "vault": self.db.one("SELECT COUNT(*) c FROM vault")["c"]}
        for k in KINDS:
            out[k] = self.db.one("SELECT COUNT(*) c FROM records WHERE kind=?", (k,))["c"]
        return out


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
