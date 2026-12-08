"""Publicació: commit i push de docs/data/ (només dades públiques), amb el guardià de privacitat."""
from __future__ import annotations

import os
import subprocess
from datetime import date

from . import config, privacy

DATA_FILES = ["docs/data/trials.json", "docs/data/metadata.json"]


class PublishError(RuntimeError):
    pass


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    # GIT_TERMINAL_PROMPT=0: en una tasca programada no hi ha ningú per escriure una contrasenya
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", *args], cwd=config.ROOT, capture_output=True, text=True, check=check, env=env)


def _has_remote() -> bool:
    return (_git("rev-parse", "--is-inside-work-tree", check=False).returncode == 0
            and bool(_git("remote", check=False).stdout.strip()))


def sync(settings: dict) -> str:
    """Abans d'executar: porta els canvis de GitHub (p. ex. publicats per un altre ordinador).
    Només avança si és directe (--ff-only); si no ho és, s'atura i avisa en lloc de barrejar res."""
    if not _has_remote():
        return "sense remot: no cal sincronitzar"
    pull = _git("pull", "--ff-only", "--quiet", "origin", settings["publicacio"].get("branca", "main"), check=False)
    if pull.returncode != 0:
        raise PublishError(f"no s'ha pogut actualitzar des de GitHub (git pull): {pull.stderr.strip()[:300]}")
    return "al dia amb GitHub"


def publish(settings: dict) -> str:
    cfg = settings["publicacio"]
    if not _has_remote():
        return "no és un repositori git amb remot: no es publica"
    _git("add", "--", *DATA_FILES)
    issues = privacy.check_staged()
    if issues:
        _git("reset", "-q", "--", *DATA_FILES, check=False)
        detail = "; ".join(f"{p}: {', '.join(f)}" for p, f in issues)
        raise PublishError(f"PUBLICACIÓ BLOQUEJADA pel guardià de privacitat: {detail}")
    if _git("diff", "--cached", "--quiet", check=False).returncode == 0:
        return "sense canvis a publicar"
    message = cfg.get("missatge", "Actualització setmanal ({data})").format(data=date.today().isoformat())
    _git("commit", "-m", message)
    push = _git("push", "origin", cfg.get("branca", "main"), check=False)
    if push.returncode != 0:
        raise PublishError(f"git push ha fallat: {push.stderr.strip()[:300]}")
    return "publicat a GitHub"
