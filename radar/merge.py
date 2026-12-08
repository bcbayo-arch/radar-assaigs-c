"""Deduplicació: uneix registres que comparteixen identificadors (NCT, EU CT, EudraCT, protocol)
o, si no en comparteixen cap, que tenen un títol pràcticament idèntic."""
from __future__ import annotations

from difflib import SequenceMatcher

from .models import SourceRecord, Trial
from .textutil import fold

TITLE_SIMILARITY = 0.93
KEY_PRIORITY = ("NCT", "EUCT", "EUDRACT")


class _UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _norm_title(t: str) -> str:
    return " ".join(fold(t).replace("-", " ").split())


def merge(records: list[SourceRecord], aliases: dict[str, str] | None = None) -> list[Trial]:
    aliases = aliases or {}
    uf = _UnionFind(len(records))
    by_id: dict[str, int] = {}
    for idx, rec in enumerate(records):
        for ident in rec.ids:
            if ident in by_id:
                uf.union(by_id[ident], idx)
            else:
                by_id[ident] = idx
        # Dos registres associats al mateix assaig en execucions anteriors
        for ident in rec.ids:
            known = aliases.get(ident)
            if known and known in by_id:
                uf.union(by_id[known], idx)

    # Títols gairebé idèntics entre fonts diferents (registres sense identificadors comuns)
    titles = [_norm_title(r.title) for r in records]
    for i in range(len(records)):
        for j in range(i + 1, len(records)):
            if records[i].source == records[j].source or uf.find(i) == uf.find(j):
                continue
            if not titles[i] or not titles[j]:
                continue
            if abs(len(titles[i]) - len(titles[j])) > 0.2 * max(len(titles[i]), len(titles[j])):
                continue
            if SequenceMatcher(None, titles[i], titles[j]).ratio() >= TITLE_SIMILARITY:
                uf.union(i, j)

    groups: dict[int, list[SourceRecord]] = {}
    for idx, rec in enumerate(records):
        groups.setdefault(uf.find(idx), []).append(rec)
    return [Trial(key=_choose_key(recs, aliases), records=recs) for recs in groups.values()]


def _choose_key(records: list[SourceRecord], aliases: dict[str, str]) -> str:
    ids = {i for r in records for i in r.ids}
    for ident in sorted(ids):
        if ident in aliases:                       # conserva la clau històrica
            return aliases[ident]
    for kind in KEY_PRIORITY:
        found = sorted(i for i in ids if i.startswith(kind + ":"))
        if found:
            return found[0]
    rec = records[0]
    return f"{rec.source.upper()}:{rec.source_id}"
