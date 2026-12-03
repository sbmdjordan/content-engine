"""OpenAI (ChatGPT) client. Used for any stage configured with a GPT / o-series model
(e.g. ideate). Mirrors the AnthropicClient.generate interface so stages don't care which
provider they hit - the RouterClient picks by model id.
"""

import logging

from .client import LLMClient

logger = logging.getLogger(__name__)


class OpenAIClient(LLMClient):
    provider = "openai"

    def __init__(self, api_key):
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY not set in config/.env")
        from openai import OpenAI
        self.client = OpenAI(api_key=api_key)

    def generate(self, system, user, model, max_tokens=4000, temperature=0.7, json_mode=False):
        sys_prompt = system + ("\n\nRespond with only the JSON, no prose, no code fences." if json_mode else "")
        messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}]
        # current OpenAI models use max_completion_tokens (gpt-4o accepts it too)
        base = {"model": model, "messages": messages, "max_completion_tokens": max_tokens}
        try:
            resp = self.client.chat.completions.create(temperature=temperature, **base)
        except Exception as e:
            # some models only allow the default temperature; retry without it
            logger.warning(f"OpenAI retry without temperature: {e}")
            resp = self.client.chat.completions.create(**base)
        return resp.choices[0].message.content or ""
