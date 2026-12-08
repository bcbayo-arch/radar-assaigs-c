"""Neteja de text i extracció d'identificadors de registre."""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import date

NCT_RE = re.compile(r"\bNCT\d{8}\b", re.I)
EUCT_RE = re.compile(r"\b(\d{4}-5\d{5}-\d{2}-\d{2})\b")
EUDRACT_RE = re.compile(r"\b(\d{4}-[0-4]\d{5}-\d{2})\b(?!-\d)")
_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"<\s*br\s*/?\s*>|</\s*p\s*>|</\s*li\s*>", re.I)


def clean_html(text: str | None) -> str:
    if not text:
        return ""
    text = _BR_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = html.unescape(html.unescape(text))   # REEC de vegades escapa dues vegades (&amp;acute;)
    text = text.replace("\r", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_DATE_RES = (
    (re.compile(r"^(\d{4})-(\d{2})-(\d{2})"), (1, 2, 3)),     # 2026-07-27 (CT.gov, ISO)
    (re.compile(r"^(\d{2})[/-](\d{2})[/-](\d{4})"), (3, 2, 1)),  # 30/01/2026 (CTIS), 24-03-2023 (REEC)
    (re.compile(r"^(\d{4})-(\d{2})$"), (1, 2, None)),           # 2026-07
)


def parse_date(text: str | None) -> date | None:
    """Data en qualsevol dels formats dels registres; None si no es reconeix."""
    text = (text or "").strip()
    for regex, (y, m, d) in _DATE_RES:
        hit = regex.match(text)
        if hit:
            try:
                return date(int(hit.group(y)), int(hit.group(m)), int(hit.group(d)) if d else 1)
            except ValueError:
                return None
    return None


_SITE_SYNONYMS = {"university": "universitari", "universitario": "universitari", "universitaria": "universitari",
                  "catalan": "catala", "institute": "institut", "instituto": "institut", "oncology": "oncologia",
                  "hospitalario": "hospital", "hosp": "hospital", "clinico": "clinic"}
_SITE_STOP = {"de", "of", "d", "i", "y", "the", "del", "la", "el", "l", "and"}


def site_key(name: str) -> frozenset[str]:
    """Clau d'un centre independent de l'idioma, l'ordre i la grafia
    ("University Hospital Vall d'Hebron" == "HOSPITAL UNIVERSITARI VALL D'HEBRON")."""
    words = re.sub(r"[^a-z0-9]+", " ", fold(name)).split()
    return frozenset(_SITE_SYNONYMS.get(w, w) for w in words if w not in _SITE_STOP)


def fold(text: str) -> str:
    """Minúscules i sense accents, per comparar."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def ids_from_text(text: str) -> list[str]:
    out: list[str] = []
    for m in NCT_RE.findall(text or ""):
        out.append("NCT:" + m.upper())
    for m in EUCT_RE.findall(text or ""):
        out.append("EUCT:" + m)
    for m in EUDRACT_RE.findall(text or ""):
        out.append("EUDRACT:" + m)
    return out


def classify_id(value: str) -> str | None:
    """Converteix un identificador lliure en 'TIPUS:valor' si és reconeixible."""
    value = (value or "").strip()
    if not value:
        return None
    found = ids_from_text(value)
    if found:
        return found[0]
    return None


def protocol_id(code: str | None) -> str | None:
    """Codi de protocol del promotor normalitzat (per creuar registres)."""
    norm = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    if len(norm) < 5 or norm.isdigit():
        return None
    return "PROTO:" + norm


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rsplit("\n", 1)[0] + "\n[...text retallat...]"


def split_criteria(text: str) -> tuple[str, str]:
    """Separa criteris d'inclusió i d'exclusió (si es pot)."""
    m = re.search(r"(?im)^\W*(exclusion criteria|criterios de exclusi[oó]n|key exclusion)", text or "")
    if not m:
        return text or "", ""
    return text[: m.start()], text[m.start():]
