# Clinical History Summarizer

[![CI](https://github.com/Akshuu1/clinical-history-summarizer/actions/workflows/ci.yml/badge.svg)](https://github.com/Akshuu1/clinical-history-summarizer/actions/workflows/ci.yml)

**LLMs make things up. This checks each claim against the source note before
showing it.** It turns a free-text clinical note into a structured summary, marks
every item as supported, contradicted, unsupported or AI inference, and measures
how often it is wrong.

> A prototype for synthetic data. It is not a medical device, gives no medical
> advice and must not be used with real patient data. See [Limits](#limits).

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Akshuu1/clinical-history-summarizer)

## What it does

| Step | How |
|---|---|
| Extract | An LLM (OpenRouter, Gemini or a local Ollama model) returns fields and a cited line for each. |
| Read the context | A small classifier, trained with numpy, decides whether a line says something is present, absent, possible, past or about a relative. |
| Verify | Words, synonyms, numbers, frequency and context must match. "Severe chest pain" citing "No chest pain" is contradicted. |
| Fill gaps | Rules add measurements and medicines the model skipped. |
| Summarise | The plain-language summary is assembled from verified items. No model writes it. |
| Check safety | Rules flag some drug allergies, interactions and urgent signs. |
| Export | FHIR R4 bundle, JSON or print. |

## Results

`gemma3:4b` running locally, on six synthetic notes held back from development:

| | Recall | Precision | F1 |
|---|---|---|---|
| All model output | 92% | 86% | 0.89 |
| Only verified items | 88% | 91% | 0.89 |

Verification trades a little recall for fewer wrong facts. Read these numbers with
care: six notes is very few, the labels were written by the project's author, and
two reply-parsing bugs found during that run were fixed before scoring (without the
fixes verified recall was 71%). The default cloud models have not been benchmarked.

## Architecture

```
Browser (Next.js)  ──▶  FastAPI  ──▶  LLM provider
                          │  verify ─ classify ─ rules
                          ▼
                       PostgreSQL
```

In production one Docker image serves both the web app and the API from one
address. A Streamlit interface is also included for local use.

```
clinical-history-summarizer/
  app/ml/          classifier, verifier, scoring
  app/services/    extraction, validation, safety rules, FHIR
  app/routes/      HTTP API        app/auth.py   login
  frontend/        Next.js app     tests/        unit and API tests
  data/benchmarks/ labelled data   scripts/      benchmarks
```

## Deploy

### Vercel

1. Import the repository and set **Root Directory** to `clinical-history-summarizer`.
2. Add a Postgres database (for example Neon, from the Vercel Marketplace), which
   sets `DATABASE_URL`.
3. Add `APP_PASSWORD` and `OPENROUTER_API_KEY`, then deploy.

Uploads are limited to 4.5 MB there, and the wrong-password lockout is counted per
server instance, so use a long password.

### Render

The repository includes a Render Blueprint ([render.yaml](render.yaml)).

1. Press **Deploy to Render** above and sign in.
2. Enter `APP_PASSWORD` (long and unique) and `OPENROUTER_API_KEY`
   ([openrouter.ai/keys](https://openrouter.ai/keys)).
3. Apply. Tables are created on start, and `/ready` reports when the database answers.

Render's free web service sleeps when idle, and its free database expires after
30 days. Any Docker host works too: build `clinical-history-summarizer/` and set
`DATABASE_URL` and `APP_PASSWORD`.

## Run locally

Needs Python 3.12+, Node 20+ and PostgreSQL.

```bash
cd clinical-history-summarizer
make setup
cp .env.example .env     # set APP_PASSWORD, DATABASE_URL and a model provider
.venv/bin/alembic upgrade head
make run-all             # API on :8000, web app on :3000
```

To keep notes on your own machine, set `LLM_PROVIDER=ollama`. Nothing falls back
to a cloud model in that mode.

## Configuration

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL address. Required. |
| `APP_PASSWORD` | Sign-in password. All clinical requests are refused without it. |
| `AUTH_SECRET` | Signs tokens. Without it, a restart signs everyone out. |
| `OPENROUTER_API_KEY` / `GEMINI_API_KEY` | Cloud model access. |
| `LLM_MODEL` | Override the model. |
| `LLM_PROVIDER`, `OLLAMA_MODEL` | Use a local model. |
| `ALLOWED_ORIGINS` | Other web addresses allowed to call the API. |
| `APP_ENV=production` | Hides API docs and enables HSTS. Set by the Docker image. |
| `TRUST_PROXY=1` | Read the client address from a hosting proxy. |

## API

All routes except health and login need `Authorization: Bearer <token>`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/login` | Exchange the password for an 8-hour token |
| POST | `/extract` | Extract, verify and store a summary |
| POST | `/upload-prescription` | Read text from a PDF, image or text file (5 MB) |
| GET | `/summary/{patient_id}` | Latest stored summary |
| GET | `/summary/{patient_id}/fhir` | The same as a FHIR R4 bundle |
| GET | `/health`, `/ready` | Liveness, database readiness |

## Test and measure

From `clinical-history-summarizer/`:

```bash
.venv/bin/python -m unittest discover -s tests          # safety, login and API
.venv/bin/python scripts/benchmark.py --errors          # classifier and verifier
.venv/bin/python scripts/benchmark_extraction.py        # score saved model replies
.venv/bin/python scripts/benchmark_extraction.py --run  # also call the model
```

CI runs the tests, both dependency audits, the frontend build, and starts the
Docker image against PostgreSQL.

## Limits

This is not ready for clinical use. Before it could be:

- **Evidence:** accuracy measured on many real, de-identified notes labelled by clinicians.
- **Access:** individual accounts, roles and an audit trail. Today there is one shared password.
- **Privacy:** consent, encryption of stored notes, retention and deletion, and compliance
  with laws such as India's DPDP Act or HIPAA. Cloud model providers receive the note,
  and free models may keep what they are sent.
- **Clinical safety:** the drug tables and urgency rules are small and unvalidated.
- **Regulation:** decision support may be regulated as a medical device.

Verification also cannot tell that the model left something out.
