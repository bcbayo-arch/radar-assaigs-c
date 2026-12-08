"""Pipeline setmanal: cerca → normalització → deduplicació → canvis → IA → JSON → correu → git."""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime

from . import config, export, mailer, publish
from .extract import SYSTEM_PROMPT, SCHEMA, build_user_prompt, heuristic_facts, normalize_facts
from .geo import Geo
from .http import Client
from .llm import LLMError, Ollama
from .merge import merge
from .models import SourceRecord, Trial
from .relevance import classify
from .scoring import Assessment, assess
from .sources import ctgov, ctis, reec
from .store import Store, now_iso

log = logging.getLogger("radar")

SOURCE_NAMES = {"ctgov": "ClinicalTrials.gov", "ctis": "CTIS (EMA)", "reec": "REEC (AEMPS)"}


@dataclass
class Options:
    use_llm: bool = True
    llm_limit: int | None = None
    send_mail: bool = True
    mail_transport: str | None = None
    push: bool | None = None          # None: segons settings.yaml


@dataclass
class Result:
    trial: Trial
    relevance: str
    relevance_reason: str
    level: int
    only_closed_sites: bool
    facts: dict
    assessment: Assessment
    first_seen: str = ""
    last_changed: str = ""
    events: list[tuple[str, str]] = field(default_factory=list)


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def is_new(res, inici: str) -> bool:
    """Nou = vist per primer cop després del dia inicial del seguiment."""
    return bool(res.first_seen) and res.first_seen[:10] > inici


def eval_hash(trial: Trial) -> str:
    rec = trial.primary
    return _sha({"t": rec.title, "e": trial.eligibility(), "a": sorted(a for r in trial.records for a in r.arms)})


def content_hash(trial: Trial) -> str:
    sites = sorted({(s.name.lower(), s.city.lower(), s.country, s.status) for s in trial.sites})
    return _sha({"e": eval_hash(trial), "s": trial.status_by_source, "sites": sites})


# --- 1. Cerca a les fonts --------------------------------------------------------------------

def fetch_all(client: Client, store: Store, settings: dict, run_id: int,
              warnings: list[str]) -> tuple[list[SourceRecord], dict[str, dict]]:
    cerca = settings["cerca"]
    statuses = cerca["estats_principals"] + cerca["estats_secundaris"]
    records: list[SourceRecord] = []
    report: dict[str, dict] = {}

    def run_source(name: str, func):
        try:
            recs = func()
            store.save_source_records(name, recs, run_id)
            report[name] = {"ok": True, "registres": len(recs)}
            return recs
        except Exception as exc:  # una font secundària no ha d'aturar el pipeline
            log.exception("La font %s ha fallat", name)
            cached = store.load_source_records(name)
            warnings.append(f"{SOURCE_NAMES[name]} ha fallat ({exc}). S'usen {len(cached)} registres "
                            "de l'última execució correcta.")
            report[name] = {"ok": False, "registres": len(cached), "error": str(exc)[:300]}
            return cached

    records += run_source("ctgov", lambda: ctgov.search(client, settings, statuses))
    records += run_source("ctis", lambda: _fetch_ctis(client, store, settings, warnings))
    records += run_source("reec", lambda: _fetch_reec(client, settings, warnings))
    return records, report


def _fetch_ctis(client: Client, store: Store, settings: dict, warnings: list[str]) -> list[SourceRecord]:
    out = []
    for row in ctis.search(client, settings):
        ct = row["ctNumber"]
        version = row.get("lastPublicationUpdate") or row.get("lastUpdated") or ""
        full = store.raw_get("ctis", ct, version)
        if full is None:
            try:
                full = ctis.retrieve(client, ct)
                store.raw_put("ctis", ct, version, full)
            except Exception as exc:
                warnings.append(f"CTIS: no s'ha pogut llegir el detall de {ct} ({exc})")
                full = {}
        out.append(ctis.parse(row, full))
    return out


def _fetch_reec(client: Client, settings: dict, warnings: list[str]) -> list[SourceRecord]:
    out = []
    for row in reec.search(client, settings):
        ident = row["identificador"]
        try:
            det = reec.detail(client, ident)
        except Exception as exc:
            warnings.append(f"REEC: no s'ha pogut llegir el detall de {ident} ({exc})")
            det = {"identificador": ident}
        out.append(reec.parse(row, det))
    return out


