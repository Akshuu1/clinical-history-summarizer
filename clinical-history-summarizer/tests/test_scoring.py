"""The benchmark is only useful if the scorer is right."""
import json
import unittest
from pathlib import Path

from app.ml.scoring import matches, score_note, totals

GOLD = Path(__file__).resolve().parent.parent / "data" / "benchmarks" / "extraction_gold.jsonl"


class Scoring(unittest.TestCase):
    def test_wording_is_lenient_and_numbers_are_strict(self):
        self.assertTrue(matches("symptoms", "breathlessness", "shortness of breath on climbing"))
        self.assertTrue(matches("measurements", ["hemoglobin", "8.9"], "Hemoglobin (Hb) 8.9"))
        self.assertFalse(matches("measurements", ["hemoglobin", "8.9"], "Hb 9.8"))
        self.assertFalse(matches("measurements", ["ferritin", "6"], "Full Blood Count 6"))
        self.assertFalse(matches("medications", {"drug": "metformin", "dose": "500"}, {"drug": "Metformin", "dose": "850 mg"}))

    def test_one_item_can_cover_two_labels(self):
        row = score_note({"negatives": ["fever", "cough"]}, {"negatives": ["No fever or cough"]})["negatives"]
        self.assertEqual((row["found"], row["correct"]), (2, 1))

    def test_missed_and_invented_facts_are_counted(self):
        notes = [score_note({"plan": ["review in 2 weeks"]}, {"plan": ["investigate iron deficiency"]})]
        self.assertEqual((totals(notes)["all"]["missed"], totals(notes)["all"]["wrong"]), (1, 1))

    def test_labels_score_perfectly_against_their_own_note_text(self):
        for line in GOLD.read_text().splitlines():
            case = json.loads(line)
            gold = case["gold"]
            perfect = {k: v for k, v in gold.items() if k not in ("medications", "measurements")}
            perfect["medications"] = gold["medications"]
            perfect["measurements"] = [f"{name} {value}" for name, value in gold["measurements"]]
            result = totals([score_note(gold, perfect)])["all"]
            with self.subTest(case=case["id"]):
                self.assertEqual((result["missed"], result["wrong"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
