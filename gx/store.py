"""The review queue. SQLite, because one file is enough."""

import json
import sqlite3
import threading
from datetime import UTC, datetime


class Store:
    def __init__(self, path: str = "gx.db"):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""create table if not exists docs (
            id integer primary key, name text not null, schema text not null, text text not null,
            result text not null, status text not null check (status in ('auto','review','approved','rejected')),
            final text, reviewer text, created text not null, reviewed text)""")

    def add(self, name: str, schema: str, text: str, result: dict) -> int:
        final = json.dumps({"values": result["values"], "tables": result["tables"]})
        with self.lock, self.db:
            return self.db.execute(
                "insert into docs (name, schema, text, result, status, final, created) values (?,?,?,?,?,?,?)",
                (name, schema, text, json.dumps(result), result["status"],
                 final if result["status"] == "auto" else None, _now())).lastrowid

    def get(self, doc_id: int) -> dict | None:
        with self.lock:
            row = self.db.execute("select * from docs where id = ?", (doc_id,)).fetchone()
        return _row(row) if row else None

    def queue(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("select * from docs where status = 'review' order by id").fetchall()
        return [{"id": r["id"], "name": r["name"], "schema": r["schema"], "created": r["created"],
                 "issues": len(json.loads(r["result"])["issues"])} for r in rows]

    def decide(self, doc_id: int, status: str, final: dict | None, reviewer: str) -> bool:
        """False if someone else already decided, so two reviewers cannot overwrite each other."""
        with self.lock, self.db:
            cur = self.db.execute(
                "update docs set status=?, final=?, reviewer=?, reviewed=? where id=? and status='review'",
                (status, json.dumps(final) if final else None, reviewer, _now(), doc_id))
            return cur.rowcount == 1

    def labelled(self) -> list[dict]:
        """Human-checked documents: ready-made test cases for the next prompt or model change."""
        with self.lock:
            rows = self.db.execute("select * from docs where status = 'approved' order by id").fetchall()
        return [{"schema": r["schema"], "text": r["text"], "expected": json.loads(r["final"])} for r in rows]

    def stats(self) -> dict:
        with self.lock:
            return dict(self.db.execute("select status, count(*) from docs group by status").fetchall())


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _row(r) -> dict:
    d = dict(r)
    d["result"] = json.loads(d["result"])
    d["final"] = json.loads(d["final"]) if d["final"] else None
    return d
