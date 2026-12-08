"""Cache local SQLite: registres per font, avaluacions, estat dels assaigs i historial d'execucions."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import SourceRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT, ok INTEGER,
  stats TEXT, warnings TEXT);
CREATE TABLE IF NOT EXISTS source_records(
  source TEXT, source_id TEXT, run_id INTEGER, record TEXT, PRIMARY KEY(source, source_id));
CREATE TABLE IF NOT EXISTS raw_cache(
  source TEXT, key TEXT, version TEXT, fetched TEXT, payload TEXT, PRIMARY KEY(source, key));
CREATE TABLE IF NOT EXISTS aliases(alias TEXT PRIMARY KEY, trial_key TEXT);
CREATE TABLE IF NOT EXISTS trials(
  trial_key TEXT PRIMARY KEY, first_seen TEXT, last_seen TEXT, last_changed TEXT,
  content_hash TEXT, status_by_source TEXT, included INTEGER);
CREATE TABLE IF NOT EXISTS evaluations(
  trial_key TEXT, eval_hash TEXT, model TEXT, prompt_version INTEGER, method TEXT,
  facts TEXT, created TEXT, PRIMARY KEY(trial_key, eval_hash, model, prompt_version));
CREATE TABLE IF NOT EXISTS events(run_id INTEGER, trial_key TEXT, kind TEXT, detail TEXT);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    # --- execucions ---------------------------------------------------------------------
    def start_run(self) -> int:
        cur = self.db.execute("INSERT INTO runs(started, ok) VALUES (?, 0)", (now_iso(),))
        self.db.commit()
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, ok: bool, stats: dict, warnings: list[str]) -> None:
        self.db.execute("UPDATE runs SET finished=?, ok=?, stats=?, warnings=? WHERE id=?",
                        (now_iso(), int(ok), json.dumps(stats, ensure_ascii=False),
                         json.dumps(warnings, ensure_ascii=False), run_id))
        self.db.commit()

    def first_run_day(self) -> str:
        """Dia (AAAA-MM-DD) de la primera execució: els assaigs vistos aquell dia són el punt de partida."""
        row = self.db.execute("SELECT MIN(started) FROM runs").fetchone()
        return (row[0] or now_iso())[:10]

    def last_runs(self, n: int = 5) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (n,)))

    # --- registres per font (per recuperar-los si una font falla) ---------------------------
    def save_source_records(self, source: str, records: list[SourceRecord], run_id: int) -> None:
        self.db.execute("DELETE FROM source_records WHERE source=?", (source,))
        self.db.executemany(
            "INSERT OR REPLACE INTO source_records VALUES (?,?,?,?)",
            [(source, r.source_id, run_id, json.dumps(r.to_dict(), ensure_ascii=False)) for r in records])
        self.db.commit()

    def load_source_records(self, source: str) -> list[SourceRecord]:
        rows = self.db.execute("SELECT record FROM source_records WHERE source=?", (source,))
        out = []
        for row in rows:
            rec = SourceRecord.from_dict(json.loads(row["record"]))
            rec.stale = True
            out.append(rec)
        return out

    # --- cache de respostes crues (p. ex. detall CTIS, que pesa ~200 KB) ------------------------
    def raw_get(self, source: str, key: str, version: str) -> dict | None:
        row = self.db.execute("SELECT version, payload FROM raw_cache WHERE source=? AND key=?",
                              (source, key)).fetchone()
        if row and version and row["version"] == version:
            return json.loads(row["payload"])
        return None

    def raw_put(self, source: str, key: str, version: str, payload: dict) -> None:
        self.db.execute("INSERT OR REPLACE INTO raw_cache VALUES (?,?,?,?,?)",
                        (source, key, version, now_iso(), json.dumps(payload, ensure_ascii=False)))
        self.db.commit()

    # --- àlies d'identificadors → clau estable de l'assaig ---------------------------------
    def aliases(self) -> dict[str, str]:
        return {r["alias"]: r["trial_key"] for r in self.db.execute("SELECT * FROM aliases")}

    def set_aliases(self, trial_key: str, ids: set[str]) -> None:
        self.db.executemany("INSERT OR REPLACE INTO aliases VALUES (?,?)", [(i, trial_key) for i in ids])

    # --- assaigs i canvis ------------------------------------------------------------------
    def get_trial(self, key: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM trials WHERE trial_key=?", (key,)).fetchone()

    def included_keys(self) -> set[str]:
        return {r["trial_key"] for r in self.db.execute("SELECT trial_key FROM trials WHERE included=1")}

    def upsert_trial(self, key: str, content_hash: str, status_by_source: dict, changed: bool,
                     included: bool, seen_at: str) -> sqlite3.Row:
        prev = self.get_trial(key)
        sbs = json.dumps(status_by_source, sort_keys=True)
        if prev is None:
            self.db.execute("INSERT INTO trials VALUES (?,?,?,?,?,?,?)",
                            (key, seen_at, seen_at, seen_at, content_hash, sbs, int(included)))
        else:
            self.db.execute(
                "UPDATE trials SET last_seen=?, last_changed=?, content_hash=?, status_by_source=?, "
                "included=? WHERE trial_key=?",
                (seen_at, seen_at if changed else prev["last_changed"], content_hash, sbs,
                 int(included), key))
        return self.get_trial(key)

    def mark_not_included(self, keys: set[str]) -> None:
        self.db.executemany("UPDATE trials SET included=0 WHERE trial_key=?", [(k,) for k in keys])

    def add_event(self, run_id: int, key: str, kind: str, detail: str = "") -> None:
        self.db.execute("INSERT INTO events VALUES (?,?,?,?)", (run_id, key, kind, detail))

    def events(self, run_id: int) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM events WHERE run_id=?", (run_id,)))

    # --- avaluacions -----------------------------------------------------------------------
    def get_eval(self, key: str, eval_hash: str, model: str, prompt_version: int) -> dict | None:
        row = self.db.execute(
            "SELECT method, facts FROM evaluations WHERE trial_key=? AND eval_hash=? AND model=? "
            "AND prompt_version=?", (key, eval_hash, model, prompt_version)).fetchone()
        if row:
            facts = json.loads(row["facts"])
            facts["_method"] = row["method"]
            return facts
        return None

    def put_eval(self, key: str, eval_hash: str, model: str, prompt_version: int, method: str,
                 facts: dict) -> None:
        self.db.execute("INSERT OR REPLACE INTO evaluations VALUES (?,?,?,?,?,?,?)",
                        (key, eval_hash, model, prompt_version, method,
                         json.dumps(facts, ensure_ascii=False), now_iso()))
        self.db.commit()

    def commit(self) -> None:
        self.db.commit()
