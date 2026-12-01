"""
AI provider abstraction with pluggable backends (Gemini / OpenAI / mock),
automatic fallback, timeout handling, token estimation and cost tracking.
"""
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class AIResponse:
    """Normalized result of an LLM call."""

    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    data: Optional[dict[str, Any]] = None
    error: str = ""
    cost_usd: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.error


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token). Used for cost tracking."""
    return max(1, len(text) // 4)


def compute_cost(input_tokens: int, output_tokens: int) -> float:
    """Compute USD cost from configured per-1k-token rates."""
    s = get_settings()
    return round(
        input_tokens / 1000 * s.AI_COST_PER_1K_INPUT_TOKENS
        + output_tokens / 1000 * s.AI_COST_PER_1K_OUTPUT_TOKENS,
        6,
    )


def extract_json_block(text: str) -> Optional[dict[str, Any]]:
    """Try to parse a JSON object/array out of an LLM response."""
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        pass
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text or "")
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass
    match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", text or "")
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass
    return None


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #
class BaseProvider:
    """Interface every AI backend must implement."""

    name = "base"

    def generate(self, system_prompt: str, user_content: str) -> AIResponse:
        raise NotImplementedError


class GeminiProvider(BaseProvider):
    """Google Gemini REST provider (multimodal-capable via inline_data later)."""

    name = "gemini"
    ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def generate(self, system_prompt: str, user_content: str) -> AIResponse:
        s = get_settings()
        url = self.ENDPOINT.format(model=s.AI_MODEL_NAME)
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"parts": [{"text": user_content}]}],
            "generationConfig": {
                "temperature": s.AI_TEMPERATURE,
                "maxOutputTokens": s.AI_MAX_TOKENS,
            },
        }
        start = time.monotonic()
        resp = httpx.post(
            url,
            params={"key": s.AI_API_KEY},
            json=body,
            timeout=s.AI_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        payload = resp.json()
        text = "".join(
            part.get("text", "")
            for part in payload["candidates"][0]["content"]["parts"]
        )
        usage = payload.get("usageMetadata", {})
        return AIResponse(
            text=text,
            provider=self.name,
            model=s.AI_MODEL_NAME,
            input_tokens=usage.get("promptTokenCount", estimate_tokens(user_content)),
            output_tokens=usage.get("candidatesTokenCount", estimate_tokens(text)),
            latency_ms=int((time.monotonic() - start) * 1000),
        )


class OpenAIProvider(BaseProvider):
    """OpenAI-compatible chat-completions provider."""

    name = "openai"
    ENDPOINT = "https://api.openai.com/v1/chat/completions"

    def generate(self, system_prompt: str, user_content: str) -> AIResponse:
        s = get_settings()
        body = {
            "model": s.AI_MODEL_NAME,
            "temperature": s.AI_TEMPERATURE,
            "max_tokens": s.AI_MAX_TOKENS,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        start = time.monotonic()
        resp = httpx.post(
            self.ENDPOINT,
            headers={"Authorization": f"Bearer {s.AI_API_KEY}"},
            json=body,
            timeout=s.AI_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        payload = resp.json()
        text = payload["choices"][0]["message"]["content"]
        usage = payload.get("usage", {})
        return AIResponse(
            text=text,
            provider=self.name,
            model=s.AI_MODEL_NAME,
            input_tokens=usage.get("prompt_tokens", estimate_tokens(user_content)),
            output_tokens=usage.get("completion_tokens", estimate_tokens(text)),
            latency_ms=int((time.monotonic() - start) * 1000),
        )


class MockProvider(BaseProvider):
    """
    Deterministic offline provider used for development, tests and as the
    universal fallback when remote APIs fail. It performs lightweight local
    text analysis so the platform stays fully functional without an API key.
    """

    name = "mock"

    def generate(self, system_prompt: str, user_content: str) -> AIResponse:
        start = time.monotonic()
        data = self._analyze(system_prompt, user_content)
        text = json.dumps(data, ensure_ascii=False)
        elapsed = int((time.monotonic() - start) * 1000)
        return AIResponse(
            text=text,
            provider=self.name,
            model="offline-heuristic-v1",
            input_tokens=estimate_tokens(user_content),
            output_tokens=estimate_tokens(text),
            latency_ms=elapsed,
            data=data,
        )

    # ----- heuristic helpers ------------------------------------------------
    @staticmethod
    def _sentences(text: str) -> list[str]:
        parts = re.split(r"(?<=[.!?\n])\s+", text.strip())
        return [p.strip() for p in parts if len(p.strip()) > 25]

    @staticmethod
    def _keywords(text: str, limit: int = 10) -> list[str]:
        stop = set(
            "the a an and or of in on to for with is are was were be been that this these those "
            "as at by from it its he she they we you i".split()
        )
        words = re.findall(r"[A-Za-z][A-Za-z-]{4,}", text.lower())
        freq: dict[str, int] = {}
        for w in words:
            if w not in stop:
                freq[w] = freq.get(w, 0) + 1
        ranked = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))
        return [w for w, _ in ranked[:limit]]

    def _analyze(self, system_prompt: str, content: str) -> dict[str, Any]:
        """Produce stage-shaped JSON locally based on markers in the prompt."""
        sentences = self._sentences(content)
        keywords = self._keywords(content)
        m = re.search(r"(\d+)\s+(?:key|exam|sections?|sections)", system_prompt)
        count = int(m.group(1)) if m else min(10, max(3, len(keywords)))

        if "cheat sheet" in system_prompt or "mind-map" in system_prompt:
            return {
                "summary": sentences[:8],
                "highlights": keywords[:count],
                "mind_map": {
                    "name": (sentences[0][:60] if sentences else "Lecture"),
                    "children": [
                        {"name": kw, "children": []} for kw in keywords[:6]
                    ],
                },
            }
        if "exam questions" in system_prompt or "Generate" in system_prompt:
            types = ["definition", "why_explain", "true_false", "mcq"]
            questions = []
            for i, kw in enumerate(keywords[:count]):
                qtype = types[i % len(types)]
                base = sentences[i] if i < len(sentences) else f"Explain the concept: {kw}."
                questions.append(
                    {
                        "id": f"q{i+1}",
                        "type": qtype,
                        "question": f"[{kw}] {base[:160]}",
                        "options": (
                            [kw.capitalize(), "Option B", "Option C", "Option D"]
                            if qtype == "mcq"
                            else None
                        ),
                        "answer": base[:200],
                        "correct": True if qtype == "true_false" else None,
                    }
                )
            return {"questions": questions}
        if "Explain the lecture content" in system_prompt:
            n = max(1, min(len(sentences) or 1, count))
            step = max(1, len(sentences) // n) if sentences else 1
            sections = []
            for i in range(0, n):
                chunk = sentences[i * step : (i + 1) * step] or (
                    [sentences[i]] if i < len(sentences) else []
                )
                sections.append(
                    {
                        "title": f"Section {i+1}",
                        "content": " ".join(chunk)[:600] or "See lecture material.",
                        "question": (
                            f"What is the main idea of section {i+1}?"
                        ),
                    }
                )
            return {"mode": "step_by_step", "sections": sections}
        if "Ask" in system_prompt or "question strictly based" in system_prompt:
            answer = sentences[0] if sentences else "The lecture does not contain this information."
            return {"answer": answer, "based_on_lecture": bool(sentences)}
        # Default: big-picture style
        terms = [
            {
                "term_en": kw,
                "term_ar": kw,
                "explanation": next(
                    (s for s in sentences if kw in s.lower()),
                    f"Key concept mentioned repeatedly in the lecture: {kw}.",
                )[:200],
            }
            for kw in keywords[:count]
        ]
        return {
            "overview": " ".join(sentences[:3])[:500] or content[:300],
            "main_topics": keywords[:count],
            "key_terms": terms,
            "difficulty_estimate": "medium",
        }


PROVIDERS: dict[str, BaseProvider] = {
    "gemini": GeminiProvider(),
    "openai": OpenAIProvider(),
    "mock": MockProvider(),
}


def get_provider(name: str) -> BaseProvider:
    """Look up a provider by configured name; unknown names fall back to mock."""
    return PROVIDERS.get(name, PROVIDERS["mock"])


def generate_with_fallback(
    system_prompt: str,
    user_content: str,
    purpose: str = "general",
    user_id: Optional[int] = None,
) -> AIResponse:
    """
    Call the configured provider; on any failure transparently retry with the
    fallback provider so the platform never hard-fails on AI features.
    """
    s = get_settings()
    primary = get_provider(s.AI_PROVIDER)
    fallback = get_provider(s.AI_FALLBACK_PROVIDER)
    if primary.name == fallback.name:
        candidates = [primary]
    else:
        candidates = [primary, fallback]

    last_error = "unknown error"
    for idx, provider in enumerate(candidates):
        try:
            if provider.name != "mock" and not s.AI_API_KEY:
                raise RuntimeError(f"No API key configured for provider '{provider.name}'")
            response = provider.generate(system_prompt, user_content)
            response.cost_usd = compute_cost(response.input_tokens, response.output_tokens)  # type: ignore[attr-defined]
            response.metadata["purpose"] = purpose
            response.metadata["user_id"] = user_id
            if idx > 0:
                logger.warning("AI fell back to provider '%s'", provider.name)
            return response
        except Exception as exc:  # network errors, auth, malformed responses…
            last_error = str(exc)
            logger.error("AI provider '%s' failed (%s): %s", provider.name, purpose, exc)

    # Ultimate safety net – always return something usable.
    result = MockProvider().generate(system_prompt, user_content)
    result.error = last_error
    result.metadata["purpose"] = purpose
    result.metadata["user_id"] = user_id
    return result
