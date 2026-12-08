"""CTIS (EMA): API JSON no documentada del portal públic. Adaptador defensiu: pot canviar sense avís."""
from __future__ import annotations

import logging

from ..http import Client, HttpError
from ..models import (ACTIVE_NOT_RECRUITING, CLOSED, NOT_YET_RECRUITING, OTHER, RECRUITING,
                      SITE_CLOSED, SITE_OPEN, SITE_UNKNOWN, UNKNOWN, Site, SourceRecord)
from ..textutil import classify_id, protocol_id

log = logging.getLogger(__name__)

BASE = "https://euclinicaltrials.eu/ctis-public-api/"
PUBLIC_URL = "https://euclinicaltrials.eu/ctis-public/view/{}?lang=en"

# Codis d'estat públic de CTIS (globals i per país)
_STATUS = {1: OTHER, 2: NOT_YET_RECRUITING, 3: RECRUITING, 4: RECRUITING, 5: ACTIVE_NOT_RECRUITING,
           6: OTHER, 7: OTHER, 8: CLOSED, 9: CLOSED, 10: CLOSED, 11: CLOSED}
_STATUS_TXT = {1: "Under evaluation", 2: "Authorised, recruitment pending", 3: "Authorised, recruiting",
               4: "Ongoing, recruiting", 5: "Ongoing, recruitment ended", 6: "Temporarily halted",
               7: "Suspended", 8: "Ended", 9: "Expired", 10: "Revoked", 11: "Not authorised"}
_SITE_STATUS = {RECRUITING: SITE_OPEN, NOT_YET_RECRUITING: SITE_OPEN, ACTIVE_NOT_RECRUITING: SITE_CLOSED,
                CLOSED: SITE_CLOSED}


