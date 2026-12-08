"""Rellevància clínica d'un assaig fusionat: específic, basket o diana molecular."""
from __future__ import annotations

import re

from .models import Trial
from .textutil import fold, split_criteria

ESPECIFIC = "especific"
BASKET = "basket"
DIANA = "diana"

RELEVANCE_LABELS = {
    ESPECIFIC: "Específic de mesotelioma",
    BASKET: "Basket amb mesotelioma",
    DIANA: "Diana molecular rellevant",
}


def _has_any(text: str, terms: list[str]) -> list[str]:
    return [t for t in terms if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", text)]


def classify(trial: Trial, settings: dict) -> tuple[str | None, str]:
    cfg = settings["cerca"]["relleva"]
    meso = [fold(t) for t in cfg["mesotelioma"]]
    titles = fold(" ".join(r.title + " " + r.title_es for r in trial.records))
    conditions = [fold(c) for r in trial.records for c in r.conditions if c.strip()]
    cond_text = " ".join(conditions)
    rest = fold(" ".join(
        " ".join(r.keywords + r.arms + r.interventions) + " " + r.eligibility for r in trial.records))
    everything = " ".join((titles, cond_text, rest))

    def mentions_meso(text: str) -> bool:
        return any(m in text for m in meso)

    if mentions_meso(everything):
        if _peritoneal_only(everything, meso):
            return None, "només mesotelioma peritoneal"
        if mentions_meso(titles):
            return ESPECIFIC, "mesotelioma al títol"
        if conditions and all(mentions_meso(c) or "pleura" in c for c in conditions):
            return ESPECIFIC, "totes les condicions són de mesotelioma"
        return BASKET, "el mesotelioma apareix en una cohort o als criteris"

    # Diana molecular sense menció del mesotelioma: només assaigs basket de tumors sòlids
    arms = fold(" ".join(a for r in trial.records for a in r.arms))
    inclusion = fold(" ".join(split_criteria(r.eligibility)[0] for r in trial.records))
    target_zone = " ".join((titles, arms, inclusion))
    basket_zone = " ".join((titles, cond_text, arms))
    strong = _has_any(target_zone, [fold(t) for t in cfg["dianes"]])
    weak = _has_any(target_zone, [fold(t) for t in cfg.get("dianes_febles", [])])
    is_basket = any(fold(b) in basket_zone for b in cfg["basket"])
    if strong and is_basket:
        return DIANA, "diana: " + ", ".join(sorted(set(strong)))
    if weak and is_basket and ("bap1" in target_zone or "bap-1" in target_zone):
        return DIANA, "diana: " + ", ".join(sorted(set(weak)))
    return None, "sense relació amb el mesotelioma"


def _peritoneal_only(text: str, meso: list[str]) -> bool:
    """Cert si totes les mencions del mesotelioma són de mesotelioma peritoneal."""
    stripped = re.sub(r"peritoneal\s+(malignant\s+)?(mesothelioma|mesotelioma)", " ", text)
    stripped = re.sub(r"(mesothelioma|mesotelioma)\s+(of\s+the\s+|del\s+)?peritone\w*", " ", stripped)
    return not any(m in stripped for m in meso)
