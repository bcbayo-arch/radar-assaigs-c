"""REEC (AEMPS): API REST oficial `reec-services`. Aporta centres espanyols i la comunitat autònoma."""
from __future__ import annotations

import logging

from ..http import Client, HttpError
from ..models import (ACTIVE_NOT_RECRUITING, CLOSED, NOT_YET_RECRUITING, OTHER, RECRUITING,
                      SITE_CLOSED, SITE_INACTIVE, SITE_OPEN, SITE_UNKNOWN, UNKNOWN, Site, SourceRecord)
from ..textutil import classify_id, clean_html, protocol_id

log = logging.getLogger(__name__)

BASE = "https://reec.aemps.es/reec-services/"
PUBLIC_URL = "https://reec.aemps.es/reec/estudio/{}"

_ESTADO = {"1": NOT_YET_RECRUITING, "2": RECRUITING, "3": CLOSED, "4": ACTIVE_NOT_RECRUITING}
_ESTADO_TXT = {"1": "No iniciado", "2": "Reclutando", "3": "Finalizado", "4": "Fin reclutamiento"}
_SITUACION = {"1": SITE_OPEN, "0": SITE_INACTIVE, "2": SITE_CLOSED}


def search(client: Client, settings: dict) -> list[dict]:
    """Retorna els resums (`estudio`) de totes les cerques configurades, sense duplicats."""
    cfg = settings["cerca"]["reec"]
    found: dict[str, dict] = {}
    for term in cfg.get("termes", []):
        for estado in cfg.get("estats", []):
            data = client.get_json(BASE + "busquedaestudios",
                                   {"multiple": term, "estado": estado, "xml": 0})
            rows = data.get("estudio", []) if isinstance(data, dict) else []
            log.info("REEC '%s' estat %s: %d estudis", term, estado, len(rows))
            for row in rows:
                ident = row.get("identificador")
                if ident:
                    found.setdefault(ident, row)
    return list(found.values())


def detail(client: Client, identificador: str) -> dict:
    data = client.get_json(BASE + "json/detalle/" + identificador)
    if not isinstance(data, dict) or not data.get("identificador"):
        raise HttpError(f"REEC: detall buit per {identificador}")
    return data


def _as_list(obj, key: str) -> list:
    if isinstance(obj, dict):
        obj = obj.get(key, [])
    if isinstance(obj, dict):
        return [obj]
    return obj or []


def parse(summary: dict | None, det: dict) -> SourceRecord:
    info = det.get("informacion", {}) or {}
    ident = det.get("identificador", "") or (summary or {}).get("identificador", "")
    estado = str((summary or {}).get("estado", "")) if summary else ""

    ids = []
    cid = classify_id(ident)
    if cid:
        ids.append(cid)
    proto = protocol_id(det.get("protocolo") or (summary or {}).get("protocolo"))
    if proto:
        ids.append(proto)

    inc = clean_html(info.get("criteriosInclusion_en") or info.get("criteriosInclusion"))
    exc = clean_html(info.get("criteriosExclusion_en") or info.get("criteriosExclusion"))
    eligibility = ""
    if inc or exc:
        eligibility = f"Inclusion Criteria:\n{inc}\n\nExclusion Criteria:\n{exc}"

    sites = []
    for c in _as_list(det.get("centros"), "centro"):
        sites.append(Site(
            name=clean_html(c.get("nombre", "")), city=c.get("localidad", "") or "",
            region=c.get("ccaa", "") or c.get("provincia", "") or "",
            postcode=str(c.get("codPostal", "") or ""), country="Spain",
            status=_SITUACION.get(str(c.get("situacion", "")), SITE_UNKNOWN), source="reec",
        ))

    prop = det.get("proposito", {}) or {}
    phases = [f"Fase {n}" for n, k in (("1", "faseUno"), ("2", "faseDos"), ("3", "faseTres"),
                                       ("4", "faseCuatro")) if prop.get(k)]
    interventions = sorted({
        i.get("nombreCientifico") or i.get("nombreComercial") or ""
        for i in _as_list(det.get("intervenciones"), "intervencion")
    } - {"", "-"})
    title_en = clean_html(info.get("tituloCientifico_en") or info.get("tituloPublico_en"))
    title_es = clean_html(info.get("tituloPublico") or (summary or {}).get("titulo_es", ""))
    conditions = [clean_html(x) for x in (info.get("indicacionPublica_en"), info.get("indicacionPublica"),
                                          (summary or {}).get("indicacion_en")) if x]
    return SourceRecord(
        source="reec",
        source_id=ident,
        url=PUBLIC_URL.format(ident),
        title=title_en or title_es,
        title_es=title_es,
        status=_ESTADO.get(estado, UNKNOWN if not estado else OTHER),
        status_raw=_ESTADO_TXT.get(estado, estado),
        ids=sorted(set(ids)),
        sponsor=(det.get("organismo") or {}).get("promotor", "") or (summary or {}).get("promotor", ""),
        phase=", ".join(phases),
        study_type="INTERVENTIONAL",
        purpose=("TREATMENT" if prop.get("tratamiento") else "DIAGNOSTIC" if prop.get("diagnostico")
                 else "OTHER" if prop else ""),
        conditions=conditions,
        interventions=interventions,
        eligibility=eligibility,
        sites=sites,
        last_update=(det.get("calendario") or {}).get("fechaRegistro", ""),
    )
