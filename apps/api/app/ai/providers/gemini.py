import os

import httpx

from ...graph.store import Case
from . import (
    ProviderDecision,
    ProviderError,
    build_system_instruction,
    build_user_message,
    parse_provider_payload,
    scoped_account_list,
)

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash-lite"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiProvider:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_GEMINI_MODEL,
        transport: httpx.BaseTransport | None = None,
    ):
        self.api_key = api_key.strip()
        self.model = model.strip() or DEFAULT_GEMINI_MODEL
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    @classmethod
    def from_env(cls) -> "GeminiProvider | None":
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            return None
        model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
        return cls(api_key=api_key, model=model)

    def _response_schema(self, case: Case) -> dict:
        return {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "enum": ["plan", "clarify"]},
                "intent": {
                    "type": "STRING",
                    "enum": ["trace_flow", "shared_device", "cycle", "case_summary"],
                },
                "root_account_id": {
                    "type": "STRING",
                    "enum": scoped_account_list(case),
                },
                "window_hours": {
                    "type": "INTEGER",
                    "description": "Allowed values: 1, 6, 24, or 72.",
                },
                "max_hops": {
                    "type": "INTEGER",
                    "description": "Allowed values: 1, 2, or 3.",
                },
                "include_shared_devices": {"type": "BOOLEAN"},
                "clarify_message": {"type": "STRING"},
            },
            "required": ["action"],
        }

    def plan(self, case: Case, prompt: str, timeout_s: float) -> ProviderDecision:
        if not self.configured:
            raise ProviderError("Gemini provider is not configured")

        url = f"{GEMINI_API_BASE}/{self.model}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": build_system_instruction(case)}]},
            "contents": [{"role": "user", "parts": [{"text": build_user_message(case, prompt)}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": self._response_schema(case),
            },
        }
        headers = {
            "x-goog-api-key": self.api_key,
            "Content-Type": "application/json",
        }

        try:
            with httpx.Client(timeout=timeout_s, transport=self._transport) as client:
                response = client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderError(f"Gemini transport error: {type(exc).__name__}") from exc

        if response.status_code != 200:
            raise ProviderError(f"Gemini HTTP {response.status_code}")

        try:
            body = response.json()
            text = body["candidates"][0]["content"]["parts"][0]["text"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Malformed Gemini response envelope") from exc

        if not isinstance(text, str) or not text.strip():
            raise ProviderError("Empty Gemini response text")

        return parse_provider_payload(text, case)
