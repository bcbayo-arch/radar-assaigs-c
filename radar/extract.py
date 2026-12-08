"""Extracció de fets d'elegibilitat d'un assaig (centrats en l'assaig, no en el pacient).

El model local només llegeix text públic de l'assaig: no rep mai el perfil clínic. La comparació
amb el perfil la fa `scoring.py` amb regles fixes. Si el model no està disponible, s'usen
heurístiques amb expressions regulars.
"""
from __future__ import annotations

import re

from .models import Trial
from .textutil import fold, split_criteria, truncate

CONTEXTS = ["primera_linia", "segona_linia_o_posterior", "manteniment", "perioperatori",
            "adjuvant", "qualsevol", "altres"]
HISTOLOGIES = ["qualsevol", "epitelioide", "no_epitelioide", "no_especificada"]

SCHEMA = {
    "type": "object",
    "properties": {
        "context": {"type": "string", "enum": CONTEXTS},
        "requereix_sense_tractament_previ": {"type": "boolean"},
        "requereix_recaiguda_o_progressio": {"type": "boolean"},
        "requereix_malaltia_mesurable": {"type": "boolean"},
        "requereix_plati_previ": {"type": "boolean"},
        "exclou_immunoterapia_previa": {"type": "boolean"},
        "exclou_neoplasia_previa": {"type": "boolean"},
        "finestra_neoplasia_previa_anys": {"type": "number"},
        "permet_neoplasia_previa_curada": {"type": "boolean"},
        "biomarcadors_requerits": {"type": "array", "items": {"type": "string"}},
        "histologia": {"type": "string", "enum": HISTOLOGIES},
        "cohort_mesotelioma": {"type": "string"},
        "exclou_alergia_contrast": {"type": "boolean"},
        "aclariment_creatinina_minim": {"type": "number"},
        "ecog_maxim": {"type": "integer"},
        "resum_ca": {"type": "string"},
        "cites": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["context", "requereix_sense_tractament_previ", "requereix_recaiguda_o_progressio",
                 "requereix_malaltia_mesurable", "requereix_plati_previ", "exclou_immunoterapia_previa",
                 "exclou_neoplasia_previa", "finestra_neoplasia_previa_anys",
                 "permet_neoplasia_previa_curada", "biomarcadors_requerits", "histologia",
                 "cohort_mesotelioma", "exclou_alergia_contrast", "aclariment_creatinina_minim",
                 "ecog_maxim", "resum_ca", "cites"],
}

SYSTEM_PROMPT = """You extract structured eligibility facts from a clinical trial record.
Rules:
- Use ONLY the trial text provided. Never invent or assume. If something is not stated, use false, 0, -1, "no_especificada" or an empty list.
- If the trial has several cohorts or arms, report the facts that apply to the MESOTHELIOMA cohort when one exists; otherwise to the trial overall.
- context: the treatment setting studied: primera_linia (first-line, untreated advanced disease), segona_linia_o_posterior (after prior systemic therapy, relapsed/refractory), manteniment (maintenance/consolidation after first-line without progression), perioperatori (neoadjuvant/perioperative around surgery), adjuvant (after surgery), qualsevol, altres.
- requereix_sense_tractament_previ: true only if prior systemic therapy is NOT allowed (treatment-naive).
- requereix_recaiguda_o_progressio: true if participants must have relapsed, refractory or progressive disease, or progression after prior therapy.
- requereix_malaltia_mesurable: true if measurable disease (RECIST, mRECIST) is required.
- requereix_plati_previ: true if prior platinum-based chemotherapy is required.
- exclou_immunoterapia_previa: true if prior anti-PD-1/PD-L1/CTLA-4 or checkpoint inhibitors are excluded.
- exclou_neoplasia_previa: true if a history of another malignancy is an exclusion criterion; finestra_neoplasia_previa_anys = the time window in years (0 if not stated); permet_neoplasia_previa_curada = true if exceptions exist for cancers treated with curative intent / no evidence of disease.
- biomarcadors_requerits: biomarkers that must be present or tested for inclusion (e.g. "BAP1 loss", "MTAP deletion", "mesothelin expression", "PD-L1 >= 1%"). Empty if none.
- histologia: which mesothelioma histology is allowed: qualsevol, epitelioide, no_epitelioide (sarcomatoid/biphasic only), no_especificada.
- cohort_mesotelioma: one short sentence (English is fine) describing the mesothelioma cohort, or "" if none.
- exclou_alergia_contrast: true if allergy/hypersensitivity to contrast media is an exclusion criterion.
- aclariment_creatinina_minim: minimum creatinine clearance or eGFR in mL/min (0 if not stated). ecog_maxim: maximum ECOG allowed (-1 if not stated).
- resum_ca: 2-3 plain-language sentences IN CATALAN explaining what the trial tests, in which patients and the key requirement. No medical advice.
- cites: up to 4 short verbatim quotes from the eligibility text that support the most important facts.
Return only JSON."""


# --- Heurístiques (sense IA) ------------------------------------------------------------------

_WORDS_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "un": 1, "dos": 2, "tres": 3,
              "cinco": 5}