def enrich(client: Client, store: Store, records: list[SourceRecord], settings: dict,
           geo: Geo, warnings: list[str]) -> list[SourceRecord]:
    """Completa amb CTIS/REEC els assaigs trobats a ClinicalTrials.gov (i a l'inrevés)."""
    have = {i for r in records for i in r.ids}
    have_src = {(r.source, i) for r in records for i in r.ids}
    extra: list[SourceRecord] = []
    today = date.today().isoformat()
    for rec in list(records):
        if rec.stale or classify(Trial(rec.source_id, [rec]), settings)[0] is None:
            continue
        euct = next((i.split(":", 1)[1] for i in rec.ids if i.startswith("EUCT:")), None)
        nct = next((i.split(":", 1)[1] for i in rec.ids if i.startswith("NCT:")), None)
        try:
            if rec.source == "ctgov" and euct and ("ctis", f"EUCT:{euct}") not in have_src:
                full = store.raw_get("ctis", euct, today)
                if full is None:
                    full = ctis.retrieve(client, euct)
                    store.raw_put("ctis", euct, today, full)
                extra.append(ctis.parse(None, full))
            if rec.source == "ctgov" and euct and ("reec", f"EUCT:{euct}") not in have_src \
                    and any(geo.is_spain(s) for s in rec.sites):
                extra.append(reec.parse(None, reec.detail(client, euct)))
            if rec.source in ("ctis", "reec") and nct and ("ctgov", f"NCT:{nct}") not in have_src \
                    and f"NCT:{nct}" not in have:
                extra.append(ctgov.fetch(client, nct))
        except Exception as exc:
            log.info("Enriquiment de %s %s no disponible: %s", rec.source, rec.source_id, exc)
    if extra:
        log.info("Enriquiment: %d registres addicionals", len(extra))
    return records + extra


# --- 2. Avaluació ------------------------------------------------------------------------------

def evaluate(trials: list[tuple[Trial, str, str, int, bool]], store: Store, settings: dict, profile: dict,
             opts: Options, warnings: list[str]) -> list[Result]:
    ia = settings["ia"]
    llm = Ollama(ia["url"], ia["model"], ia.get("num_ctx", 16384), ia.get("timeout_s", 900))
    use_llm = opts.use_llm
    if use_llm:
        ok, msg = llm.available()
        if not ok:
            warnings.append(f"IA local no disponible: {msg}. S'han fet servir heurístiques.")
            use_llm = False

    # Primer una passada heurística per ordenar per prioritat (la IA comença pels millors)
    prelim = []
    for trial, rel, reason, level, closed in trials:
        h = heuristic_facts(trial)
        prelim.append((assess(trial, rel, level, closed, h, profile, settings).score, trial, rel, reason,
                       level, closed, h))
    prelim.sort(key=lambda x: -x[0])

    results: list[Result] = []
    llm_calls = 0
    pv = int(ia.get("versio_prompt", 1))
    for _, trial, rel, reason, level, closed, hfacts in prelim:
        eh = eval_hash(trial)
        facts = store.get_eval(trial.key, eh, ia["model"], pv) if use_llm else None
        if facts is None and use_llm and (opts.llm_limit is None or llm_calls < opts.llm_limit):
            llm_calls += 1
            try:
                started = datetime.now()
                raw = llm.structured(SYSTEM_PROMPT, build_user_prompt(trial, ia["max_caracters_criteris"]),
                                     SCHEMA)
                facts = normalize_facts(raw)
                store.put_eval(trial.key, eh, ia["model"], pv, "ia", facts)
                facts["_method"] = "ia"
                log.info("IA %s: %.0fs", trial.key, (datetime.now() - started).total_seconds())
            except LLMError as exc:
                warnings.append(f"IA: error avaluant {trial.key} ({exc}); s'usen heurístiques")
                facts = None
        if facts is None:
            facts = store.get_eval(trial.key, eh, ia["model"], pv) or dict(hfacts, _method="heuristica")
        assessment = assess(trial, rel, level, closed, facts, profile, settings)
        results.append(Result(trial, rel, reason, level, closed, facts, assessment))
    if use_llm:
        log.info("Avaluacions noves amb IA: %d", llm_calls)
    return results


# --- 3. Canvis ---------------------------------------------------------------------------------

