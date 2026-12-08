"""Comparació determinista entre els fets de l'assaig i el perfil clínic.

Produeix:
- `score` (0-100) amb pesos de settings.yaml;
- `tags` públiques, centrades en l'assaig (van al dashboard);
- `alerts` privades, centrades en el pacient (només van al correu).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .models import Trial
from .relevance import BASKET, DIANA, ESPECIFIC, RELEVANCE_LABELS
from .extract import canonical_biomarker, surgery_in_protocol
from .textutil import fold

CONTEXT_LABELS = {
    "primera_linia": "Primera línia", "segona_linia_o_posterior": "Segona línia o posterior",
    "manteniment": "Manteniment", "perioperatori": "Perioperatori", "adjuvant": "Adjuvant",
}
LOSS_WORDS = ("perdua", "loss", "deficien", "negati", "mutat", "delec", "delet")


@dataclass
class Assessment:
    score: int
    tags: list[dict] = field(default_factory=list)      # [{"text":..., "tipus": info|alerta|bio|ok}]
    alerts: list[str] = field(default_factory=list)     # privades (correu)
    verdict: str = ""


def months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + (end.month - start.month) - (1 if end.day < start.day else 0)


def _add_years(d: date, years: float) -> date:
    whole = int(years)
    months = round((years - whole) * 12)
    y, m = d.year + whole + (d.month - 1 + months) // 12, (d.month - 1 + months) % 12 + 1
    try:
        return d.replace(year=y, month=m)
    except ValueError:
        return d.replace(year=y, month=m, day=28)


def _as_date(value) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _history(profile: dict) -> tuple[list[str], bool, bool]:
    """Del perfil privat: esquemes sistèmics rebuts, si hi ha hagut cirurgia i si ha rebut platí.
    Els avisos es construeixen amb aquestes dades perquè el codi públic no en porti cap d'escrita."""
    prev = profile.get("tractaments_previs") or {}
    schemes = [str(s.get("esquema", "")).split(" (")[0] for s in prev.get("sistemics") or [] if s.get("esquema")]
    platinum = any(x in fold(" ".join(schemes)) for x in ("plati", "cisplat", "carboplat"))
    return schemes, bool(prev.get("cirurgies")), platinum


