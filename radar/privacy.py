"""Guardià de privacitat: bloqueja qualsevol commit que contingui identificadors del pacient.

Busca els termes de private/denylist.txt (local, ignorat per Git) i patrons d'identificadors
sanitaris (CIP del CatSalut, DNI/NIE) als fitxers que s'han de versionar.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from . import config

PATTERNS = [
    ("CIP", re.compile(r"\b[A-Z]{4}\d{10}\b")),
    ("DNI/NIE", re.compile(r"\b[XYZ]?\d{7,8}[A-HJ-NP-TV-Z]\b")),
]
TEXT_SUFFIXES = {".json", ".html", ".js", ".css", ".md", ".yaml", ".yml", ".py", ".txt", ".ps1", ".sh",
                 ".plist", ".xml", ".example", ".toml", ".cfg", ""}


def load_denylist(path: Path | None = None) -> list[str]:
    path = path or config.DENYLIST_PATH
    if not path.exists():
        return []
    terms = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            terms.append(line.lower())
    return terms


def scan_text(text: str, denylist: list[str]) -> list[str]:
    found = []
    low = text.lower()
    for term in denylist:
        if term in low:
            found.append(f"terme prohibit ({term[:2]}…)")
    for label, pattern in PATTERNS:
        if pattern.search(text):
            found.append(f"patró {label}")
    return found


_SKIP_DIRS = {".git", ".venv", "__pycache__", "state", "private", "medical-reports"}


def _expand(paths: list[Path]):
    """Fitxers dels camins donats; les carpetes es recorren senceres (menys les privades i les eines)."""
    for path in paths:
        if path.is_dir():
            for sub in sorted(path.rglob("*")):
                if sub.is_file() and not _SKIP_DIRS.intersection(sub.relative_to(path).parts):
                    yield sub
        else:
            yield path


def scan_paths(paths: list[Path], denylist: list[str] | None = None) -> list[tuple[str, list[str]]]:
    denylist = load_denylist() if denylist is None else denylist
    issues = []
    for path in _expand(paths):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found = scan_text(text, denylist)
        if found:
            issues.append((str(path.relative_to(config.ROOT)), found))
    return issues


def staged_paths() -> list[Path]:
    out = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
                         cwd=config.ROOT, capture_output=True, text=True, check=True).stdout
    return [config.ROOT / p for p in out.splitlines() if p.strip()]


def check_staged() -> list[tuple[str, list[str]]]:
    return scan_paths(staged_paths())
