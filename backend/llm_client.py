"""
Эмбеддинги — только BotHub (OpenAI-совместимый /embeddings).
Чат — OpenRouter, при наличии BOTHUB_API_KEY с чередованием fallback на BotHub.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)

MAX_REQUEST_RETRIES = 10
MAX_429_RETRIES = 3
RETRY_DELAY_SEC = 0
RETRYABLE_EXCEPTIONS = (requests.exceptions.ConnectionError, ConnectionResetError)
MAX_EMBEDDING_RETRIES = 10
EMBEDDING_RETRY_DELAY_SEC = 2


def _extract_text_content(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, list):
        parts: List[str] = []
        for block in raw:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                parts.append((block.get("text") or block.get("content") or "").strip())
        return " ".join(p for p in parts if p).strip()
    return ""


def _llm_label(base_url: str) -> str:
    u = (base_url or "").lower()
    if "openrouter.ai" in u:
        return "OpenRouter"
    if "bothub.chat" in u:
        return "BotHub"
    return "LLM"


def _headers_openai_compat(api_key: str, base_url: str) -> Dict[str, str]:
    h = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if "openrouter.ai" in (base_url or "").lower():
        h["HTTP-Referer"] = "https://github.com"
        h["X-Title"] = "Sunrise FAQ RAG"
    return h


@dataclass
class LlmSettings:
    openrouter_api_key: str
    openrouter_base_url: str
    openrouter_chat_model: str
    temperature: float
    top_p: float
    max_tokens: int
    request_timeout: int
    bothub_api_key: str
    bothub_base_url: str
    bothub_chat_model: str
    bothub_embedding_model: str


def load_llm_settings() -> LlmSettings:
    or_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    if not or_key:
        raise RuntimeError(
            "OPENROUTER_API_KEY не задан. Укажите ключ OpenRouter в .env "
            "(см. https://openrouter.ai/)."
        )
    bh_key = (os.getenv("BOTHUB_API_KEY") or "").strip()
    if not bh_key:
        raise RuntimeError(
            "BOTHUB_API_KEY не задан. Эмбеддинги RAG считаются только через BotHub; "
            "укажите ключ в .env (https://bothub.chat/)."
        )
    return LlmSettings(
        openrouter_api_key=or_key,
        openrouter_base_url=(os.getenv("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1").rstrip("/"),
        openrouter_chat_model=(os.getenv("OPENROUTER_CHAT_MODEL") or "openai/gpt-4o-mini").strip(),
        temperature=float(os.getenv("TEMPERATURE", "0.2")),
        top_p=float(os.getenv("TOP_P", "1.0")),
        max_tokens=int(os.getenv("MAX_TOKENS", "1200")),
        request_timeout=int(os.getenv("REQUEST_TIMEOUT", "60")),
        bothub_api_key=bh_key,
        bothub_base_url=(os.getenv("BOTHUB_BASE_URL") or "https://bothub.chat/api/v2/openai/v1").rstrip("/"),
        bothub_chat_model=(os.getenv("BOTHUB_CHAT_MODEL") or "gemini-3-flash-preview").strip(),
        bothub_embedding_model=(os.getenv("BOTHUB_EMBEDDING_MODEL") or "text-embedding-3-small").strip(),
    )


def _post_bothub_embeddings_batch(
    endpoint: str,
    headers: Dict[str, str],
    model: str,
    batch: List[str],
    timeout: int,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    payload = {
        "model": model,
        "input": batch,
        "encoding_format": "float",
    }
    try:
        r = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
        data = r.json() if r.text else {}
        if r.status_code != 200:
            return None, f"HTTP {r.status_code}: {data}"
        err = data.get("error") or {}
        if err:
            return None, str(err.get("message", err))
        if "data" not in data:
            return None, f"нет 'data' в ответе: {data}"
        return data, None
    except RETRYABLE_EXCEPTIONS as e:
        return None, str(e)
    except Exception as e:
        return None, str(e)


def create_embeddings(settings: LlmSettings, texts: List[str]) -> List[List[float]]:
    """Только BotHub /embeddings, батчи до 100 строк, повторы при сбоях."""
    out: List[List[float]] = []
    ep = f"{settings.bothub_base_url}/embeddings"
    headers = _headers_openai_compat(settings.bothub_api_key, settings.bothub_base_url)
    model = settings.bothub_embedding_model

    batch_size = 100
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        last_err: Optional[str] = None
        for attempt in range(1, MAX_EMBEDDING_RETRIES + 1):
            data, err = _post_bothub_embeddings_batch(ep, headers, model, batch, settings.request_timeout)
            if not err and data:
                out.extend([item["embedding"] for item in data["data"]])
                break
            last_err = err or "unknown"
            logger.warning(
                "BotHub embeddings (%s/%s): %s",
                attempt,
                MAX_EMBEDDING_RETRIES,
                last_err,
            )
            if attempt < MAX_EMBEDDING_RETRIES:
                time.sleep(EMBEDDING_RETRY_DELAY_SEC)
        else:
            raise RuntimeError(
                f"BotHub: не удалось получить эмбеддинги для батча после {MAX_EMBEDDING_RETRIES} попыток: {last_err}"
            )

    return out


def _do_single_chat_post(
    endpoint: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    timeout: int,
    provider_name: str,
) -> Optional[requests.Response]:
    try:
        r = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
    except RETRYABLE_EXCEPTIONS as e:
        logger.warning("%s: ошибка соединения: %s", provider_name, e)
        return None
    if r.status_code == 429:
        logger.warning("%s: 429 Too Many Requests", provider_name)
        return None
    if 500 <= r.status_code < 600:
        logger.warning("%s: HTTP %s", provider_name, r.status_code)
        return None
    if r.status_code == 200:
        try:
            data = r.json()
            if isinstance(data, dict) and data.get("error"):
                err_msg = str((data.get("error") or {}).get("message", ""))
                if "Provider returned error" in err_msg or "No successful provider" in err_msg:
                    logger.warning("%s: ошибка провайдера: %s", provider_name, err_msg[:200])
                    return None
        except (ValueError, TypeError, KeyError):
            pass
    if r.status_code != 200:
        logger.warning("%s: HTTP %s", provider_name, r.status_code)
        return None
    return r


def chat_completions(
    settings: LlmSettings,
    messages: List[Dict[str, str]],
) -> str:
    payload_base = {
        "messages": messages,
        "temperature": settings.temperature,
        "top_p": settings.top_p,
        "max_tokens": settings.max_tokens,
    }
    or_endpoint = f"{settings.openrouter_base_url}/chat/completions"
    or_headers = _headers_openai_compat(settings.openrouter_api_key, settings.openrouter_base_url)
    has_bothub = bool(settings.bothub_api_key)
    both_endpoint = f"{settings.bothub_base_url}/chat/completions" if has_bothub else None
    both_headers = (
        _headers_openai_compat(settings.bothub_api_key, settings.bothub_base_url)
        if has_bothub
        else None
    )

    if not has_bothub:
        attempt_429 = 0
        for attempt in range(1, MAX_REQUEST_RETRIES + 1):
            payload = {**payload_base, "model": settings.openrouter_chat_model}
            label = _llm_label(settings.openrouter_base_url)
            try:
                logger.info("%s chat, попытка %s/%s", label, attempt, MAX_REQUEST_RETRIES)
                r = requests.post(
                    or_endpoint,
                    headers=or_headers,
                    json=payload,
                    timeout=settings.request_timeout,
                )
                if r.status_code == 429:
                    attempt_429 += 1
                    if attempt_429 <= MAX_429_RETRIES:
                        if RETRY_DELAY_SEC:
                            time.sleep(RETRY_DELAY_SEC)
                        continue
                    raise RuntimeError("Слишком много запросов (429). Попробуйте позже.")
                if 500 <= r.status_code < 600 and attempt < MAX_REQUEST_RETRIES:
                    if RETRY_DELAY_SEC:
                        time.sleep(RETRY_DELAY_SEC)
                    continue
                if r.status_code != 200:
                    raise RuntimeError(f"{label} HTTP {r.status_code}: {(r.text or '')[:500]}")
                data = r.json()
                if data.get("error"):
                    em = str((data.get("error") or {}).get("message", ""))
                    if "Provider returned error" in em and attempt < MAX_REQUEST_RETRIES:
                        if RETRY_DELAY_SEC:
                            time.sleep(RETRY_DELAY_SEC)
                        continue
                    raise RuntimeError(em or "ошибка API")
                raw = data["choices"][0]["message"].get("content")
                text = _extract_text_content(raw)
                if not text:
                    raise RuntimeError("Модель вернула пустой ответ.")
                return text
            except RETRYABLE_EXCEPTIONS as e:
                if attempt < MAX_REQUEST_RETRIES:
                    logger.warning("Соединение (%s/%s): %s", attempt, MAX_REQUEST_RETRIES, e)
                    if RETRY_DELAY_SEC:
                        time.sleep(RETRY_DELAY_SEC)
                    continue
                raise RuntimeError(f"Ошибка соединения с {label}: {e}") from e
        raise RuntimeError("Не удалось получить ответ от модели.")

    for attempt in range(MAX_REQUEST_RETRIES):
        use_or = attempt % 2 == 0
        if use_or:
            provider_name = _llm_label(settings.openrouter_base_url)
            endpoint = or_endpoint
            headers = or_headers
            model = settings.openrouter_chat_model
        else:
            provider_name = "BotHub"
            endpoint = both_endpoint
            headers = both_headers
            model = settings.bothub_chat_model
        payload = {**payload_base, "model": model}
        logger.info("%s chat (модель %s), попытка %s/%s", provider_name, model, attempt + 1, MAX_REQUEST_RETRIES)
        r = _do_single_chat_post(endpoint, headers, payload, settings.request_timeout, provider_name)
        if r is not None:
            data = r.json()
            if data.get("error"):
                raise RuntimeError(str((data.get("error") or {}).get("message", data.get("error"))))
            raw = data["choices"][0]["message"].get("content")
            text = _extract_text_content(raw)
            if text:
                return text
            logger.warning("%s: пустой content, следующая попытка", provider_name)
        if attempt < MAX_REQUEST_RETRIES - 1 and RETRY_DELAY_SEC:
            time.sleep(RETRY_DELAY_SEC)

    raise RuntimeError("Не удалось получить ответ ни от OpenRouter, ни от BotHub.")
