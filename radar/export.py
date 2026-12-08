"""Exportació pública (anonimitzada): docs/data/trials.json i docs/data/metadata.json.

Només hi va informació dels assaigs. Les alertes que depenen del perfil clínic NO hi van:
es queden al correu privat.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from . import __version__, config
from .geo import LEVEL_LABELS, Geo
from .models import SITE_OPEN, Trial
from .relevance import RELEVANCE_LABELS
from .scoring import assess
from .textutil import fold, site_key

STATUS_LABELS = {
    "RECRUITING": "Reclutant", "NOT_YET_RECRUITING": "Encara no recluta",
    "ENROLLING_BY_INVITATION": "Per invitació", "ACTIVE_NOT_RECRUITING": "Actiu, no recluta",
    "CLOSED": "Tancat", "OTHER": "Altres", "UNKNOWN": "Desconegut",
}


def is_recent(iso: str, days: int) -> bool:
    try:
        when = datetime.fromisoformat(iso)
    except ValueError:
        return False
    return datetime.now(timezone.utc) - when <= timedelta(days=days)


def site_lists(trial: Trial, geo: Geo) -> tuple[list[dict], list[str], list[str]]:
    """Centres de Catalunya (sense duplicats entre registres), ciutats de la resta d'Espanya i països."""
    cat: dict[frozenset, dict] = {}
    spain_cities: set[str] = set()
    countries: set[str] = set()
    for s in trial.sites:
        if not geo.is_europe(s):
            continue
        countries.add("Spain" if geo.is_spain(s) else s.country)
        if geo.is_catalonia(s):
            entry = cat.setdefault(site_key(s.name), {"nom": s.name, "ciutat": s.city, "obert": False})
            if entry["nom"].isupper() and not s.name.isupper():
                entry["nom"] = s.name  # millor "Hospital Clínic" que "HOSPITAL CLINIC"
            entry["obert"] = entry["obert"] or s.status == SITE_OPEN
        elif geo.is_spain(s) and s.city:
            spain_cities.add(s.city.title())
    return sorted(cat.values(), key=lambda x: (x["ciutat"], x["nom"])), sorted(spain_cities), sorted(countries)


def public_trial(res, settings: dict, geo: Geo, inici: str = "") -> dict:
    t = res.trial
    rec = t.primary
    cat, spain, countries = site_lists(t, geo)
    statuses = {r.source: {"estat": r.status, "text": STATUS_LABELS.get(r.status, r.status),
                           "original": r.status_raw, "url": r.url} for r in t.records}
    days = settings["web"].get("dies_novetat", 8)
    # La web és pública: puntuació i etiquetes es calculen amb un perfil buit, de manera que no depenen
    # del pacient i no se'n pot deduir res. La valoració personal (res.assessment) només va al correu.
    public = assess(t, res.relevance, res.level, res.only_closed_sites, res.facts, {}, settings)
    return {
        "id": t.key,
        "ids": {"nct": t.id_of("NCT"), "euct": t.id_of("EUCT"), "eudract": t.id_of("EUDRACT")},
        "titol": rec.title,
        "titol_es": next((r.title_es for r in t.records if r.title_es), ""),
        "resum_ca": res.facts.get("resum_ca", ""),
        "cohort_mesotelioma": res.facts.get("cohort_mesotelioma", ""),
        "fase": rec.phase,
        "promotor": rec.sponsor,
        "intervencions": list(dict.fromkeys(i for r in t.records for i in r.interventions if i))[:6],
        "rellevancia": res.relevance,
        "rellevancia_text": RELEVANCE_LABELS.get(res.relevance, res.relevance),
        "nivell": res.level,
        "nivell_text": LEVEL_LABELS.get(res.level, ""),
        "estat": t.status,
        "estat_text": STATUS_LABELS.get(t.status, t.status),
        "estats_per_font": statuses,
        "discordant": t.discordant,
        "puntuacio": public.score,
        "etiquetes": public.tags,
        "centres_catalunya": cat,
        "ciutats_espanya": spain,
        "paisos_europa": countries,
        "primer_cop": res.first_seen[:10],
        "ultim_canvi": res.last_changed[:10],
        "es_nou": bool(res.first_seen) and res.first_seen[:10] > inici and is_recent(res.first_seen, days),
        "canvi_estat": next((d for k, d in res.events if k == "canvi_estat"), ""),
        "actualitzacio_registre": rec.last_update,
        "metode": res.facts.get("_method", "heuristica"),
    }


def write(results, settings: dict, source_report: dict, stats: dict, warnings: list[str]) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    geo = Geo(settings)
    inici = stats.get("inici_seguiment", "")
    trials = [public_trial(r, settings, geo, inici) for r in results]
    # ordre públic només amb dades de l'assaig: l'id desfà els empats (sort és estable i, sense
    # desempat, els iguals conservarien l'ordre de `results`, que ve de la puntuació privada)
    trials.sort(key=lambda x: (-x["puntuacio"], x["nivell"], x["id"]))
    generated = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    meta = {
        "generat": generated,
        "versio": __version__,
        "model_ia": settings["ia"]["model"],
        "total": len(trials),
        "per_nivell": {LEVEL_LABELS[k]: sum(1 for t in trials if t["nivell"] == k) for k in LEVEL_LABELS},
        "nous": stats.get("nous", 0),
        "inici_seguiment": inici,
        "primera_setmana": bool(stats.get("primera_setmana")),
        "canvis_estat": stats.get("canvis_estat", 0),
        "fonts": {name: {"ok": rep["ok"], "registres": rep["registres"]} for name, rep in source_report.items()},
        "avisos_fonts": [w for w in warnings if w.startswith(("ClinicalTrials.gov", "CTIS", "REEC"))],
    }
    _dump(config.DATA_DIR / "trials.json", {"generat": generated, "assaigs": trials})
    _dump(config.DATA_DIR / "metadata.json", meta)


def _dump(path, obj) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
