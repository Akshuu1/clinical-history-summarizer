# Clinical History Summarizer

Turns free-text clinical notes into a structured summary, and then **checks every
extracted claim against the note** instead of trusting the language model.

> Prototype for synthetic data only. Not a medical device and not medical advice.
> It has a single shared password and no user accounts or audit trail, so do not
> put real patient data in it.

## How it works

1. A language model (Gemini, OpenRouter, or a local Ollama model) extracts fields
   and cites a note line for each.
2. An **assertion classifier** (`app/ml/assertion.py`, softmax regression trained
   with numpy) decides whether a line says a thing is *present, absent, possible,
   historical* or about *family*.
3. The **claim verifier** (`app/ml/verifier.py`) combines that with word, synonym,
   number and frequency matching to mark each claim *supported*, *contradicted*
   or *unsupported*. AI reasoning (differentials, red flags) is labelled
   *inference* and never counted as verified.
4. Doctor instructions that are not written in the note are removed.
5. Deterministic rules add drug-safety and urgency hints.

So "severe chest pain" citing the line "No chest pain today" is flagged as
contradicted.

## Run it

```bash
make setup
cp .env.example .env    # set APP_PASSWORD, DATABASE_URL and a model provider
.venv/bin/alembic upgrade head
make run-all            # API on :8000, UI on :3000
```

To keep notes on your machine, set `LLM_PROVIDER=ollama` in `.env`.

## Sign in and CORS

Both interfaces ask for `APP_PASSWORD`. The API refuses all clinical requests
until it is set. Sign-ins last 8 hours, and five wrong passwords lock that address
out for 5 minutes. Set `AUTH_SECRET` to keep people signed in across restarts.

Only the origins in `ALLOWED_ORIGINS` (default `http://localhost:3000`) may call
the API from a browser. When deploying, set it to the frontend's address, build
the frontend with `NEXT_PUBLIC_API_URL`, and serve both over HTTPS.

## Measure it

```bash
.venv/bin/python scripts/benchmark.py --errors        # ML components, offline
.venv/bin/python -m unittest discover -s tests        # safety regressions
make test                                             # extraction, calls the model
```

The benchmark sentences are hand written, few, and by the same author as the
training templates. They catch regressions; they do not show clinical accuracy.

## Extraction accuracy

`scripts/benchmark_extraction.py` scores extraction on 20 labelled synthetic notes.
Replies from `gemma3:4b` on 14 of the 20 notes, collected with the earlier long
prompt and re-scored offline:

| Verified items | Recall | Precision | F1 |
|---|---|---|---|
| Before the fixes | 74% | 86% | 0.80 |
| After the fixes | 95% | 90% | 0.92 |

**The "after" row is optimistic**, because the fixes were written by looking at
those notes. Notes n15 to n20 were held back and run once with the current compact prompt
(`gemma3:4b`, about 19 seconds per note):

| Six unseen notes | Recall | Precision | F1 |
|---|---|---|---|
| All model output | 92% | 86% | 0.89 |
| Only verified items | 88% | 91% | 0.89 |

Two reply-format bugs found in that run (text or citations returned as lists)
were fixed before scoring; without those fixes verified recall was 71%. Six notes
is far too few to generalise from.

A rule-based pass also adds measurements and medicines that the model skips.

## Limitations

- The plain-language summary is free text from the model and is not checked.
- The model can leave facts out; verification cannot detect omissions.
- The classifier learns from generated sentences, so unusual phrasing can fool it.
- Paraphrases with no shared words are flagged for review unless the optional
  local judge is enabled.
- Drug tables are small. Drugs outside them are listed as unchecked.
- Extraction accuracy is measured only on a small synthetic set (below).
