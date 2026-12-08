"""Tests unitaris (sense xarxa ni IA). Executeu: .venv/bin/python -m unittest discover tests"""
import unittest
from datetime import date

from radar import config
from radar.extract import canonical_biomarker, heuristic_facts, normalize_facts
from radar.geo import Geo
from radar.merge import merge
from radar.models import (ACTIVE_NOT_RECRUITING, RECRUITING, SITE_CLOSED, SITE_OPEN, Site, SourceRecord, Trial)
from radar.privacy import scan_text
from radar.relevance import classify
from radar.scoring import assess, months_between
from radar.textutil import clean_html, ids_from_text, protocol_id

SETTINGS = config.load_settings()

# Perfil FICTICI per als tests (no és el perfil real)
PROFILE = {
    "diagnostic": {"histologia": "epitelioide"},
    "biomarcadors": {"coneguts": {"MTAP": "perdua"}},
    "tractaments_previs": {"immunoterapia_previa": False, "sistemics": [{"esquema": "carboplatí + gemcitabina"}],
                           "cirurgies": [{"data": "2026-02-10", "procediment": "resecció"}]},
    "estat_malaltia": {"situacio": "vigilancia", "malaltia_mesurable": "desconegut"},
    "antecedents_oncologics": [{"patologia": "adenocarcinoma de còlon", "data_tractament": "2024-11-20"}],
    "estat_general": {"ecog": 1, "analitica": {"fg_ckd_epi": 70}, "alergies": ["contrast"]},
}


def rec(source="ctgov", sid="NCT00000001", ids=None, title="A study in pleural mesothelioma", **kw):
    return SourceRecord(source=source, source_id=sid, url="u", title=title,
                        ids=ids if ids is not None else [f"NCT:{sid}"], **kw)


class TextTests(unittest.TestCase):
    def test_ids(self):
        found = ids_from_text("NCT04104776; EU CT 2023-508002-20-00; EudraCT 2020-004952-14")
        self.assertIn("NCT:NCT04104776", found)
        self.assertIn("EUCT:2023-508002-20-00", found)
        self.assertIn("EUDRACT:2020-004952-14", found)
        self.assertNotIn("EUDRACT:2023-508002-20", found)

    def test_protocol(self):
        self.assertEqual(protocol_id("CDZR123A02101"), "PROTO:CDZR123A02101")
        self.assertIsNone(protocol_id("123"))

    def test_site_key(self):
        from radar.textutil import site_key
        self.assertEqual(site_key("University Hospital Vall d'Hebron"), site_key("HOSPITAL UNIVERSITARI VALL D'HEBRON"))
        self.assertEqual(site_key("Catalan Institute of Oncology"), site_key("Institut Catala D´oncologia"))
        self.assertEqual(site_key("Hospital Clinic De Barcelona"), site_key("Hospital Clinic of Barcelona"))
        self.assertNotEqual(site_key("Hospital del Mar"), site_key("Hospital Clinic of Barcelona"))

    def test_clean_html(self):
        self.assertEqual(clean_html("Institut Catala D&amp;acute;oncologia<br/>x"), "Institut Catala D´oncologia\nx")


class DateTests(unittest.TestCase):
    def test_formats(self):
        from radar.textutil import parse_date
        self.assertEqual(parse_date("2026-07-27"), date(2026, 7, 27))
        self.assertEqual(parse_date("30/01/2026"), date(2026, 1, 30))
        self.assertEqual(parse_date("24-03-2023"), date(2023, 3, 24))
        self.assertEqual(parse_date("2026-07"), date(2026, 7, 1))
        self.assertIsNone(parse_date(""))
        self.assertIsNone(parse_date("31/02/2026"))


class GeoTests(unittest.TestCase):
    def setUp(self):
        self.geo = Geo(SETTINGS)

    def test_levels(self):
        self.assertEqual(self.geo.site_level(Site("H", "Girona", postcode="17007", country="Spain")), 1)
        self.assertEqual(self.geo.site_level(Site("H", "Barcelona", country="Spain")), 1)
        self.assertEqual(self.geo.site_level(Site("H", "Madrid", postcode="28046", country="Spain")), 2)
        self.assertEqual(self.geo.site_level(Site("H", "Milan", country="Italy")), 3)
        self.assertEqual(self.geo.site_level(Site("H", "Brno", country="Czech Republic")), 3)
        self.assertIsNone(self.geo.site_level(Site("H", "Boston", country="United States")))

    def test_closest_available(self):
        sites = [Site("A", "Barcelona", postcode="08035", country="Spain", status=SITE_CLOSED),
                 Site("B", "Madrid", postcode="28046", country="Spain", status=SITE_OPEN)]
        self.assertEqual(self.geo.trial_level(sites), (2, False))
        self.assertEqual(self.geo.trial_level(sites[:1]), (1, True))


