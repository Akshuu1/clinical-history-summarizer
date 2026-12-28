import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.auth import require_auth, router as auth_router
from app.db.database import engine
from app.routes.extract import router as extract_router

load_dotenv()

PRODUCTION = os.environ.get("APP_ENV") == "production" or bool(os.environ.get("VERCEL"))
MAX_BODY_BYTES = 6 * 1024 * 1024

app = FastAPI(
    title="Clinical History Summarizer",
    description="AI-powered structured extraction from clinical notes.",
    version="1.0.0",
    docs_url=None if PRODUCTION else "/docs",
    redoc_url=None,
    openapi_url=None if PRODUCTION else "/openapi.json",
)

# Only these web origins may call the API from a browser (comma separated).
ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.environ.get(
        "ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
    if origin.strip() and origin.strip() != "*"
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)



@app.middleware("http")
async def limits_and_headers(request, call_next):
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_BODY_BYTES:
        return JSONResponse({"detail": "Request is too large."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if PRODUCTION:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    # Clinical data must never be cached.
    if request.url.path.startswith(("/extract", "/summary", "/upload", "/auth")):
        response.headers["Cache-Control"] = "no-store"
    return response


app.include_router(auth_router)
# Every clinical endpoint needs a signed-in user.
app.include_router(extract_router, dependencies=[Depends(require_auth)])

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    """Healthy only if the database answers."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return {"status": "ready"}

# The built web app, present in deployments. Mounted last so API routes win.
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