def _code(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def search(client: Client, settings: dict) -> list[dict]:
    cfg = settings["cerca"]["ctis"]
    rows: dict[str, dict] = {}
    for term in cfg.get("termes", []):
        page = 1
        while True:
            body = {"pagination": {"page": page, "size": cfg.get("page_size", 100)},
                    "sort": {"property": "decisionDate", "direction": "DESC"},
                    "searchCriteria": {"containAll": term, "status": cfg.get("estats", [])}}
            data = client.post_json(BASE + "search", body)
            if not isinstance(data, dict) or "data" not in data:
                raise HttpError("CTIS: format de resposta inesperat a /search")
            for row in data["data"]:
                if row.get("ctNumber"):
                    rows.setdefault(row["ctNumber"], row)
            pag = data.get("pagination", {})
            log.info("CTIS '%s' pàgina %s: %d resultats (total %s)", term, page,
                     len(data["data"]), pag.get("totalRecords"))
            if not pag.get("nextPage") or page >= 20:
                break
            page += 1
    return list(rows.values())


def retrieve(client: Client, ct_number: str) -> dict:
    data = client.get_json(BASE + "retrieve/" + ct_number, timeout=120)
    if not isinstance(data, dict) or not data.get("ctNumber"):
        raise HttpError(f"CTIS: detall buit per {ct_number}")
    return data


def _country_status_from_row(row: dict) -> dict[str, str]:
    out = {}
    for item in row.get("trialCountries", []) or []:
        name, _, code = str(item).rpartition(":")
        if name:
            out[name] = _STATUS.get(_code(code), UNKNOWN)
    return out


def parse(row: dict | None, full: dict) -> SourceRecord:
    ct = full.get("ctNumber") or (row or {}).get("ctNumber", "")
    app = full.get("authorizedApplication", {}) or {}
    part1 = app.get("authorizedPartI", {}) or {}
    details = part1.get("trialDetails", {}) or {}
    idents = details.get("clinicalTrialIdentifiers", {}) or {}
    info = details.get("trialInformation", {}) or {}

    ids = [f"EUCT:{ct}"]
    nct = ((idents.get("secondaryIdentifyingNumbers") or {}).get("nctNumber") or {}).get("number")
    cid = classify_id(nct or "")
    if cid:
        ids.append(cid)
    eudract = (app.get("eudraCt") or {}).get("eudraCtCode")
    cid = classify_id(eudract or "")
    if cid:
        ids.append(cid)
    proto = protocol_id(idents.get("shortTitle"))
    if proto:
        ids.append(proto)

    # Estat per país (memberStatesConcerned) i centres (authorizedPartsII)
    msc_status: dict[int, str] = {}
    country_status: dict[str, str] = {}
    for msc in app.get("memberStatesConcerned", []) or []:
        st = _STATUS.get(_code(msc.get("mscPublicStatusCode")), UNKNOWN)
        country_status[msc.get("mscName", "")] = st
        msc_status[msc.get("mscId")] = st
    if not country_status and row:
        country_status = _country_status_from_row(row)

    sites = []
    for part in app.get("authorizedPartsII", []) or []:
        st = msc_status.get(part.get("mscId"), UNKNOWN)
        for site in part.get("trialSites", []) or []:
            oai = site.get("organisationAddressInfo", {}) or {}
            org = oai.get("organisation", {}) or {}
            addr = oai.get("address", {}) or {}
            sites.append(Site(
                name=org.get("name", "") or "", city=addr.get("city", "") or "",
                postcode=str(addr.get("postcode", "") or ""),
                country=addr.get("countryName", "") or (part.get("mscInfo") or {}).get("mscName", ""),
                status=_SITE_STATUS.get(st, SITE_UNKNOWN), source="ctis",
            ))

    elig = info.get("eligibilityCriteria", {}) or {}
    inc = [c.get("principalInclusionCriteria", "") for c in elig.get("principalInclusionCriteria", []) or []]
    exc = [c.get("principalExclusionCriteria", "") for c in elig.get("principalExclusionCriteria", []) or []]
    eligibility = ""
    if inc or exc:
        eligibility = "Inclusion Criteria:\n" + "\n".join(inc) + "\n\nExclusion Criteria:\n" + "\n".join(exc)

    conditions = [m.get("medicalCondition", "") for m in part1.get("medicalConditions", []) or []]
    if row and row.get("conditions"):
        conditions.append(row["conditions"])
    products = []
    for p in part1.get("products", []) or []:
        name = p.get("jsonActiveSubstanceNames") or p.get("productName") or ""
        if name and name not in products:
            products.append(name)
    sponsor = ""
    for sp in part1.get("sponsors", []) or []:
        if sp.get("primary") or not sponsor:
            sponsor = (sp.get("organisation") or {}).get("name", "") or sponsor
    code = _code(full.get("ctPublicStatusCode")) or _code((row or {}).get("ctStatus"))
    # Àmbits de l'assaig: 3 = teràpia, 1 = diagnòstic (deduït comparant amb REEC)
    scopes = {str(s.get("code")) for s in ((info.get("trialObjective") or {}).get("trialScopes") or [])}
    purpose = "TREATMENT" if "3" in scopes else "DIAGNOSTIC" if "1" in scopes else ""
    return SourceRecord(
        source="ctis",
        source_id=ct,
        url=PUBLIC_URL.format(ct),
        title=idents.get("fullTitle") or (row or {}).get("ctTitle", ""),
        status=_STATUS.get(code, UNKNOWN),
        status_raw=_STATUS_TXT.get(code, str(code or "")),
        ids=sorted(set(ids)),
        sponsor=sponsor or (row or {}).get("sponsor", ""),
        phase=(row or {}).get("trialPhase", "") or (info.get("trialCategory") or {}).get(
            "justificationForTrialCategory", ""),
        study_type="INTERVENTIONAL",
        purpose=purpose,
        conditions=[c for c in conditions if c],
        interventions=products,
        eligibility=eligibility,
        sites=sites,
        country_status=country_status,
        last_update=(row or {}).get("lastUpdated", "") or full.get("publishDate", ""),
    )