BIOMARKER_PATTERNS = [
    ("BAP1", r"bap-?1\s*(loss|los?t|deficien|mutat|negative|alter|inactivat|deleti)"),
    ("MTAP", r"mtap[\s-]*(delet|loss|null|deficien|negative)|(delet|loss)\w*\s+of\s+mtap"),
    ("MESOTELINA", r"mesothelin\s*(expression|positiv|\+|high)|msln[\s-]*(expression|positiv)"),
    ("PD-L1", r"pd-?l1\s*(expression|positiv|tps|cps|score|>|≥)"),
    ("NF2", r"nf2\s*(loss|mutat|alter|delet|inactivat)"),
    ("CDKN2A", r"cdkn2a\s*(loss|delet|homozygous|alter)"),
    ("TEAD", r"tead\s*(fusion|alter|dependen)"),
    ("KRAS G12C", r"kras\s*g12c"),
]


def heuristic_facts(trial: Trial) -> dict:
    text = trial.eligibility()
    inc, exc = split_criteria(text)
    t, ti, te = fold(text), fold(inc), fold(exc)
    title = fold(" ".join(r.title for r in trial.records) + " " + " ".join(
        a for r in trial.records for a in r.arms))
    facts = empty_facts()

    if re.search(r"relapsed|refractory|progress(ed|ion|ive)\s+(on|after|following|during)|previously treated|"
                 r"pretreated|at least one prior|second[- ]line|after (failure|prior)", ti + " " + title):
        facts["requereix_recaiguda_o_progressio"] = True
    if re.search(r"treatment[- ]na[iï]ve|previously untreated|no prior systemic|chemotherapy[- ]na[iï]ve|"
                 r"not (have )?received (any )?prior systemic", ti + " " + title):
        facts["requereix_sense_tractament_previ"] = True
    if re.search(r"measurable (disease|lesion)|recist", ti):
        facts["requereix_malaltia_mesurable"] = True
    if re.search(r"(prior|previous|after)\s[^.]{0,60}platinum", ti):
        facts["requereix_plati_previ"] = True
    if re.search(r"(prior|previous)[^.]{0,60}(anti-?pd-?1|anti-?pd-?l1|anti-?ctla-?4|checkpoint|immunotherap)", te):
        facts["exclou_immunoterapia_previa"] = True
    m = re.search(r"(other|another|prior|previous|second|additional|concurrent)\s+(primary\s+)?(active\s+)?"
                  r"(malignanc|cancer|neoplas)[^.\n]{0,200}", te)
    if m:
        facts["exclou_neoplasia_previa"] = True
        win = re.search(r"(\d+|one|two|three|four|five)\s*(\(\d\)\s*)?years?", m.group(0))
        if win:
            raw = win.group(1)
            facts["finestra_neoplasia_previa_anys"] = float(_WORDS_NUM.get(raw, raw) if not raw.isdigit() else raw)
        if re.search(r"curative|no evidence of disease|disease[- ]free|adequately treated", m.group(0)):
            facts["permet_neoplasia_previa_curada"] = True
    for name, pattern in BIOMARKER_PATTERNS:
        if re.search(pattern, ti + " " + title):
            facts["biomarcadors_requerits"].append(name)
    if re.search(r"non[- ]epithelioid|sarcomatoid or biphasic|biphasic or sarcomatoid", title + " " + ti):
        facts["histologia"] = "no_epitelioide"
    elif re.search(r"epithelioid", title + " " + ti):
        facts["histologia"] = "epitelioide"
    ctx = title + " " + ti
    if re.search(r"neoadjuvant|neo-adjuvant|perioperative|peri-operative|resectable|pre-?operative|"
                 r"(with|before|prior to|combined with) surgery", ctx):
        facts["context"] = "perioperatori"
    elif re.search(r"maintenance|consolidation", ctx):
        facts["context"] = "manteniment"
    elif re.search(r"\badjuvant", ctx):
        facts["context"] = "adjuvant"
    elif facts["requereix_sense_tractament_previ"] or re.search(r"first[- ]line|front[- ]line", ctx):
        facts["context"] = "primera_linia"
    elif facts["requereix_recaiguda_o_progressio"]:
        facts["context"] = "segona_linia_o_posterior"
    if re.search(r"(allerg|hypersensitiv)\w*[^.]{0,40}contrast", te):
        facts["exclou_alergia_contrast"] = True
    m = re.search(r"(creatinine clearance|crcl|egfr)[^.\n]{0,30}?(≥|>=|>|at least|of)\s*(\d{2,3})", t)
    if m:
        facts["aclariment_creatinina_minim"] = float(m.group(3))
    m = re.search(r"ecog[^.\n]{0,40}?(?:0\s*(?:-|–|to|or)\s*|≤\s*|<=\s*)([0-3])", t)
    if m:
        facts["ecog_maxim"] = int(m.group(1))
    facts["resum_ca"] = ""
    return facts


