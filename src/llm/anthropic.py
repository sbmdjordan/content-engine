"""Claude (Anthropic) client. Active provider for Study + Make."""

import logging

from anthropic import Anthropic

from .client import LLMClient

logger = logging.getLogger(__name__)


class AnthropicClient(LLMClient):
    provider = "anthropic"

    def __init__(self, api_key):
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set in config/.env")
        self.client = Anthropic(api_key=api_key)

    def generate(self, system, user, model, max_tokens=4000, temperature=0.7, json_mode=False):
        # Note: newer models (sonnet-4-6, opus-4-8) reject assistant-message prefill,
        # so we rely on the prompt instructing JSON + extract_json() to parse it.
        sys_prompt = system
        if json_mode:
            sys_prompt = system + "\n\nRespond with only the JSON object, no prose, no code fences."

        resp = self.client.messages.create(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=sys_prompt,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(
            getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text"
        )

    def generate_vision(self, system, user, images, model, max_tokens=2000, temperature=0.3, json_mode=True):
        """Vision call. `images` = list of (media_type, base64_data) tuples.
        Used to curate + analyse winning thumbnails."""
        sys_prompt = system
        if json_mode:
            sys_prompt = system + "\n\nRespond with only the JSON object, no prose, no code fences."

        content = []
        for i, (media_type, data) in enumerate(images, 1):
            content.append({"type": "text", "text": f"Image {i}:"})
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": media_type, "data": data}})
        content.append({"type": "text", "text": user})

        resp = self.client.messages.create(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=sys_prompt,
            messages=[{"role": "user", "content": content}],
        )
        return "".join(
            getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text"
        )
