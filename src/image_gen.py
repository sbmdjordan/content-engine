"""Higgsfield Soul text-to-image client - the thumbnail VISUAL layer.

Verified against platform.higgsfield.ai 2026-06-27 (auth, endpoint, params, polling all
confirmed; only blocked on account credits). Uses curl_cffi with Chrome TLS impersonation
because the API sits behind Cloudflare, which resets plain `requests` POSTs (JA3 fingerprint).

Flow: POST /v1/text2image/soul {params:{prompt, width_and_height}} -> job-set id ->
poll GET /v1/job-sets/{id} until a job is 'completed' -> results.raw.url.
"""

import logging
import time

logger = logging.getLogger(__name__)

BASE = "https://platform.higgsfield.ai"
_TERMINAL = ("completed", "failed", "nsfw", "canceled")


class HiggsfieldClient:
    def __init__(self, cfg):
        self.key = cfg.env("HF_API_KEY")
        self.secret = cfg.env("HF_API_SECRET")
        self.enabled = bool(self.key and self.secret)
        img = cfg.get("images", default={}) or {}
        self.size = img.get("width_and_height", "2048x1152")   # 16:9
        self.poll_interval = img.get("poll_interval", 2.5)
        self.max_poll = img.get("max_poll_seconds", 150)
        self.style_id = img.get("soul_style_id") or None
        self._session = None

    def _sess(self):
        if self._session is None:
            from curl_cffi import requests as creq
            self._session = creq.Session(impersonate="chrome", timeout=60, headers={
                "hf-api-key": self.key, "hf-secret": self.secret,
                "Content-Type": "application/json", "Accept": "application/json",
            })
        return self._session

    def _retry(self, fn, tries=4):
        for a in range(tries):
            try:
                return fn()
            except Exception as e:
                logger.warning(f"Higgsfield network retry {a + 1}: {type(e).__name__}")
                time.sleep(2.5)
        return None

    def generate(self, prompt):
        """Return an image URL for the prompt, or None (disabled / no credits / failure).
        Errors are logged and swallowed so thumbnails fall back to the gradient draft."""
        if not self.enabled:
            return None
        s = self._sess()
        params = {"prompt": prompt, "width_and_height": self.size}
        if self.style_id:
            params["style_id"] = self.style_id

        r = self._retry(lambda: s.post(f"{BASE}/v1/text2image/soul", json={"params": params}))
        if not r:
            logger.error("Higgsfield submit failed (network)")
            return None
        if r.status_code >= 400:
            logger.error(f"Higgsfield submit {r.status_code}: {r.text[:200]}")
            return None
        jid = (r.json() or {}).get("id")
        if not jid:
            return None

        start = time.time()
        while time.time() - start < self.max_poll:
            time.sleep(self.poll_interval)
            pr = self._retry(lambda: s.get(f"{BASE}/v1/job-sets/{jid}"))
            if not pr or pr.status_code >= 400:
                continue
            for j in (pr.json().get("jobs") or []):
                st = j.get("status")
                if st == "completed":
                    return ((j.get("results") or {}).get("raw") or {}).get("url")
                if st in _TERMINAL:
                    logger.error(f"Higgsfield job ended: {st}")
                    return None
        logger.error("Higgsfield poll timed out")
        return None

    def fetch_image(self, url):
        """Download a generated image's bytes (same impersonated session)."""
        r = self._retry(lambda: self._sess().get(url))
        return r.content if (r and r.status_code < 400) else None
