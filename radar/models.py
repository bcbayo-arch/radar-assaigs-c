"""Models de dades normalitzats, comuns a les tres fonts."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Estats normalitzats d'un assaig (mateix vocabulari que ClinicalTrials.gov)
RECRUITING = "RECRUITING"
NOT_YET_RECRUITING = "NOT_YET_RECRUITING"
ENROLLING_BY_INVITATION = "ENROLLING_BY_INVITATION"
ACTIVE_NOT_RECRUITING = "ACTIVE_NOT_RECRUITING"
CLOSED = "CLOSED"
OTHER = "OTHER"
UNKNOWN = "UNKNOWN"

OPEN_STATUSES = {RECRUITING, NOT_YET_RECRUITING, ENROLLING_BY_INVITATION}
# Ordre de més obert a més tancat (per triar l'estat global d'un assaig fusionat)
STATUS_ORDER = [RECRUITING, NOT_YET_RECRUITING, ENROLLING_BY_INVITATION, ACTIVE_NOT_RECRUITING,
                OTHER, UNKNOWN, CLOSED]

# Estat d'un centre
SITE_OPEN = "OPEN"
SITE_CLOSED = "CLOSED"
SITE_INACTIVE = "INACTIVE"
SITE_UNKNOWN = "UNKNOWN"


@dataclass
class Site:
    name: str
    city: str = ""
    region: str = ""
    postcode: str = ""
    country: str = ""
    status: str = SITE_UNKNOWN
    source: str = ""


@dataclass
class SourceRecord:
    source: str                      # ctgov | reec | ctis
    source_id: str
    url: str
    title: str
    status: str = UNKNOWN
    status_raw: str = ""
    title_es: str = ""
    ids: list[str] = field(default_factory=list)   # p. ex. ["NCT:NCT04104776", "EUCT:2023-508002-20-00"]
    sponsor: str = ""
    phase: str = ""
    study_type: str = ""             # INTERVENTIONAL | OBSERVATIONAL | ...
    purpose: str = ""                # TREATMENT | DIAGNOSTIC | SUPPORTIVE_CARE | ... ("" = desconegut)
    conditions: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    interventions: list[str] = field(default_factory=list)
    arms: list[str] = field(default_factory=list)
    eligibility: str = ""
    sites: list[Site] = field(default_factory=list)
    country_status: dict[str, str] = field(default_factory=dict)
    last_update: str = ""
    stale: bool = False              # recuperat de la cache perquè la font ha fallat

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "SourceRecord":
        data = dict(data)
        data["sites"] = [Site(**s) for s in data.get("sites", [])]
        return cls(**data)


@dataclass
class Trial:
    """Assaig fusionat a partir d'un o més registres."""
    key: str
    records: list[SourceRecord]

    def record(self, source: str) -> SourceRecord | None:
        for rec in self.records:
            if rec.source == source:
                return rec
        return None

    @property
    def all_ids(self) -> set[str]:
        return {i for rec in self.records for i in rec.ids}

    def id_of(self, kind: str) -> str:
        for i in sorted(self.all_ids):
            if i.startswith(kind + ":"):
                return i.split(":", 1)[1]
        return ""

    @property
    def primary(self) -> SourceRecord:
        """Registre preferit per al text: ClinicalTrials.gov > CTIS > REEC."""
        for src in ("ctgov", "ctis", "reec"):
            rec = self.record(src)
            if rec is not None:
                return rec
        return self.records[0]

    @property
    def status_by_source(self) -> dict[str, str]:
        return {rec.source: rec.status for rec in self.records}

    @property
    def status(self) -> str:
        """Estat global: el més obert; si els registres es contradiuen, el del registre actualitzat més tard."""
        from .textutil import parse_date
        known = [r for r in self.records if r.status != UNKNOWN]
        if not known:
            return UNKNOWN
        if self.discordant:
            dated = [(parse_date(r.last_update), r.status) for r in known]
            dated = [(d, s) for d, s in dated if d]
            if dated:
                latest = max(d for d, _ in dated)
                return min((s for d, s in dated if d == latest), key=STATUS_ORDER.index)
        return min((r.status for r in known), key=STATUS_ORDER.index)

    @property
    def discordant(self) -> bool:
        statuses = {s for s in self.status_by_source.values() if s != UNKNOWN}
        return bool(statuses & OPEN_STATUSES) and bool(statuses & {ACTIVE_NOT_RECRUITING, CLOSED})

    @property
    def sites(self) -> list[Site]:
        return [s for rec in self.records for s in rec.sites]

    @property
    def therapeutic(self) -> bool:
        """Fals si és observacional o si cap registre declara una finalitat de tractament."""
        if any(r.study_type == "OBSERVATIONAL" for r in self.records):
            return False
        purposes = {r.purpose for r in self.records if r.purpose}
        return not purposes or "TREATMENT" in purposes

    def eligibility(self) -> str:
        for rec in (self.record("ctgov"), self.record("ctis"), self.record("reec")):
            if rec is not None and rec.eligibility.strip():
                return rec.eligibility
        return ""