class MergeTests(unittest.TestCase):
    def test_merge_by_shared_ids(self):
        a = rec("ctgov", "NCT04104776", ["NCT:NCT04104776", "EUCT:2023-508002-20-00"])
        b = rec("ctis", "2023-508002-20-00", ["EUCT:2023-508002-20-00", "PROTO:CDZR123A02101"])
        c = rec("reec", "2023-508002-20-00", ["EUCT:2023-508002-20-00"], status=RECRUITING)
        d = rec("ctgov", "NCT09999999", title="Something else entirely")
        trials = merge([a, b, c, d])
        self.assertEqual(len(trials), 2)
        big = next(t for t in trials if len(t.records) == 3)
        self.assertEqual(big.key, "NCT:NCT04104776")

    def test_merge_by_title(self):
        a = rec("ctgov", "NCT1", ["NCT:NCT00000011"], title="Phase II study of drug X in mesothelioma")
        b = rec("ctis", "2024-5", ["EUCT:2024-512345-11-00"], title="Phase II Study of Drug X in Mesothelioma.")
        self.assertEqual(len(merge([a, b])), 1)

    def test_stable_key_from_alias(self):
        a = rec("ctis", "2024-512345-11-00", ["EUCT:2024-512345-11-00", "NCT:NCT00000022"])
        t = merge([a], {"EUCT:2024-512345-11-00": "EUCT:2024-512345-11-00"})[0]
        self.assertEqual(t.key, "EUCT:2024-512345-11-00")

    def test_discordant_newest_registry_wins(self):
        old_open = rec("ctis", "x", [], status=RECRUITING, last_update="30/01/2026")
        new_closed = rec("ctgov", "y", [], status=ACTIVE_NOT_RECRUITING, last_update="2026-07-27")
        self.assertEqual(Trial("k", [old_open, new_closed]).status, ACTIVE_NOT_RECRUITING)
        new_open = rec("ctgov", "y", [], status=RECRUITING, last_update="2026-09-08")
        old_closed = rec("ctis", "x", [], status=ACTIVE_NOT_RECRUITING, last_update="12/08/2026")
        self.assertEqual(Trial("k", [new_open, old_closed]).status, RECRUITING)

    def test_discordant(self):
        t = Trial("k", [rec(status=RECRUITING), rec("reec", "x", [], status=ACTIVE_NOT_RECRUITING)])
        self.assertTrue(t.discordant)
        self.assertEqual(t.status, RECRUITING)


class RelevanceTests(unittest.TestCase):
    def test_classes(self):
        self.assertEqual(classify(Trial("k", [rec()]), SETTINGS)[0], "especific")
        basket = rec(title="Drug Y in advanced solid tumors", arms=["Cohort 3: pleural mesothelioma"])
        self.assertEqual(classify(Trial("k", [basket]), SETTINGS)[0], "basket")
        diana = rec(title="PRMT5 inhibitor in MTAP-deleted solid tumors")
        self.assertEqual(classify(Trial("k", [diana]), SETTINGS)[0], "diana")
        perit = rec(title="HIPEC in peritoneal mesothelioma")
        self.assertIsNone(classify(Trial("k", [perit]), SETTINGS)[0])
        other = rec(title="Pancreatic cancer screening", eligibility="Exclusion: CDKN2A carriers")
        self.assertIsNone(classify(Trial("k", [other]), SETTINGS)[0])


