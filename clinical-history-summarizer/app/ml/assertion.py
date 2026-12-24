"""
Clinical assertion-status classifier.

Given a sentence and a term inside it, predicts how the note asserts that term:
  present | absent | possible | historical | family

"No chest pain" and "chest pain" share every keyword, so keyword matching
cannot tell them apart. This softmax regression model (numpy only) learns the
cue words around the term. It trains on generated sentences at first use
(about a second, fixed seed) and is scored on hand-written sentences in
data/benchmarks/ by scripts/benchmark.py.
"""
from __future__ import annotations

import random
import re
from functools import lru_cache

import numpy as np

LABELS = ("present", "absent", "possible", "historical", "family")

_TERMS = (
    "fever|cough|chest pain|dizziness|headache|nausea|vomiting|fatigue|rash|wheeze|"
    "swelling|back pain|asthma|diabetes|hypertension|anaemia|tuberculosis|jaundice|"
    "stroke|migraine|metformin|aspirin|warfarin|insulin|paracetamol|penicillin|"
    "palpitations|weight loss|shortness of breath|abdominal pain|seizure|thyroid disease"
).split("|")

_TEMPLATES = {
    "present": [
        "{t}", "has {t}", "having {t}", "complains of {t}", "reports {t} since 2 days",
        "presents with {t}", "{t} for 3 weeks", "known case of {t}", "on {t}",
        "takes {t} daily", "currently taking {t}", "using {t} at night", "started {t}",
        "{t} noted on examination", "worsening {t}", "increasing {t} over months",
        "allergic to {t}", "{t} with {o}", "no {o} but has {t}", "denies {o} but reports {t}",
        "{t}, not improving", "{t} not relieved by medication", "he says he has {t}",
        "she mentions {t}", "on examination there is {t}", "diagnosed with {t} this visit",
        "suffers from {t}", "{t} for 5 years on treatment", "without treatment {o} persists, also {t}",
        "{t} present", "{t}: 30", "{t} 6 times", "urine routine: {t} 30", "{t}: 12 today",
        "diagnosis: {t}", "diagnosis of {t}", "diagnosed {t}", "x-ray: {t}", "scan shows {t}",
        "allergy: {t}", "allergy: {t} (wheezing)", 
         "{o}. {t} present",
        "admits to {t}", "exam reveals {t}", "not sleeping due to {t}", "{t} twice today",
    ],
    "absent": [
        "no {t}", "denies {t}", "denied any {t}", "without {t}", "without any {t}",
        "negative for {t}", "{t}: no", "{t}: nil", "{t}: absent", "{t} absent",
        "no {o} or {t}", "no {o}, {t} or {o2}", "no {o}, {o2} or {t}", "no known {t}",
        "no evidence of {t}", "no signs of {t}", "no history suggestive of {t}",
        "does not have {t}", "has not had {t}", "never had {t}", "{t} ruled out",
        "{t} was excluded", "{t} not present", "{t} not seen", "{t} not detected",
        "{t} test negative", "not on {t}", "is not taking {t}", "no complaints of {t}",
        "neither {o} nor {t}", "nil {t}", "free of {t}",
    ],
    "possible": [
        "possible {t}", "possibly {t}", "probable {t}", "likely {t}", "? {t}", "{t}?",
        "query {t}", "suspected {t}", "{t} suspected", "suspicion of {t}", "rule out {t}",
        "r/o {t}", "to exclude {t}", "cannot rule out {t}", "cannot exclude {t}",
        "may be {t}", "may have {t}", "might be {t}", "could be {t}", "suggestive of {t}",
        "consider {t}", "differential includes {t}", "differential: {t}", "evaluate for {t}",
        "{t} to be confirmed", "features concerning for {t}", "impression: possible {t}",
    ],
    "historical": [
        "history of {t}", "past history of {t}", "h/o {t}", "previous {t}",
        "previously had {t}", "had {t} 3 years ago", "{t} in childhood", "{t} in 2018",
        "{t} last year, resolved", "{t} resolved", "{t} stopped", "stopped {t}",
        "stopped taking {t} last month", "{t} was stopped", "{t} discontinued",
        "discontinued {t}", "previously on {t}", "used to take {t}", "used to have {t}",
        "earlier episode of {t}", "old {t}, treated", "{t} treated in the past",
        "prior {t}", "was on {t} until recently", "{t} done in 2012", "{t} two years back",
    ],
    "family": [
        "family history of {t}", "mother has {t}", "father has {t}", "brother has {t}",
        "sister has {t}", "her mother had {t}", "his father died of {t}",
        "{t} in mother", "{t} in father", "{t} in maternal uncle", "{t} in grandfather",
        "grandmother had {t}", "parents have {t}", "sibling with {t}",
        "son was diagnosed with {t}", "daughter suffers from {t}", "{t} runs in the family",
        "aunt has {t}", "fh of {t}",
    ],
}

