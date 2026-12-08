"""Geografia: normalització de països, detecció de Catalunya i nivell geogràfic (1-3)."""
from __future__ import annotations

from .models import SITE_CLOSED, SITE_INACTIVE, Site
from .textutil import fold

ALIASES = {
    "czech republic": "Czechia",
    "the netherlands": "Netherlands",
    "holland": "Netherlands",
    "uk": "United Kingdom",
    "great britain": "United Kingdom",
    "england": "United Kingdom",
    "scotland": "United Kingdom",
    "wales": "United Kingdom",
    "northern ireland": "United Kingdom",
    "espana": "Spain",
    "españa": "Spain",
    "slovak republic": "Slovakia",
    "republic of ireland": "Ireland",
}

LEVEL_LABELS = {1: "Catalunya", 2: "Resta d'Espanya", 3: "Europa"}


def canonical_country(name: str) -> str:
    raw = (name or "").strip()
    return ALIASES.get(fold(raw), ALIASES.get(raw.lower(), raw))


class Geo:
    def __init__(self, settings: dict):
        g = settings["geografia"]
        self.europe = {fold(c) for c in g["europa"]}
        self.cat_prefixes = tuple(g["catalunya_prefixos_cp"])
        self.cat_regions = {fold(r) for r in g["catalunya_regions"]}

    def is_europe(self, site: Site) -> bool:
        return fold(canonical_country(site.country)) in self.europe

    def is_spain(self, site: Site) -> bool:
        return canonical_country(site.country) == "Spain"

    def is_catalonia(self, site: Site) -> bool:
        if not self.is_spain(site):
            return False
        cp = (site.postcode or "").strip()
        if len(cp) == 5 and cp.isdigit():
            return cp.startswith(self.cat_prefixes)
        return fold(site.region) in self.cat_regions or fold(site.city) in self.cat_regions

    def site_level(self, site: Site) -> int | None:
        if self.is_catalonia(site):
            return 1
        if self.is_spain(site):
            return 2
        if self.is_europe(site):
            return 3
        return None

    def trial_level(self, sites: list[Site]) -> tuple[int | None, bool]:
        """Nivell més proper entre els centres disponibles.

        Retorna (nivell, nomes_tancats). Si cap centre europeu està obert o en estat desconegut,
        es calcula amb els tancats i nomes_tancats=True.
        """
        available = [s for s in sites if s.status not in (SITE_CLOSED, SITE_INACTIVE)]
        levels = [lv for lv in (self.site_level(s) for s in available) if lv is not None]
        if levels:
            return min(levels), False
        levels = [lv for lv in (self.site_level(s) for s in sites) if lv is not None]
        if levels:
            return min(levels), True
        return None, False
