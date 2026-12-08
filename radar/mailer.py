"""Correu setmanal privat (HTML en català): novetats, canvis d'estat i millors opcions, amb les
alertes que depenen del perfil clínic. Sempre se'n desa una còpia a state/outbox/."""
from __future__ import annotations

import html
import smtplib
import ssl
from datetime import date
from email.message import EmailMessage

from . import config
from .export import STATUS_LABELS, site_lists
from .geo import LEVEL_LABELS, Geo

LEVEL_COLORS = {1: "#0b6e4f", 2: "#1f5fa8", 3: "#6b4fa0"}


def _e(text) -> str:
    return html.escape(str(text or ""))


def _trial_block(res, geo: Geo) -> str:
    t, a = res.trial, res.assessment
    rec = t.primary
    cat = [c["nom"] + ("" if c["obert"] else " (tancat)") for c in site_lists(t, geo)[0]]
    links = " · ".join(f'<a href="{_e(r.url)}">{_e({"ctgov": "ClinicalTrials.gov", "ctis": "CTIS", "reec": "REEC"}[r.source])}</a>'
                       for r in t.records)
    alerts = "".join(f"<li>{_e(x)}</li>" for x in a.alerts) or "<li>Sense avisos.</li>"
    summary = res.facts.get("resum_ca") or ""
    cohort = res.facts.get("cohort_mesotelioma") or ""
    ids = " · ".join(x for x in (t.id_of("NCT"), t.id_of("EUCT")) if x)
    return f"""
<div style="border:1px solid #d9dee5;border-left:5px solid {LEVEL_COLORS.get(res.level, '#999')};
            border-radius:6px;padding:12px 14px;margin:12px 0;">
  <div style="font-size:12px;color:#555;">{_e(LEVEL_LABELS.get(res.level))} · {_e(STATUS_LABELS.get(t.status))}
    · puntuació <b>{a.score}</b>/100 · {_e(ids)}</div>
  <div style="font-size:15px;font-weight:600;margin:4px 0;">{_e(rec.title)}</div>
  <div style="font-size:13px;margin:2px 0 6px;"><b>{_e(a.verdict)}</b></div>
  {f'<div style="font-size:13px;margin-bottom:6px;">{_e(summary)}</div>' if summary else ''}
  {f'<div style="font-size:12px;color:#444;margin-bottom:6px;">Cohort de mesotelioma: {_e(cohort)}</div>' if cohort else ''}
  <ul style="font-size:13px;margin:4px 0 6px 18px;padding:0;">{alerts}</ul>
  {f'<div style="font-size:12px;color:#444;">Centres a Catalunya: {_e(", ".join(cat))}</div>' if cat else ''}
  <div style="font-size:12px;margin-top:4px;">{links}</div>
</div>"""