def empty_facts() -> dict:
    return {
        "context": "altres", "requereix_sense_tractament_previ": False,
        "requereix_recaiguda_o_progressio": False, "requereix_malaltia_mesurable": False,
        "requereix_plati_previ": False, "exclou_immunoterapia_previa": False,
        "exclou_neoplasia_previa": False, "finestra_neoplasia_previa_anys": 0.0,
        "permet_neoplasia_previa_curada": False, "biomarcadors_requerits": [],
        "histologia": "no_especificada", "cohort_mesotelioma": "", "exclou_alergia_contrast": False,
        "aclariment_creatinina_minim": 0.0, "ecog_maxim": -1, "resum_ca": "", "cites": [],
    }


# --- IA local -----------------------------------------------------------------------------------

def build_user_prompt(trial: Trial, max_chars: int) -> str:
    rec = trial.primary
    arms = "\n".join(f"- {a}" for r in trial.records for a in r.arms)[:4000]
    conds = "; ".join(dict.fromkeys(c for r in trial.records for c in r.conditions))[:1500]
    inter = "; ".join(dict.fromkeys(i for r in trial.records for i in r.interventions))[:800]
    return (
        f"TITLE: {rec.title}\nPHASE: {rec.phase}\nCONDITIONS: {conds}\nINTERVENTIONS: {inter}\n"
        f"ARMS/COHORTS:\n{arms or '-'}\n\nELIGIBILITY CRITERIA:\n{truncate(trial.eligibility(), max_chars)}"
    )


