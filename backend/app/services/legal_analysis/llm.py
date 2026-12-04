"""Configurable JSON-only LLM transport for analysis agents."""

import logging
from collections.abc import Mapping
from typing import Protocol, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings

logger = logging.getLogger(__name__)
ModelT = TypeVar("ModelT", bound=BaseModel)


class LLMConfigurationError(RuntimeError):
    """No supported provider credentials are configured."""


class LLMProviderError(RuntimeError):
    """The configured provider could not complete a request."""


class LLMOutputError(RuntimeError):
    """Provider output did not match the requested structured schema."""


class JsonLLM(Protocol):
    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_payload: Mapping[str, object],
    ) -> str:
        """Return the model's JSON response text."""


class ConfiguredJsonLLM:
    """Calls the selected provider without logging prompts, keys, or responses."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_payload: Mapping[str, object],
    ) -> str:
        if self._settings.llm_provider == "openai":
            return await self._generate_openai(system_prompt, user_payload)
        if self._settings.llm_provider == "gemini":
            return await self._generate_gemini(system_prompt, user_payload)
        raise LLMConfigurationError(
            "Configure LLM_PROVIDER and its provider API key to run legal analysis."
        )

    async def _generate_openai(
        self,
        system_prompt: str,
        user_payload: Mapping[str, object],
    ) -> str:
        key = self._settings.openai_api_key
        if key is None or not key.get_secret_value():
            raise LLMConfigurationError("The configured OpenAI API key is missing.")
        request_payload: dict[str, object] = {
            "model": self._settings.openai_model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": _serialize_payload(user_payload),
                },
            ],
        }
        try:
            async with httpx.AsyncClient(
                timeout=self._settings.llm_timeout_seconds
            ) as client:
                response = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key.get_secret_value()}"},
                    json=request_payload,
                )
                response.raise_for_status()
            body = _mapping(response.json())
            choices = body.get("choices")
            if not isinstance(choices, list) or not choices:
                raise LLMProviderError("The OpenAI response contained no choices.")
            message = _mapping(_mapping(choices[0]).get("message"))
            content = message.get("content")
            if not isinstance(content, str):
                raise LLMProviderError("The OpenAI response contained no JSON text.")
            return content
        except httpx.HTTPStatusError as error:
            logger.warning(
                "OpenAI request failed with HTTP status %s",
                error.response.status_code,
            )
            raise LLMProviderError("The configured LLM provider request failed.") from error
        except (httpx.RequestError, ValueError, TypeError, KeyError, IndexError) as error:
            logger.exception("Could not read the OpenAI response")
            raise LLMProviderError("The configured LLM provider request failed.") from error

    async def _generate_gemini(
        self,
        system_prompt: str,
        user_payload: Mapping[str, object],
    ) -> str:
        key = self._settings.gemini_api_key
        if key is None or not key.get_secret_value():
            raise LLMConfigurationError("The configured Gemini API key is missing.")
        endpoint = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{quote(self._settings.gemini_model, safe='')}:generateContent"
        )
        request_payload: dict[str, object] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": _serialize_payload(user_payload)}],
                }
            ],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
            },
        }
        try:
            async with httpx.AsyncClient(
                timeout=self._settings.llm_timeout_seconds
            ) as client:
                response = await client.post(
                    endpoint,
                    headers={"x-goog-api-key": key.get_secret_value()},
                    json=request_payload,
                )
                response.raise_for_status()
            body = _mapping(response.json())
            candidates = body.get("candidates")
            if not isinstance(candidates, list) or not candidates:
                raise LLMProviderError("The Gemini response contained no candidates.")
            content = _mapping(_mapping(candidates[0]).get("content"))
            parts = content.get("parts")
            if not isinstance(parts, list) or not parts:
                raise LLMProviderError("The Gemini response contained no JSON text.")
            text = _mapping(parts[0]).get("text")
            if not isinstance(text, str):
                raise LLMProviderError("The Gemini response contained no JSON text.")
            return text
        except httpx.HTTPStatusError as error:
            logger.warning(
                "Gemini request failed with HTTP status %s",
                error.response.status_code,
            )
            raise LLMProviderError("The configured LLM provider request failed.") from error
        except (httpx.RequestError, ValueError, TypeError, KeyError, IndexError) as error:
            logger.exception("Could not read the Gemini response")
            raise LLMProviderError("The configured LLM provider request failed.") from error


def parse_model_json(response_text: str, schema: type[ModelT]) -> ModelT:
    """Parse strict JSON returned by an agent and fail explicitly on invalid output."""
    content = response_text.strip()
    if content.startswith("```") and content.endswith("```"):
        content = content[3:-3].strip()
        if content.startswith("json"):
            content = content[4:].strip()
    try:
        return schema.model_validate_json(content)
    except ValidationError as error:
        raise LLMOutputError(
            f"The model output did not match {schema.__name__}."
        ) from error


def _serialize_payload(payload: Mapping[str, object]) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False, default=str)


def _mapping(value: object) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise LLMProviderError("The configured LLM provider returned an invalid response.")
    return value
