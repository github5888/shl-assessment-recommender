"""
Thin, optional wrapper around the Anthropic Messages API.

Why optional: the four required behaviors (clarify / recommend / refine /
compare) and all guardrails are implemented deterministically in
agent.py + retrieval.py so the service is fully functional, testable, and
hallucination-free with ZERO external calls. If ANTHROPIC_API_KEY is set,
we use a small, tightly-scoped LLM call only to smooth the *phrasing* of an
already-fully-determined, already-grounded reply — the model is never asked
to invent which assessments to recommend, only how to word a sentence about
a list we hand it. Every name/url in the final response is validated against
the catalog after the call (see agent.py: _validate_recommendations), so an
LLM hallucination cannot leak into `recommendations`.
"""
from __future__ import annotations

import os
from typing import Optional

_client = None
_ENABLED = bool(os.environ.get("ANTHROPIC_API_KEY"))
MODEL = os.environ.get("SHL_AGENT_MODEL", "claude-sonnet-4-5")


def _get_client():
    global _client
    if _client is None and _ENABLED:
        import anthropic  # imported lazily so the package is optional
        _client = anthropic.Anthropic()
    return _client


def polish_reply(system_prompt: str, user_prompt: str, max_tokens: int = 300) -> Optional[str]:
    """Returns polished text, or None if LLM is disabled/unavailable (caller must have a deterministic fallback)."""
    if not _ENABLED:
        return None
    try:
        client = _get_client()
        resp = client.messages.create(
            model=MODEL,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
            timeout=15.0,
        )
        parts = [b.text for b in resp.content if getattr(b, "type", "") == "text"]
        text = "".join(parts).strip()
        return text or None
    except Exception:
        # Any LLM failure (timeout, auth, rate limit) must never break the
        # request — fall back to the deterministic template reply.
        return None
