"""Regression tests for wrong-output bugs. Run: python -m unittest discover -s tests"""
import os
import unittest
from unittest import mock

from app.ml.verifier import verify_claim
from app.models.summary import ClinicalSummary, SourceReference
from app.services import extractor
from app.services.clinical_decision_support import run_clinical_decision_support
from app.services.drug_intelligence import analyse_drug_safety
from app.services.fhir_exporter import export_summary_to_fhir_r4
from app.services.medical_normalizer import normalize_frequency, normalize_lab_name
from app.services.prescription_parser import _detect_patient_id
from app.services.validator import validate_source_references


def ref(line, text):
    return SourceReference(document_id="notes", line_number=line, quoted_text=text)


def drugs(names, allergies=(), conditions=()):
    return analyse_drug_safety(
        [{"drug": n} for n in names], [{"allergen": a} for a in allergies], list(conditions)
    )


def urgency(text):
    return run_clinical_decision_support(text, [], [], [], [], [], [], []).urgency.level


class Verification(unittest.TestCase):
    NOTE = "Pt well\nHb 9.1\nNo chest pain today\nWarfarin 5 mg was stopped last year"

    def check(self, **fields):
        return validate_source_references(ClinicalSummary(patient_id="x", **fields), self.NOTE)

    def test_denied_symptom_is_never_verified(self):
        s = self.check(symptoms=["severe chest pain"])
        self.assertIn("symptoms[0]", s.unverified_fields)

    def test_real_quote_does_not_prove_an_unrelated_claim(self):
        s = self.check(chief_complaint="Metastatic cancer", chief_complaint_source=ref(2, "Hb 9.1"))
        self.assertEqual(s.verification["chief_complaint"]["status"], "unsupported")

    def test_quote_padded_with_invented_text_is_rejected(self):
        s = self.check(allergies=[{"allergen": "latex", "source": ref(1, "Pt well, latex allergy")}])
        self.assertIn("allergies[0]", s.unverified_fields)

    def test_citations_stay_on_their_own_items(self):
        s = self.check(
            symptoms=["vertigo", "Hb 9.1", "rash"],
            symptoms_sources=[ref(1, "zzz"), ref(2, "Hb 9.1"), ref(3, "qqq")],
        )
        self.assertEqual(len(s.symptoms_sources), 3)
        self.assertIsNone(s.symptoms_sources[0])
        self.assertEqual(s.symptoms_sources[1].line_number, 2)
        self.assertEqual(s.unverified_fields, ["symptoms[0]", "symptoms[2]"])

    def test_stopped_medicine_is_contradicted(self):
        s = self.check(current_medications=[{"drug": "Warfarin", "dose": "5 mg"}])
        self.assertEqual(s.verification["current_medications[0]"]["status"], "contradicted")

    def test_wrong_frequency_is_not_verified(self):
        s = validate_source_references(
            ClinicalSummary(patient_id="x", current_medications=[
                {"drug": "Metformin", "frequency": "once daily", "source": ref(1, "Metformin bd")}]),
            "Metformin bd",
        )
        self.assertIn("current_medications[0]", s.unverified_fields)

    def test_judge_cannot_overturn_a_denial(self):
        verdict = verify_claim("chest pain", "No chest pain", judge=lambda c, l: True)
        self.assertEqual(verdict.status, "contradicted")

    def test_invented_units_and_ranges_are_removed(self):
        s = self.check(
            recent_labs=[{"test_name": "Hb", "value": "9.1", "unit": "g/L", "reference_range": "13.5-17.5"}],
            clinical_findings=[{"finding": "low Hb", "value": "9.1"}],
        )
        self.assertEqual((s.recent_labs[0].unit, s.recent_labs[0].reference_range), (None, None))
        self.assertEqual(s.verification["clinical_findings[0]"]["status"], "inference")

    def test_invented_doctor_instructions_are_removed(self):
        s = validate_source_references(
            ClinicalSummary(patient_id="x", doctor_recommendations=[
                "Investigate iron deficiency", "Repeat CBC in 2 weeks", "Take aspirin"]),
            "Ferritin 6\nRepeat CBC in 2 weeks.\nDo not take aspirin.",
        )
        self.assertEqual(s.doctor_recommendations, ["Repeat CBC in 2 weeks"])
        self.assertEqual(len(s.unverified_fields), 2)

    def test_plain_present_wording_is_not_read_as_denied_or_doubted(self):
        for claim, line in [("constipation", "Feels cold often. Constipation present."),
                            ("pus cells 30", "Urine routine: pus cells 30"),
                            ("osteoarthritis", "Diagnosis: osteoarthritis of both knees.")]:
            with self.subTest(claim=claim):
                self.assertEqual(verify_claim(claim, line).status, "supported")

    def test_rule_pass_adds_skipped_facts_but_not_allergies_or_thresholds(self):
        note = "Takes ibuprofen daily.\nBP 100/60\nAllergic to amoxicillin.\nAdmit if SpO2 below 88%."
        with mock.patch.object(extractor, "_call_llm", return_value=('{"symptoms": []}', "fake")):
            s, _ = extractor.extract_summary_with_sources(note, "PT-1")
        self.assertEqual([m.drug for m in s.current_medications], ["ibuprofen"])
        self.assertEqual([(l.test_name, l.value) for l in s.recent_labs], [("BP", "100/60")])

    def test_null_citation_does_not_lose_the_note(self):
        reply = '{"symptoms": ["cough"], "symptoms_sources": [{"line_number": null, "quoted_text": null}]}'
        with mock.patch.object(extractor, "_call_llm", return_value=(reply, "fake")):
            s, _ = extractor.extract_summary_with_sources("Dry cough for a week", "PT-1")
        self.assertEqual(s.verification["symptoms[0]"]["status"], "supported")

    def test_citation_wrapped_in_a_list_is_read(self):
        reply = ('{"chief_complaint": "cough", "chief_complaint_source": '
                 '[{"line_number": 1, "quoted_text": "Dry cough"}]}')
        with mock.patch.object(extractor, "_call_llm", return_value=(reply, "fake")):
            s, _ = extractor.extract_summary_with_sources("Dry cough", "PT-1")
        self.assertEqual(s.chief_complaint_source.line_number, 1)

    def test_text_returned_as_a_list_is_joined(self):
        reply = '{"clinical_impression": ["One.", "Two."]}'
        with mock.patch.object(extractor, "_call_llm", return_value=(reply, "fake")):
            s, _ = extractor.extract_summary_with_sources("Dry cough", "PT-1")
        self.assertEqual(s.clinical_impression, "One. Two.")

    def test_model_cannot_rename_the_patient(self):
        with mock.patch.object(extractor, "_call_llm", return_value=('{"patient_id":"other"}', "fake")):
            summary, _ = extractor.extract_summary_agentic("Pt well today", "PT-1")
        self.assertEqual(summary.patient_id, "PT-1")