class ExtractTests(unittest.TestCase):
    def test_heuristics(self):
        t = Trial("k", [rec(eligibility=(
            "Inclusion Criteria:\n- Relapsed or refractory pleural mesothelioma with documented BAP1 loss\n"
            "- Measurable disease per mRECIST\n- ECOG 0-1\n- Creatinine clearance >= 50 mL/min\n"
            "Exclusion Criteria:\n- Prior anti-PD-1 therapy\n"
            "- Another malignancy within 3 years, except those treated with curative intent"))])
        f = heuristic_facts(t)
        self.assertTrue(f["requereix_recaiguda_o_progressio"])
        self.assertTrue(f["requereix_malaltia_mesurable"])
        self.assertIn("BAP1", f["biomarcadors_requerits"])
        self.assertTrue(f["exclou_immunoterapia_previa"])
        self.assertTrue(f["exclou_neoplasia_previa"])
        self.assertEqual(f["finestra_neoplasia_previa_anys"], 3)
        self.assertTrue(f["permet_neoplasia_previa_curada"])
        self.assertEqual(f["aclariment_creatinina_minim"], 50)
        self.assertEqual(f["ecog_maxim"], 1)

    def test_normalize(self):
        f = normalize_facts({"context": "bogus", "biomarcadors_requerits": ["mesothelin expression", "BAP-1 loss"],
                             "ecog_maxim": "1", "requereix_malaltia_mesurable": "true"})
        self.assertEqual(f["context"], "altres")
        self.assertEqual(f["biomarcadors_requerits"], ["BAP1", "MESOTELINA"])
        self.assertEqual(f["ecog_maxim"], 1)
        self.assertTrue(f["requereix_malaltia_mesurable"])
        self.assertEqual(canonical_biomarker("KRAS G12C mutation"), "KRAS G12C")
        self.assertEqual(canonical_biomarker("MUTACIONS EN GENS HRR (GERMINALS O SOMÀT"), "HRR")
        self.assertEqual(canonical_biomarker("LOSS OF EXPRESSION CONFIRMED BY IHC"), "")
        self.assertEqual(canonical_biomarker("SMARCB1 loss"), "SMARCB1 LOSS")
        self.assertEqual(canonical_biomarker("EGFR mutation"), "EGFR MUTATION")


