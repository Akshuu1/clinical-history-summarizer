import os
from dotenv import load_dotenv
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse

from app.auth import require_auth, router as auth_router
from app.routes.extract import router as extract_router

load_dotenv()

app = FastAPI(
    title="Clinical History Summarizer",
    description="AI-powered structured extraction from clinical notes.",
    version="0.1.0",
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

app.include_router(auth_router)
# Every clinical endpoint needs a signed-in user.
app.include_router(extract_router, dependencies=[Depends(require_auth)])

@app.get("/health")
def health():
    return {"status": "ok"}

# Mount the modern frontend static files at the root
# Ensure the public directory exists
os.makedirs("public", exist_ok=True)
app.mount("/", StaticFiles(directory="public", html=True), name="public")
