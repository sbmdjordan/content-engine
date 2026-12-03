"""LLM provider abstraction. Stages call `generate(...)`; the factory picks the
provider from config. Keeps Anthropic (active) and Gemini (free fallback) interchangeable.
"""

import json
import logging

logger = logging.getLogger(__name__)


class LLMClient:
    provider = "base"

    def generate(self, system, user, model, max_tokens=4000, temperature=0.7, json_mode=False):
        raise NotImplementedError


class RouterClient(LLMClient):
    """Routes each call to a provider by MODEL ID: gpt-* / o-series -> OpenAI, otherwise the
    configured default (anthropic / gemini). So you can run ideate on ChatGPT while study,
    research, make, vision stay on Claude - just by setting that stage's model. Sub-clients
    are lazy, so you only need a key for the providers you actually use."""

    def __init__(self, cfg):
        self.cfg = cfg
        self._default = cfg.get("llm", "provider", default="anthropic")
        self._clients = {}

    def _provider_for(self, model):
        m = (model or "").lower()
        if m.startswith(("gpt", "o1", "o3", "o4", "chatgpt")):
            return "openai"
        return self._default

    def _client(self, provider):
        if provider in self._clients:
            return self._clients[provider]
        if provider == "openai":
            from .openai_client import OpenAIClient
            c = OpenAIClient(self.cfg.env("OPENAI_API_KEY"))
        elif provider == "gemini":
            from .gemini import GeminiClient
            c = GeminiClient(self.cfg.env("GEMINI_API_KEY"))
        else:
            from .anthropic import AnthropicClient
            c = AnthropicClient(self.cfg.env("ANTHROPIC_API_KEY"))
        self._clients[provider] = c
        return c

    def generate(self, system, user, model, **kw):
        return self._client(self._provider_for(model)).generate(system, user, model=model, **kw)

    def generate_vision(self, system, user, images, model, **kw):
        return self._client(self._provider_for(model)).generate_vision(system, user, images, model=model, **kw)


def make_client(cfg):
    return RouterClient(cfg)


def extract_json(text):
    """Pull the first JSON value (object OR array) out of a model response, tolerating
    code fences. Ideate returns a bare array; Study/Make/research return objects."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        stripped = text.lstrip()
        if stripped[:4].lower() == "json":
            text = stripped[4:]
    obj_i, arr_i = text.find("{"), text.find("[")
    # pick whichever bracket appears first (an array of objects starts with '[')
    if arr_i != -1 and (obj_i == -1 or arr_i < obj_i):
        j = text.rfind("]")
        if j > arr_i:
            return json.loads(text[arr_i:j + 1])
    if obj_i != -1:
        j = text.rfind("}")
        if j > obj_i:
            return json.loads(text[obj_i:j + 1])
    raise ValueError("no JSON value in response")