class ScoringTests(unittest.TestCase):
    def base_facts(self, **kw):
        f = normalize_facts({})
        f.update(kw)
        return f

    def test_never_discard_prior_cancer_and_pending_biomarker(self):
        t = Trial("k", [rec(status=RECRUITING)])
        f = self.base_facts(exclou_neoplasia_previa=True, finestra_neoplasia_previa_anys=3.0,
                            biomarcadors_requerits=["BAP1"])
        a = assess(t, "especific", 1, False, f, PROFILE, SETTINGS, today=date(2026, 12, 8))
        self.assertTrue(any(x.startswith("⚠️ Revisar antecedent d'adenocarcinoma amb l'oncòleg") for x in a.alerts))
        self.assertTrue(any("20/11/2027" in x for x in a.alerts))
        self.assertIn("🧬 Requereix biomarcador pendent de testar: BAP1", a.alerts)
        self.assertGreater(a.score, 0)

    def test_bap1_match_and_relapse(self):
        t = Trial("k", [rec(status=RECRUITING)])
        f = self.base_facts(biomarcadors_requerits=["MTAP"], requereix_recaiguda_o_progressio=True)
        a = assess(t, "basket", 1, False, f, PROFILE, SETTINGS)
        self.assertIn("✅ Biomarcador conegut coincideix: MTAP (perdua)", a.alerts)
        self.assertEqual(a.verdict, "Candidat si es confirma una recaiguda")

    def test_surgery_in_protocol_is_perioperative(self):
        t = Trial("k", [rec(status=RECRUITING, title="Dendritic cell therapy combined with surgery in mesothelioma")])
        a = assess(t, "especific", 3, False, self.base_facts(context="segona_linia_o_posterior"), PROFILE, SETTINGS)
        self.assertIn("Perioperatori", [x["text"] for x in a.tags])
        self.assertEqual(a.verdict, "Poc probable amb el perfil actual")
        t2 = Trial("k", [rec(status=RECRUITING, title="Atezolizumab versus placebo after pleurectomy/decortication")])
        a2 = assess(t2, "especific", 3, False, self.base_facts(context="manteniment"), PROFILE, SETTINGS)
        self.assertNotIn("Perioperatori", [x["text"] for x in a2.tags])

    def test_blockers(self):
        t = Trial("k", [rec(status=RECRUITING)])
        f = self.base_facts(histologia="no_epitelioide")
        a = assess(t, "especific", 1, False, f, PROFILE, SETTINGS)
        self.assertEqual(a.verdict, "Poc probable amb el perfil actual")

    def test_public_tags_have_no_patient_data(self):
        t = Trial("k", [rec(status=RECRUITING)])
        f = self.base_facts(exclou_neoplasia_previa=True, biomarcadors_requerits=["MTAP", "BAP1"])
        a = assess(t, "especific", 1, False, f, PROFILE, SETTINGS)
        text = " ".join(x["text"] for x in a.tags).lower()
        for word in ("adenocarcinoma", "pendent", "perdua", "pèrdua", "pacient", "vigilància"):
            self.assertNotIn(word, text)

    def test_public_export_does_not_depend_on_profile(self):
        from types import SimpleNamespace
        from radar.export import public_trial
        t = Trial("k", [rec(status=RECRUITING, title="Drug Z combined with surgery in mesothelioma")])
        f = self.base_facts(biomarcadors_requerits=["MTAP", "BAP1"], histologia="epitelioide",
                            requereix_recaiguda_o_progressio=True, requereix_sense_tractament_previ=True,
                            exclou_neoplasia_previa=True, finestra_neoplasia_previa_anys=5.0,
                            exclou_alergia_contrast=True)
        geo = Geo(SETTINGS)

        def public(profile):
            res = SimpleNamespace(trial=t, relevance="especific", level=1, only_closed_sites=False, facts=f,
                                  assessment=assess(t, "especific", 1, False, f, profile, SETTINGS),
                                  first_seen="", last_changed="", events=[])
            return public_trial(res, SETTINGS, geo)
        self.assertEqual(public(PROFILE), public({}))
        other = dict(PROFILE, diagnostic={"histologia": "sarcomatoide"}, biomarcadors={"coneguts": {"BAP1": "perdua"}})
        self.assertEqual(public(PROFILE), public(other))

    def test_months(self):
        self.assertEqual(months_between(date(2024, 11, 20), date(2026, 12, 8)), 24)

    def test_alerts_follow_the_profile(self):
        t = Trial("k", [rec(status=RECRUITING)])
        f = self.base_facts(context="primera_linia", requereix_sense_tractament_previ=True, requereix_plati_previ=True)
        a = assess(t, "especific", 1, False, f, PROFILE, SETTINGS)
        self.assertTrue(any("carboplatí + gemcitabina" in x for x in a.alerts))
        self.assertIn("✅ Requereix platí previ: ja l'ha rebut", a.alerts)
        naive = dict(PROFILE, tractaments_previs={})
        b = assess(t, "especific", 1, False, f, naive, SETTINGS)
        self.assertGreater(b.score, a.score)
        self.assertIn("⚠️ Requereix platí previ: no consta al perfil", b.alerts)
        other = dict(PROFILE, antecedents_oncologics=[{"patologia": "carcinoma de mama", "data_tractament": "2020-01-01"}])
        c = assess(t, "especific", 1, False, self.base_facts(exclou_neoplasia_previa=True), other, SETTINGS)
        self.assertTrue(any(x.startswith("⚠️ Revisar antecedent de carcinoma amb l'oncòleg") for x in c.alerts))


class NoveltyTests(unittest.TestCase):
    def test_first_day_is_baseline(self):
        from types import SimpleNamespace
        from radar.pipeline import is_new
        self.assertFalse(is_new(SimpleNamespace(first_seen="2026-12-08T12:30:00+00:00"), "2026-12-08"))
        self.assertTrue(is_new(SimpleNamespace(first_seen="2026-12-15T07:31:00+00:00"), "2026-12-08"))
        self.assertFalse(is_new(SimpleNamespace(first_seen=""), "2026-12-08"))


class PrivacyTests(unittest.TestCase):
    def test_directories_are_scanned(self):
        from radar.privacy import scan_paths
        hits = scan_paths([config.ROOT / "tests"], ["test_directories_are_scanned"])
        self.assertTrue(any(path.endswith("test_core.py") for path, _ in hits))

    def test_patterns(self):
        # construïts en temps d'execució perquè el fitxer no contingui cap patró literal
        self.assertTrue(scan_text("codi " + "ABCD" + "0123456789", []))
        self.assertTrue(scan_text("dni " + "1234" + "5678Z", []))
        self.assertTrue(scan_text("hola Fulanito", ["fulanito"]))
        self.assertFalse(scan_text('{"id": "NCT:NCT04104776", "euct": "2023-508002-20-00"}', ["fulanito"]))


if __name__ == "__main__":
    unittest.main()
