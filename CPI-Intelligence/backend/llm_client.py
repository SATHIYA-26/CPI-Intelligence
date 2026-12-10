"""Local Ollama client wrapper for Qwen3 4B with strict timeouts and safe availability checks."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

import httpx

from backend.config import get_settings

logger = logging.getLogger("cpi_intelligence.llm")


def check_ollama_status(base_url: str | None = None, model: str | None = None) -> dict[str, Any]:
    """Check whether Ollama is reachable and whether the configured model is pulled."""
    settings = get_settings()
    url = (base_url or settings.ollama_base_url).rstrip("/")
    target_model = model or settings.ollama_model
    try:
        resp = httpx.get(f"{url}/api/tags", timeout=2.0)
        resp.raise_for_status()
        models = [m.get("name", "") for m in resp.json().get("models", [])]
        model_available = any(target_model in name for name in models)
        return {
            "available": True,
            "model": target_model,
            "model_available": model_available,
            "installed_models": models,
        }
    except Exception as exc:
        return {
            "available": False,
            "model": target_model,
            "model_available": False,
            "error": type(exc).__name__,
        }


class OllamaQwenClient:
    """Bounded, schema-aware HTTP client for local Qwen3 4B via Ollama."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: int | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_model
        self.timeout_seconds = timeout_seconds or settings.llm_timeout_seconds

    def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any] | None = None,
    ) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        """Call Ollama /api/chat and parse JSON output; returns (payload, error)."""
        payload: dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "options": {"temperature": 0.0},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "format": json_schema if json_schema is not None else "json",
        }
        try:
            resp = httpx.post(
                f"{self.base_url}/api/chat",
                json=payload,
                timeout=float(self.timeout_seconds),
            )
            resp.raise_for_status()
            content = resp.json().get("message", {}).get("content", "")
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                return None, "Model returned non-object JSON."
            return parsed, None
        except httpx.TimeoutException:
            logger.warning("Ollama request timed out after %ss.", self.timeout_seconds)
            return None, "ModelTimeout"
        except json.JSONDecodeError:
            logger.warning("Ollama returned invalid JSON.")
            return None, "InvalidJSON"
        except Exception as exc:
            logger.warning("Ollama unavailable (%s).", type(exc).__name__)
            return None, type(exc).__name__
