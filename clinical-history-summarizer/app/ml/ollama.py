"""Minimal client for a local Ollama server (LLM_PROVIDER=ollama)."""
from __future__ import annotations

import os
from typing import Optional

import requests


class OllamaError(RuntimeError):
    pass


def is_selected() -> bool:
    return os.environ.get("LLM_PROVIDER", "").lower() == "ollama"


def model_name() -> str:
    return os.environ.get("OLLAMA_MODEL", "gemma3:4b")


def generate(prompt: str, max_tokens: int, images: Optional[list[str]] = None, json_mode: bool = True) -> str:
    url = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    body = {
        "model": model_name(),
        "prompt": prompt,
        "stream": False,
        # Sized for the compact prompt; a smaller window uses less memory.
        "options": {"temperature": 0, "num_ctx": int(os.environ.get("OLLAMA_NUM_CTX", "4096")),
                    "num_predict": min(max_tokens, 2000)},
        "keep_alive": "1m",  # free the model's memory soon after the last call
    }
    if images:
        body["images"] = images
    # The two-stage section prompt expects an array, which JSON mode would block.
    if json_mode and "JSON array" not in prompt and "JSON object" in prompt:
        body["format"] = "json"
    try:
        response = requests.post(f"{url}/api/generate", json=body, timeout=600)
        response.raise_for_status()
        text = response.json().get("response", "").strip()
    except (requests.RequestException, ValueError) as exc:
        raise OllamaError(f"Local model call failed at {url}. Is `ollama serve` running? ({exc})") from exc
    if not text:
        raise OllamaError("The local model returned an empty response.")
    return text