def track_changes(results: list[Result], store: Store, run_id: int, failed_sources: set[str]) -> None:
    seen_at = now_iso()
    previously_included = store.included_keys()
    current = set()
    for res in results:
        t = res.trial
        current.add(t.key)
        store.set_aliases(t.key, t.all_ids)
        prev = store.get_trial(t.key)
        ch = content_hash(t)
        changed = prev is None or prev["content_hash"] != ch
        if prev is None:
            res.events.append(("nou", ""))
        else:
            old = json.loads(prev["status_by_source"] or "{}")
            diffs = [f"{config_name(src)}: {old.get(src, '—')} → {st}"
                     for src, st in t.status_by_source.items() if old.get(src) and old.get(src) != st]
            if diffs:
                res.events.append(("canvi_estat", "; ".join(diffs)))
            elif changed:
                res.events.append(("modificat", ""))
            if not prev["included"]:
                res.events.append(("reaparegut", ""))
        row = store.upsert_trial(t.key, ch, t.status_by_source, changed, True, seen_at)
        res.first_seen, res.last_changed = row["first_seen"], row["last_changed"]
        for kind, detail in res.events:
            store.add_event(run_id, t.key, kind, detail)
    gone = previously_included - current
    if gone and not failed_sources:
        store.mark_not_included(gone)
        for key in gone:
            store.add_event(run_id, key, "desaparegut", "ja no compleix els filtres o ha tancat")
    store.commit()


def config_name(src: str) -> str:
    return SOURCE_NAMES.get(src, src)


# --- Execució completa ---------------------------------------------------------------------------

def run(opts: Options) -> int:
    config.ensure_dirs()
    settings = config.load_settings()
    profile = config.load_profile()
    env = config.load_env()
    store = Store(config.DB_PATH)
    run_id = store.start_run()
    warnings: list[str] = []
    stats: dict = {}
    ok = False
    do_push = settings["publicacio"].get("git_push", False) if opts.push is None else opts.push
    try:
        if do_push:
            try:
                log.info("Sincronització: %s", publish.sync(settings))
            except publish.PublishError as exc:
                warnings.append(f"{exc}. Aquesta setmana no es publicarà.")
                do_push = False
        client = Client(min_interval=1.0)
        geo = Geo(settings)
        records, source_report = fetch_all(client, store, settings, run_id, warnings)
        failed = {s for s, r in source_report.items() if not r["ok"]}
        records = enrich(client, store, records, settings, geo, warnings)
        trials = merge(records, store.aliases())

        allowed = set(settings["cerca"]["estats_principals"] + settings["cerca"]["estats_secundaris"])
        selected, discarded = [], {"sense_relacio": 0, "fora_europa": 0, "estat": 0}
        for trial in trials:
            rel, reason = classify(trial, settings)
            if rel is None:
                discarded["sense_relacio"] += 1
                continue
            level, closed = geo.trial_level(trial.sites)
            if level is None:
                discarded["fora_europa"] += 1
                continue
            if trial.status not in allowed:
                discarded["estat"] += 1
                continue
            selected.append((trial, rel, reason, level, closed))
        log.info("Assaigs fusionats: %d; seleccionats: %d; descartats: %s", len(trials), len(selected), discarded)

        results = evaluate(selected, store, settings, profile, opts, warnings)
        track_changes(results, store, run_id, failed)
        results.sort(key=lambda r: (-r.assessment.score, r.level))

        inici = store.first_run_day()
        stats = {"registres": len(records), "assaigs": len(results), "descartats": discarded,
                 "fonts": source_report, "inici_seguiment": inici,
                 "primera_setmana": inici == date.today().isoformat(),
                 "nous": sum(1 for r in results if is_new(r, inici)),
                 "canvis_estat": sum(1 for r in results if any(k == "canvi_estat" for k, _ in r.events)),
                 "modificats": sum(1 for r in results if any(k == "modificat" for k, _ in r.events)),
                 "avaluats_ia": sum(1 for r in results if r.facts.get("_method") == "ia")}
        gone = [e for e in store.events(run_id) if e["kind"] == "desaparegut"]

        export.write(results, settings, source_report, stats, warnings)
        if opts.send_mail:
            try:
                where = mailer.send(results, gone, settings, profile, env, stats, warnings,
                                    transport=opts.mail_transport)
                log.info("Correu: %s", where)
            except Exception as exc:
                log.exception("Error enviant el correu")
                warnings.append(f"Correu no enviat: {exc}")
        if do_push:
            try:
                log.info("Publicació: %s", publish.publish(settings))
            except publish.PublishError as exc:
                warnings.append(str(exc))
        ok = True
        return 0
    finally:
        store.finish_run(run_id, ok, stats, warnings)
        for w in warnings:
            log.warning(w)
        store.close()


def setup_logging(verbose: bool = False) -> None:
    config.ensure_dirs()
    stamp = datetime.now().strftime("%Y-%m-%d")
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(),
                  logging.FileHandler(config.STATE_DIR / "logs" / f"radar-{stamp}.log", encoding="utf-8")],
    )