class Rules(unittest.TestCase):
    def test_allergy_conflicts(self):
        for drug, allergy in [("Amoxicillin", "Penicillins"), ("Penicillin V", "Penicillin"), ("Ibuprofen", "NSAIDs")]:
            with self.subTest(drug=drug):
                self.assertFalse(drugs([drug], [allergy]).is_safe_profile)

    def test_brand_names_interact(self):
        self.assertTrue(drugs(["Brufen", "Warfarin"]).drug_interactions)

    def test_unknown_drug_is_reported_unchecked(self):
        self.assertEqual(drugs(["Zyxomab"]).unchecked_drugs, ["Zyxomab"])

    def test_denied_condition_is_not_a_contraindication(self):
        self.assertFalse(drugs(["Metformin"], conditions=["No renal disease"]).contraindications)
        self.assertFalse(drugs(["Metformin"], conditions=["adrenal insufficiency"]).contraindications)

    def test_urgency_ignores_denials_and_word_fragments(self):
        for text in ["Patient denies chest pain", "No history of stroke", "initial visit",
                     "substantial weight gain", "sober today", "high fibre diet"]:
            with self.subTest(text=text):
                self.assertLess(urgency(text), 3)
        self.assertGreaterEqual(urgency("Crushing chest pain since 1 hour"), 4)

    def test_frequency_and_lab_names(self):
        self.assertEqual(normalize_frequency("3 times daily"), "Three times daily")
        self.assertEqual(normalize_frequency("once a week"), "Once weekly")
        self.assertEqual(normalize_frequency("twice daily as needed"), "Twice daily, as needed")
        self.assertEqual(normalize_lab_name("Vitamin K"), "Vitamin K")
        self.assertEqual(normalize_lab_name("Troponin T"), "Troponin-T")

    def test_patient_id_is_not_guessed(self):
        self.assertIsNone(_detect_patient_id("Patient Name: Asha Rao"))
        self.assertIsNone(_detect_patient_id("Paracetamol 500mg"))
        self.assertEqual(_detect_patient_id("MRN: AB123"), "AB123")

    def test_fhir_discontinued_medicine_is_stopped(self):
        summary = ClinicalSummary(patient_id="PT_1", current_medications=[{"drug": "Warfarin", "status": "Discontinued"}])
        patient, med = (e["resource"] for e in export_summary_to_fhir_r4(summary)["entry"])
        self.assertEqual((patient["id"], med["status"]), ("PT-1", "stopped"))


if __name__ == "__main__":
    unittest.main()