def assess(trial: Trial, relevance: str, level: int, only_closed_sites: bool, facts: dict,
           profile: dict, settings: dict, today: date | None = None) -> Assessment:
    today = today or date.today()
    w = settings["puntuacio"]
    pen, bon = w["penalitzacions"], w.get("bonificacions", {})
    score = w["base"].get(relevance, 0)
    tags: list[dict] = []
    alerts: list[str] = []
    blockers = 0

    def tag(text: str, kind: str = "info") -> None:
        tags.append({"text": text, "tipus": kind})

    tag(RELEVANCE_LABELS.get(relevance, relevance), "ok" if relevance == ESPECIFIC else "info")
    score += w["estat"].get(trial.status, 0)
    score += w["nivell"].get(level, 0)

    # Context del tractament
    ctx = facts.get("context", "altres")
    # correcció determinista: si el protocol inclou cirurgia, és perioperatori encara que la IA digui una altra cosa
    if ctx != "perioperatori" and surgery_in_protocol(trial):
        ctx = "perioperatori"
    if ctx in CONTEXT_LABELS:
        tag(CONTEXT_LABELS[ctx])
    schemes, operated, had_platinum = _history(profile)
    ctx_pen = pen.get("context", {}).get(ctx, 0)
    if ctx == "perioperatori" and operated:
        score += ctx_pen
        alerts.append("⛔ Assaig perioperatori: la cirurgia ja s'ha fet")
        blockers += 1
    elif ctx == "primera_linia" and schemes:
        score += ctx_pen
        alerts.append(f"⚠️ Assaig de primera línia: comprovar si accepta el tractament ja rebut ({', '.join(schemes)})")
    elif ctx == "adjuvant" and operated:
        score += ctx_pen
        alerts.append("⚠️ Assaig adjuvant: comprovar la finestra des de la cirurgia")

    if facts.get("requereix_sense_tractament_previ"):
        tag("Només sense tractament previ", "alerta" if schemes else "info")
        if schemes:
            score += pen["requereix_sense_tractament_previ"]
            alerts.append(f"⛔ Requereix no haver rebut tractament sistèmic (ja ha rebut {', '.join(schemes)})")
            blockers += 1

    # Recaiguda / progressió
    situacio = (profile.get("estat_malaltia") or {}).get("situacio", "")
    if facts.get("requereix_recaiguda_o_progressio"):
        tag("Requereix recaiguda o progressió")
        if situacio in ("recaiguda", "progressio"):
            score += bon.get("requereix_recaiguda_amb_recaiguda", 0)
            alerts.append("✅ Requereix recaiguda o progressió: consta al perfil")
        elif situacio == "vigilancia":
            score += pen["requereix_recaiguda_en_vigilancia"]
            alerts.append("🔁 Candidat si es confirma una recaiguda (ara en vigilància)")

    if facts.get("requereix_malaltia_mesurable"):
        tag("Requereix malaltia mesurable")
        mesurable = (profile.get("estat_malaltia") or {}).get("malaltia_mesurable", "desconegut")
        if mesurable != "si":
            score += pen["requereix_malaltia_mesurable"] * (3 if mesurable == "no" else 1)
            alerts.append("📏 Requereix malaltia mesurable (no confirmada al perfil)")

    # Biomarcadors
    known = {canonical_biomarker(k): str(v) for k, v in
             ((profile.get("biomarcadors") or {}).get("coneguts") or {}).items()}
    # es canonicalitza també aquí: les avaluacions desades amb una versió anterior ja hi són
    for bio in dict.fromkeys(filter(None, (canonical_biomarker(b) for b in facts.get("biomarcadors_requerits", [])))):
        tag(f"Requereix biomarcador: {bio}", "bio")
        value = known.get(bio)
        if value is None:
            score += pen["biomarcador_pendent"]
            alerts.append(f"🧬 Requereix biomarcador pendent de testar: {bio}")
        elif any(x in fold(value) for x in LOSS_WORDS):
            score += w["biomarcador_coincident"]
            alerts.append(f"✅ Biomarcador conegut coincideix: {bio} ({value})")
        else:
            alerts.append(f"🔎 Biomarcador {bio}: el perfil diu «{value}»; revisar si compleix el llindar")

    # Antecedent d'una altra neoplàsia (regla 1: mai no es descarta)
    if facts.get("exclou_neoplasia_previa"):
        window = float(facts.get("finestra_neoplasia_previa_anys") or 0)
        tag(f"Exclou altres neoplàsies ({window:g} anys)" if window else "Exclou altres neoplàsies")
        for ante in profile.get("antecedents_oncologics") or []:
            alerts.append(_prior_cancer_alert(ante, window, facts, today))
            d = _as_date(ante.get("data_tractament"))
            if window and d and months_between(d, today) < window * 12:
                score += pen["neoplasia_previa_dins_finestra"]

    # Histologia
    histologia = fold((profile.get("diagnostic") or {}).get("histologia", ""))
    if facts.get("histologia") == "no_epitelioide":
        tag("Només histologia no epitelioide", "alerta" if histologia.startswith("epitel") else "info")
        if histologia.startswith("epitel"):
            score += pen["histologia_no_compatible"]
            alerts.append("⛔ Histologia no compatible: l'assaig és només per a mesotelioma no epitelioide")
            blockers += 1
    elif facts.get("histologia") == "epitelioide":
        tag("Histologia epitelioide", "ok" if histologia.startswith("epitel") else "info")

    if facts.get("exclou_immunoterapia_previa"):
        tag("Exclou immunoteràpia prèvia")
        if not (profile.get("tractaments_previs") or {}).get("immunoterapia_previa"):
            alerts.append("✅ Exclou immunoteràpia prèvia: no n'ha rebut")
    if facts.get("requereix_plati_previ"):
        tag("Requereix platí previ")
        alerts.append("✅ Requereix platí previ: ja l'ha rebut" if had_platinum
                      else "⚠️ Requereix platí previ: no consta al perfil")

    contrast = [a for a in (profile.get("estat_general") or {}).get("alergies", []) if "contrast" in fold(a)]
    if facts.get("exclou_alergia_contrast") and contrast:
        score += pen["alergia_contrast"]
        alerts.append(f"💉 Exclou l'al·lèrgia a contrastos: al perfil consta al·lèrgia a {', '.join(contrast)}")

    general = profile.get("estat_general") or {}
    fg = (general.get("analitica") or {}).get("fg_ckd_epi")
    crcl_min = float(facts.get("aclariment_creatinina_minim") or 0)
    if crcl_min and fg is not None and float(fg) < crcl_min:
        score += pen["funcio_organica_insuficient"]
        alerts.append(f"⛔ Funció renal: l'assaig demana ≥{crcl_min:g} mL/min i el perfil té {fg}")
        blockers += 1
    ecog_max = int(facts.get("ecog_maxim", -1))
    if ecog_max >= 0 and int(general.get("ecog", 0)) > ecog_max:
        score += pen["funcio_organica_insuficient"]
        alerts.append(f"⛔ ECOG: l'assaig admet fins a {ecog_max}")
        blockers += 1

    if not trial.therapeutic:
        score += pen["no_terapeutic"]
        tag("No terapèutic (observacional, diagnòstic o de suport)", "alerta")
        alerts.append("ℹ️ Estudi no terapèutic: no ofereix un tractament nou")
    if trial.discordant:
        score += pen["estat_discordant"]
        tag("Estat discordant entre registres", "alerta")
        alerts.append("🔀 Els registres no coincideixen en l'estat: confirmar amb el centre")
    if only_closed_sites:
        score += pen["sense_centres_europeus_oberts"]
        tag("Sense centres europeus oberts", "alerta")

    score = max(0, min(100, int(round(score))))
    if blockers:
        verdict = "Poc probable amb el perfil actual"
    elif any(a.startswith("🔁") for a in alerts):
        verdict = "Candidat si es confirma una recaiguda"
    elif any(a.startswith(("🧬", "⚠️", "📏", "🔎", "💉", "🔀")) for a in alerts):
        verdict = "Possible candidat: cal revisar els avisos"
    else:
        verdict = "Possible candidat"
    return Assessment(score=score, tags=tags, alerts=alerts, verdict=verdict)