def build_html(results, gone, settings: dict, profile: dict, env: dict, stats: dict,
               warnings: list[str]) -> str:
    geo = Geo(settings)
    inici = stats.get("inici_seguiment", "")
    new = [r for r in results if r.first_seen and r.first_seen[:10] > inici]
    new = [r for r in new if any(k == "nou" for k, _ in r.events)]
    changed = [r for r in results if any(k == "canvi_estat" for k, _ in r.events)]
    principal = set(settings["cerca"]["estats_principals"])
    best = [r for r in results if r.trial.status in principal][: settings["correu"].get("max_millors_opcions", 10)]
    dash = env.get("RADAR_DASHBOARD_URL", "")

    def section(title: str, items, empty: str) -> str:
        body = "".join(_trial_block(r, geo) for r in items) if items else f"<p style='color:#666'>{_e(empty)}</p>"
        return f"<h2 style='font-size:17px;margin:22px 0 6px;color:#1b2a3a;'>{_e(title)}</h2>{body}"

    status_changes = "".join(
        f"<li><b>{_e(r.trial.key)}</b>: {_e(d)}</li>" for r in changed for k, d in r.events if k == "canvi_estat")
    source_rows = "".join(
        f"<li>{_e(name)}: {'✅' if rep['ok'] else '⚠️ ha fallat'} ({rep['registres']} registres)</li>"
        for name, rep in stats.get("fonts", {}).items())
    warn = "".join(f"<li>{_e(w)}</li>" for w in warnings)
    gone_list = "".join(f"<li>{_e(g['trial_key'])}</li>" for g in gone)
    situacio = (profile.get("estat_malaltia") or {}).get("situacio", "")
    return f"""<!DOCTYPE html><html lang="ca"><head><meta charset="utf-8"></head>
<body style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1b1f24;max-width:760px;margin:auto;padding:16px;">
<h1 style="font-size:20px;margin:0 0 4px;">Radar d'assaigs clínics · {date.today().strftime('%d/%m/%Y')}</h1>
<p style="margin:0 0 12px;color:#444;font-size:14px;">
  {stats.get('assaigs', 0)} assaigs seguits · <b>{len(new)} nous</b> · {len(changed)} canvis d'estat ·
  {stats.get('avaluats_ia', 0)} avaluats amb IA local · situació al perfil: <b>{_e(situacio)}</b>
  {f'· <a href="{_e(dash)}">obrir el dashboard</a>' if dash else ''}</p>
<ul style="font-size:13px;color:#444;">{source_rows}</ul>
{f'<h2 style="font-size:16px;color:#8a4b00;">Avisos</h2><ul style="font-size:13px;">{warn}</ul>' if warn else ''}
{section("Novetats", new, "Primera revisió: tots els assaigs trobats avui són el punt de partida. Les novetats es comptaran a partir de la propera setmana." if stats.get("primera_setmana") else "Cap assaig nou aquesta setmana.")}
{f'<h2 style="font-size:17px;margin:22px 0 6px;">Canvis d&#39;estat</h2><ul style="font-size:13px;">{status_changes}</ul>' if status_changes else ''}
{section("Millors opcions (reclutant o a punt de reclutar)", best, "Cap assaig obert.")}
{f'<h2 style="font-size:16px;">Ja no apareixen</h2><ul style="font-size:13px;">{gone_list}</ul>' if gone_list else ''}
<p style="font-size:12px;color:#666;border-top:1px solid #ddd;padding-top:10px;margin-top:24px;">
Informació orientativa generada automàticament a partir de registres públics i d'un model d'IA local.
Les puntuacions i els avisos no són una valoració mèdica: qualsevol decisió s'ha de parlar amb l'equip d'oncologia.
Correu privat: conté dades del perfil clínic; no el reenvieu.</p>
</body></html>"""


def send(results, gone, settings: dict, profile: dict, env: dict, stats: dict, warnings: list[str],
         transport: str | None = None) -> str:
    cfg = settings["correu"]
    body = build_html(results, gone, settings, profile, env, stats, warnings)
    today = date.today()
    outbox = config.STATE_DIR / "outbox" / f"radar-{today.isoformat()}.html"
    outbox.parent.mkdir(parents=True, exist_ok=True)
    outbox.write_text(body, encoding="utf-8")

    transport = transport or cfg.get("transport", "file")
    if transport == "file":
        return f"desat a {outbox}"
    if transport != "smtp":
        raise ValueError(f"transport de correu desconegut: {transport}")
    user, password = env.get("RADAR_SMTP_USER"), env.get("RADAR_SMTP_PASSWORD")
    to = [x.strip() for x in env.get("RADAR_MAIL_TO", "").split(",") if x.strip()]
    if not (user and password and to):
        return f"SMTP sense configurar (.env): desat a {outbox}"
    msg = EmailMessage()
    msg["Subject"] = cfg["assumpte"].format(data=today.strftime("%d/%m/%Y"))
    msg["From"] = env.get("RADAR_MAIL_FROM", user)
    msg["To"] = ", ".join(to)
    msg.set_content("Aquest correu és en format HTML. Obriu-lo amb un client de correu que el mostri.")
    msg.add_alternative(body, subtype="html")
    with smtplib.SMTP(cfg["smtp_host"], int(cfg.get("smtp_port", 587)), timeout=60) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(user, password)
        smtp.send_message(msg)
    return f"enviat a {len(to)} destinatari(s) via {cfg['smtp_host']}"