_PREFIX = ["", "", "", "patient ", "pt ", "today ", "also ", "on review, ", "she ", "he "]
_SUFFIX = ["", "", ".", " .", " at present", " as per patient", " for now"]
# A cue on the far side of one of these words does not apply to the term.
_SCOPE_BREAK = re.compile(r"\b(?:but|however|although|though|except)\b|[;.]\s")


def _tokens(text: str) -> list[str]:
    return re.findall(r"r/o|h/o|[a-z]+|\d+|[?:,]", text.lower())


def _features(sentence: str, term: str) -> list[str]:
    text = sentence.lower()
    start = text.find(term.lower())
    if start < 0:
        left, right = text, ""
    else:
        left, right = text[:start], text[start + len(term):]
    left = _SCOPE_BREAK.split(left)[-1]
    right = _SCOPE_BREAK.split(right)[0]

    lt, rt = _tokens(left), _tokens(right)
    feats = ["bias"]
    for side, toks, near in (("L", lt, lt[-3:]), ("R", rt, rt[:3])):
        feats += [f"{side}={w}" for w in toks]
        feats += [f"{side}near={w}" for w in near]
        feats += [f"{side}2={a}_{b}" for a, b in zip(toks, toks[1:])]
    if not lt:
        feats.append("L=<start>")
    if not rt:
        feats.append("R=<end>")
    return feats


def _training_set(per_template: int = 14, seed: int = 7):
    rng = random.Random(seed)
    for label, templates in _TEMPLATES.items():
        for template in templates:
            for _ in range(per_template):
                t, o, o2 = rng.sample(_TERMS, 3)
                body = template.format(t=t, o=o, o2=o2)
                yield rng.choice(_PREFIX) + body + rng.choice(_SUFFIX), t, label


class AssertionClassifier:
    def __init__(self, epochs: int = 300, lr: float = 0.5, l2: float = 1e-3):
        rows = list(_training_set())
        feats = [_features(s, t) for s, t, _ in rows]
        self.vocab = {f: i for i, f in enumerate(sorted({f for fs in feats for f in fs}))}
        x = np.stack([self._vector(fs) for fs in feats])
        y = np.eye(len(LABELS))[[LABELS.index(lbl) for *_, lbl in rows]]
        # Weight classes equally, however many sentences each one has.
        weight = (y / y.sum(axis=0)).sum(axis=1, keepdims=True) / len(LABELS)
        self.w = np.zeros((x.shape[1], len(LABELS)))
        for _ in range(epochs):
            grad = x.T @ ((self._softmax(x @ self.w) - y) * weight) + l2 * self.w
            self.w -= lr * grad

    def _vector(self, feats: list[str]) -> np.ndarray:
        v = np.zeros(len(self.vocab))
        for f in feats:
            if f in self.vocab:
                v[self.vocab[f]] = 1.0
        return v

    @staticmethod
    def _softmax(z: np.ndarray) -> np.ndarray:
        z = z - z.max(axis=-1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=-1, keepdims=True)

    def predict(self, sentence: str, term: str) -> tuple[str, float]:
        p = self._softmax(self._vector(_features(sentence, term)) @ self.w)
        i = int(p.argmax())
        return LABELS[i], float(p[i])


@lru_cache(maxsize=1)
def get_classifier() -> AssertionClassifier:
    return AssertionClassifier()


def assertion_status(sentence: str, term: str) -> tuple[str, float]:
    return get_classifier().predict(sentence, term)