def _prior_cancer_alert(ante: dict, window: float, facts: dict, today: date) -> str:
    # p. ex. "carcinoma de mama (esquerra)" -> "⚠️ Revisar antecedent de carcinoma amb l'oncòleg"
    kind = (str(ante.get("patologia") or "").split() or ["oncològic"])[0].lower()
    prep = "d'" if fold(kind)[:1] in "aeiouh" else "de "
    label = f"⚠️ Revisar antecedent {prep}{kind} amb l'oncòleg"
    d = _as_date(ante.get("data_tractament"))
    parts = []
    if d:
        months = months_between(d, today)
        parts.append(f"tractat fa {months} mesos")
        if window:
            limit = _add_years(d, window)
            if today < limit:
                parts.append(f"l'assaig exclou els últims {window:g} anys: fora de la finestra a partir del "
                             f"{limit.strftime('%d/%m/%Y')}")
            else:
                parts.append(f"ja és fora de la finestra de {window:g} anys")
    if facts.get("permet_neoplasia_previa_curada"):
        parts.append("l'assaig preveu excepcions per a tumors tractats amb intenció curativa")
    return label + (" (" + "; ".join(parts) + ")" if parts else "")


__all__ = ["assess", "Assessment", "months_between", "BASKET", "DIANA", "ESPECIFIC"]
