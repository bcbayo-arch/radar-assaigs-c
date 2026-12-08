"""Rutes del projecte i càrrega de configuració (settings, perfil clínic, .env)."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
STATE_DIR = ROOT / "state"
PRIVATE_DIR = ROOT / "private"
DOCS_DIR = ROOT / "docs"
DATA_DIR = DOCS_DIR / "data"

SETTINGS_PATH = CONFIG_DIR / "settings.yaml"
PROFILE_PATH = CONFIG_DIR / "patient_profile.yaml"
PROFILE_EXAMPLE_PATH = CONFIG_DIR / "patient_profile.example.yaml"
ENV_PATH = ROOT / ".env"
DB_PATH = STATE_DIR / "radar.sqlite"
DENYLIST_PATH = PRIVATE_DIR / "denylist.txt"


class ConfigError(RuntimeError):
    pass


def _load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name}: s'esperava un diccionari YAML")
    return data


def load_settings(path: Path | None = None) -> dict:
    settings = _load_yaml(path or SETTINGS_PATH)
    # Model d'Ollama propi de cada ordinador (.env no versionat): p. ex. un de més petit al PC sense GPU
    model = load_env().get("RADAR_IA_MODEL", "").strip()
    if model:
        settings["ia"]["model"] = model
    return settings


def load_profile(path: Path | None = None) -> dict:
    path = path or PROFILE_PATH
    if not path.exists():
        raise ConfigError(
            f"Falta {path.relative_to(ROOT)}. Copieu {PROFILE_EXAMPLE_PATH.relative_to(ROOT)} "
            "i ompliu-lo amb el perfil clínic (no es versiona)."
        )
    return _load_yaml(path)


def load_env(path: Path | None = None) -> dict[str, str]:
    """Llegeix KEY=VALUE de .env (si existeix) i hi superposa les variables d'entorn."""
    env: dict[str, str] = {}
    path = path or ENV_PATH
    if path.exists():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")
    for key, value in os.environ.items():
        if key.startswith("RADAR_"):
            env[key] = value
    return env


def ensure_dirs() -> None:
    for d in (STATE_DIR, STATE_DIR / "logs", STATE_DIR / "outbox", DATA_DIR):
        d.mkdir(parents=True, exist_ok=True)
