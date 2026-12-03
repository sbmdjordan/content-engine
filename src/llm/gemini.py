"""Gemini client (free fallback). Raw requests, mirrors the trigger-finder pattern.

To use: set llm.provider: gemini and llm.study_model/make_model to gemini-* ids.
"""

import logging
import time

import requests

from .client import LLMClient

logger = logging.getLogger(__name__)

_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiClient(LLMClient):
    provider = "gemini"

    def __init__(self, api_key):
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not set in config/.env")
        self.key = api_key

    def generate(self, system, user, model, max_tokens=4000, temperature=0.7, json_mode=False):
        url = f"{_BASE}/{model}:generateContent?key={self.key}"
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"parts": [{"text": user}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"

        r = None
        for attempt in range(6):
            r = requests.post(url, json=body, timeout=120)
            if r.status_code in (429, 500, 503) and attempt < 5:
                time.sleep(5 * (attempt + 1))
                continue
            break
        r.raise_for_status()
        cand = r.json()["candidates"][0]
        return "".join(p.get("text", "") for p in cand["content"]["parts"])
