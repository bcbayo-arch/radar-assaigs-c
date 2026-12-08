"""Línia d'ordres: python -m radar <ordre>."""
from __future__ import annotations

import argparse
import sys

from . import config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="radar", description="Radar d'assaigs clínics (mesotelioma pleural)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("executar", aliases=["run"], help="execució setmanal completa")
    run.add_argument("--sense-ia", action="store_true", help="no fer servir Ollama (només heurístiques)")
    run.add_argument("--limit-ia", type=int, default=None, help="màxim d'avaluacions noves amb IA")
    run.add_argument("--sense-correu", action="store_true", help="no generar ni enviar el correu")
    run.add_argument("--correu", choices=["file", "smtp"], help="força el transport del correu")
    push = run.add_mutually_exclusive_group()
    push.add_argument("--push", dest="push", action="store_true", default=None, help="publicar a GitHub")
    push.add_argument("--sense-push", dest="push", action="store_false", help="no publicar a GitHub")
    run.add_argument("-v", "--verbose", action="store_true")

    priv = sub.add_parser("privacitat", help="comprova que no hi hagi identificadors en fitxers versionables")
    priv.add_argument("--staged", action="store_true", help="només els fitxers preparats per al commit")
    priv.add_argument("paths", nargs="*")

    sub.add_parser("correu-prova", help="envia un correu de prova amb la configuració de .env")
    sub.add_parser("estat", help="mostra les últimes execucions")
    sub.add_parser("instal-hook", help="instal·la el hook pre-commit del guardià de privacitat")

    args = parser.parse_args(argv)

    if args.cmd in ("executar", "run"):
        from .pipeline import Options, run as run_pipeline, setup_logging
        setup_logging(args.verbose)
        return run_pipeline(Options(use_llm=not args.sense_ia, llm_limit=args.limit_ia,
                                    send_mail=not args.sense_correu, mail_transport=args.correu,
                                    push=args.push))

    if args.cmd == "privacitat":
        from pathlib import Path
        from . import privacy
        if args.staged:
            issues = privacy.check_staged()
        else:
            paths = [Path(p).resolve() for p in args.paths] or [
                p for p in config.ROOT.rglob("*")
                if not any(part in {".git", ".venv", "private", "state", "medical-reports", "__pycache__"}
                           for part in p.relative_to(config.ROOT).parts)
                and p.name != "patient_profile.yaml" and p.name != ".env"]
            issues = privacy.scan_paths(paths)
        if issues:
            for path, found in issues:
                print(f"BLOQUEJAT {path}: {', '.join(found)}", file=sys.stderr)
            return 1
        print("Privacitat: cap identificador trobat.")
        return 0

    if args.cmd == "correu-prova":
        import smtplib
        import ssl
        from email.message import EmailMessage
        settings, env = config.load_settings(), config.load_env()
        user, pwd = env.get("RADAR_SMTP_USER"), env.get("RADAR_SMTP_PASSWORD")
        to = [x.strip() for x in env.get("RADAR_MAIL_TO", "").split(",") if x.strip()]
        if not (user and pwd and to):
            print("Falten RADAR_SMTP_USER, RADAR_SMTP_PASSWORD o RADAR_MAIL_TO a .env", file=sys.stderr)
            return 1
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = "Radar d'assaigs: correu de prova", env.get("RADAR_MAIL_FROM", user), ", ".join(to)
        msg.set_content("Si llegiu això, l'enviament setmanal del radar funciona.")
        cfg = settings["correu"]
        with smtplib.SMTP(cfg["smtp_host"], int(cfg.get("smtp_port", 587)), timeout=60) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(user, pwd)
            smtp.send_message(msg)
        print(f"Correu de prova enviat a {len(to)} destinatari(s).")
        return 0

    if args.cmd == "estat":
        from .store import Store
        store = Store(config.DB_PATH)
        for row in store.last_runs(10):
            print(f"#{row['id']} {row['started']} → {row['finished'] or '—'} ok={row['ok']} {row['stats'] or ''}"[:400])
        store.close()
        return 0

    if args.cmd == "instal-hook":
        hook = config.ROOT / ".git" / "hooks" / "pre-commit"
        if not hook.parent.exists():
            print("No és un repositori git (feu git init primer).", file=sys.stderr)
            return 1
        python = sys.executable
        hook.write_text(f'#!/bin/sh\n# Guardià de privacitat del radar\n"{python}" -m radar privacitat --staged || exit 1\n',
                        encoding="utf-8")
        hook.chmod(0o755)
        print(f"Hook instal·lat: {hook}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
