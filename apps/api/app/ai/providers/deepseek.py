import os
from urllib.parse import urlparse

import httpx

from ...graph.store import Case
from . import (
    ProviderDecision,
    ProviderError,
    build_system_instruction,
    build_user_message,
    parse_provider_payload,
)

DEFAULT_DEEPSEEK_MODEL = "deepseek-chat"
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"


class DeepSeekProvider:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_DEEPSEEK_MODEL,
        base_url: str = DEFAULT_DEEPSEEK_BASE_URL,
        transport: httpx.BaseTransport | None = None,
    ):
        self.api_key = api_key.strip()
        self.model = model.strip() or DEFAULT_DEEPSEEK_MODEL
        self.base_url = (base_url.strip() or DEFAULT_DEEPSEEK_BASE_URL).rstrip("/")
        self.is_deploy = urlparse(self.base_url).hostname == "api-cdn.deploy.com"
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    @classmethod
    def from_env(cls) -> "DeepSeekProvider | None":
        api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            return None
        model = os.getenv("DEEPSEEK_MODEL", DEFAULT_DEEPSEEK_MODEL).strip() or DEFAULT_DEEPSEEK_MODEL
        base_url = (
            os.getenv("DEEPSEEK_BASE_URL", DEFAULT_DEEPSEEK_BASE_URL).strip() or DEFAULT_DEEPSEEK_BASE_URL
        )
        return cls(api_key=api_key, model=model, base_url=base_url)

    def plan(self, case: Case, prompt: str, timeout_s: float) -> ProviderDecision:
        if not self.configured:
            raise ProviderError("DeepSeek provider is not configured")

        payload = {
            "temperature": 0,
            "messages": [
                {"role": "system", "content": build_system_instruction(case)},
                {"role": "user", "content": build_user_message(case, prompt)},
            ],
        }
        if self.is_deploy:
            payload["reasoning_effort"] = "none"
        return parse_provider_payload(self.complete_json(payload, timeout_s), case)

    def complete_json(self, payload: dict, timeout_s: float) -> str:
        url = f"{self.base_url}/chat/completions"
        payload = {**payload, "model": self.model}
        if not self.is_deploy:
            payload["response_format"] = {"type": "json_object"}
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            with httpx.Client(timeout=timeout_s, transport=self._transport) as client:
                response = client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderError(f"DeepSeek transport error: {type(exc).__name__}") from exc

        if response.status_code != 200:
            raise ProviderError(f"DeepSeek HTTP {response.status_code}")

        try:
            body = response.json()
            text = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Malformed DeepSeek response envelope") from exc

        if not isinstance(text, str) or not text.strip():
            raise ProviderError("Empty DeepSeek response text")

        return text
