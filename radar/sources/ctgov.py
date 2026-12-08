"""ClinicalTrials.gov API v2 (REST JSON oficial). Font principal de descoberta."""
from __future__ import annotations

import logging

from ..http import Client
from ..models import (ACTIVE_NOT_RECRUITING, CLOSED, ENROLLING_BY_INVITATION, NOT_YET_RECRUITING,
                      OTHER, RECRUITING, SITE_CLOSED, SITE_OPEN, SITE_UNKNOWN, Site, SourceRecord)
from ..textutil import classify_id, protocol_id

log = logging.getLogger(__name__)

BASE = "https://clinicaltrials.gov/api/v2/studies"
STUDY_URL = "https://clinicaltrials.gov/study/{}"

_OVERALL = {
    "RECRUITING": RECRUITING,
    "NOT_YET_RECRUITING": NOT_YET_RECRUITING,
    "ENROLLING_BY_INVITATION": ENROLLING_BY_INVITATION,
    "ACTIVE_NOT_RECRUITING": ACTIVE_NOT_RECRUITING,
    "COMPLETED": CLOSED, "TERMINATED": CLOSED, "WITHDRAWN": CLOSED,
}
_SITE_OPEN = {"RECRUITING", "NOT_YET_RECRUITING", "ENROLLING_BY_INVITATION"}
_SITE_CLOSED = {"ACTIVE_NOT_RECRUITING", "COMPLETED", "TERMINATED", "WITHDRAWN", "SUSPENDED"}


def _europe_filter(countries: list[str]) -> str:
    names = list(countries)
    if "Czechia" in names:
        names.append("Czech Republic")
    quoted = [f'"{c}"' if " " in c else c for c in names]
    return "AREA[LocationCountry](" + " OR ".join(quoted) + ")"


def _paginate(client: Client, params: dict) -> list[dict]:
    studies: list[dict] = []
    token = None
    for _ in range(50):
        page = dict(params)
        if token:
            page["pageToken"] = token
        data = client.get_json(BASE, page)
        studies.extend(data.get("studies", []))
        token = data.get("nextPageToken")
        if not token:
            break
    return studies


def search(client: Client, settings: dict, statuses: list[str]) -> list[SourceRecord]:
    cfg = settings["cerca"]["ctgov"]
    base = {
        "filter.overallStatus": ",".join(statuses),
        "filter.advanced": _europe_filter(settings["geografia"]["europa"]),
        "pageSize": cfg.get("page_size", 200),
        "format": "json",
    }
    queries = [{"query.cond": c} for c in cfg.get("condicions", [])]
    queries += [{"query.term": t} for t in cfg.get("termes_diana", [])]
    seen: dict[str, SourceRecord] = {}
    for q in queries:
        found = _paginate(client, {**base, **q})
        log.info("ClinicalTrials.gov %s: %d estudis", q, len(found))
        for study in found:
            rec = parse(study)
            seen.setdefault(rec.source_id, rec)
    return list(seen.values())


def fetch(client: Client, nct: str) -> SourceRecord:
    return parse(client.get_json(f"{BASE}/{nct}", {"format": "json"}))


def parse(study: dict) -> SourceRecord:
    ps = study.get("protocolSection", {})
    ident = ps.get("identificationModule", {})
    status = ps.get("statusModule", {})
    sponsor = ps.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
    design = ps.get("designModule", {})
    cond = ps.get("conditionsModule", {})
    arms = ps.get("armsInterventionsModule", {})
    elig = ps.get("eligibilityModule", {})
    locs = ps.get("contactsLocationsModule", {}).get("locations", [])
    meshes = study.get("derivedSection", {}).get("conditionBrowseModule", {}).get("meshes", [])

    nct = ident.get("nctId", "")
    ids = [f"NCT:{nct}"]
    for sec in ident.get("secondaryIdInfos", []) or []:
        cid = classify_id(sec.get("id", ""))
        if cid:
            ids.append(cid)
    org_id = (ident.get("orgStudyIdInfo") or {}).get("id", "")
    cid = classify_id(org_id)
    if cid:
        ids.append(cid)
    proto = protocol_id(org_id)
    if proto:
        ids.append(proto)

    sites = []
    for loc in locs:
        raw = (loc.get("status") or "").upper()
        site_status = SITE_OPEN if raw in _SITE_OPEN else SITE_CLOSED if raw in _SITE_CLOSED else SITE_UNKNOWN
        sites.append(Site(
            name=loc.get("facility", "") or "", city=loc.get("city", "") or "",
            region=loc.get("state", "") or "", postcode=loc.get("zip", "") or "",
            country=loc.get("country", "") or "", status=site_status, source="ctgov",
        ))

    raw_status = status.get("overallStatus", "")
    arm_labels = [
        (a.get("label", "") + (": " + a["description"] if a.get("description") else ""))
        for a in arms.get("armGroups", []) or []
    ]
    return SourceRecord(
        source="ctgov",
        source_id=nct,
        url=STUDY_URL.format(nct),
        title=ident.get("officialTitle") or ident.get("briefTitle", ""),
        status=_OVERALL.get(raw_status, OTHER),
        status_raw=raw_status,
        ids=sorted(set(ids)),
        sponsor=sponsor.get("name", ""),
        phase=", ".join(design.get("phases", []) or []),
        study_type=design.get("studyType", ""),
        purpose=(design.get("designInfo") or {}).get("primaryPurpose", "") or "",
        conditions=list(cond.get("conditions", []) or []),
        keywords=list(cond.get("keywords", []) or []) + [m.get("term", "") for m in meshes],
        interventions=[i.get("name", "") for i in arms.get("interventions", []) or []],
        arms=arm_labels,
        eligibility=elig.get("eligibilityCriteria", "") or "",
        sites=sites,
        last_update=(status.get("lastUpdatePostDateStruct") or {}).get("date", ""),
    )