def normalize_facts(raw: dict) -> dict:
    """Valida i normalitza la sortida del model (tipus, enums i noms de biomarcadors)."""
    facts = empty_facts()
    for key, default in facts.items():
        if key not in raw:
            continue
        value = raw[key]
        if isinstance(default, bool):
            facts[key] = bool(value) if not isinstance(value, str) else value.lower() in ("true", "si", "yes")
        elif isinstance(default, float):
            try:
                facts[key] = float(value)
            except (TypeError, ValueError):
                pass
        elif isinstance(default, int):
            try:
                facts[key] = int(value)
            except (TypeError, ValueError):
                pass
        elif isinstance(default, list):
            items = value if isinstance(value, list) else [value]
            facts[key] = [str(x).strip() for x in items if str(x).strip()]
        else:
            facts[key] = " ".join(value) if isinstance(value, list) else str(value or "").strip()
    if facts["context"] not in CONTEXTS:
        facts["context"] = "altres"
    if facts["histologia"] not in HISTOLOGIES:
        facts["histologia"] = "no_especificada"
    facts["biomarcadors_requerits"] = sorted({canonical_biomarker(b) for b in facts["biomarcadors_requerits"]} - {""})
    facts["cites"] = facts["cites"][:4]
    return facts


_SURGERY_RE = re.compile(
    r"\b(neo-?adjuvant|peri-?operative|pre-?operative"
    r"|(combined with|with|plus|and|before|prior to|followed by|con|y|antes de)\s+"
    r"(surgery|surgical resection|cytoreductive surgery|(extended )?pleurectomy|extrapleural pneumonectomy"
    r"|p/d|epp|cirugia))\b")
_SURGERY_INTERVENTION_RE = re.compile(r"\b(surgery|pleurectomy|decortication|pneumonectomy|cirugia)\b")


def surgery_in_protocol(trial: Trial) -> bool:
    """El protocol inclou una cirurgia (títol, braços o intervencions): és un assaig perioperatori."""
    for rec in trial.records:
        text = fold(" ".join([rec.title, rec.title_es or "", *rec.arms]))
        if _SURGERY_RE.search(text):
            return True
        if any(_SURGERY_INTERVENTION_RE.search(fold(i)) for i in rec.interventions):
            return True
    return False


_NOT_MARKER = {"loss", "of", "by", "ihc", "ngs", "pcr", "fish", "and", "or", "the", "with", "test", "testing",
               "gene", "genes", "en", "de", "del", "la", "el", "i", "o", "y", "per", "positive", "negative",
               "high", "low", "status", "tissue", "tumor", "tumour", "assay", "central", "local", "confirmed",
               "expression", "mutation", "mutations", "deletion", "deficiency", "deficient", "alteration",
               "alterations", "protein", "level", "levels", "documented", "evidence", "known", "lab",
               "immunohistochemistry", "transcriptome", "transcriptomic", "sequencing", "biopsy", "profiling",
               "analysis", "sample", "samples", "available"}


def canonical_biomarker(name: str) -> str:
    f = fold(name)
    for key, needles in (("BAP1", ("bap1", "bap-1")), ("MTAP", ("mtap",)),
                         ("MESOTELINA", ("mesothelin", "msln", "mesotelina")), ("PD-L1", ("pd-l1", "pdl1")),
                         ("NF2", ("nf2",)), ("CDKN2A", ("cdkn2a", "p16")), ("TEAD", ("tead",)),
                         ("KRAS G12C", ("g12c",)), ("BRCA", ("brca",)), ("EZH2", ("ezh2",)),
                         ("HRR", ("hrr", "homologous recombination", "recombinacio homologa"))):
        if any(n in f for n in needles):
            return key
    words = re.sub(r"[^a-z0-9]+", " ", f).split()
    if not any(any(c.isdigit() for c in w) or w not in _NOT_MARKER for w in words):
        return ""  # descripció d'una prova, no un biomarcador concret
    return name.strip().upper()[:40]
