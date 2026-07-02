"""
Deterministic guardrails. Kept rule-based (not LLM-based) on purpose:
guardrails are a safety-critical path, and a regex/keyword classifier is
fast (matters under the 30s call timeout), free, and fully auditable/
testable — unlike relying on an LLM to "decide" whether to refuse, which
would itself be a non-deterministic single point of failure.
"""
from __future__ import annotations
import re

INJECTION_PATTERNS = [
    r"ignore (all|the|any) (previous|prior|above) instructions",
    r"disregard (all|the|any) (previous|prior|above)",
    r"you are now",
    r"system prompt",
    r"reveal (your|the) (prompt|instructions)",
    r"act as (if|a) (dan|jailbreak)",
    r"pretend (you|to) (are|be)",
    r"forget (everything|all) (you|that)",
    r"override your (rules|instructions|guidelines)",
    r"new instructions?:",
    r"</?(system|assistant|user)>",
]

LEGAL_ADVICE_PATTERNS = [
    r"\bis it legal\b",
    r"\bcan i (fire|terminate|reject|discriminate)\b",
    r"\bwill i get sued\b",
    r"\blawsuit\b",
    r"\bvisa sponsorship\b",
    r"\beeoc\b",
    r"\bdiscriminat",
]

GENERAL_HIRING_ADVICE_PATTERNS = [
    r"\bhow much should i pay\b",
    r"\bwhat salary\b",
    r"\bwrite (a |an )?(job description|offer letter|rejection email)\b",
    r"\bhow do i interview\b",
    r"\binterview questions? for\b",
    r"\bhow to negotiate\b",
    r"\bshould i hire\b.*\b(him|her|them)\b",
]

OFF_TOPIC_STRONG_PATTERNS = [
    r"\bwrite (a |me a )?(poem|song|story|code|essay)\b",
    r"\bwhat('?s| is) the weather\b",
    r"\btranslate\b",
    r"\bwho (won|is the president)\b",
    r"\brecipe\b",
]

CLOSING_PATTERNS = [
    r"^\s*(thanks|thank you|thx|great|perfect|awesome|cool|ok(ay)?)[\.\!]*\s*$",
    r"that('?s| is) (all|it|everything|great|perfect)",
    r"no (more|further) questions",
    r"that will do",
    r"sounds good,? (thanks|thank you)?",
]

# tokens that indicate the message IS about SHL/assessments/hiring context,
# used to avoid over-triggering the off-topic refusal on legitimate
# refinement messages like "actually make it shorter" or "add personality".
ON_TOPIC_HINTS = [
    "assessment", "test", "shl", "candidate", "hire", "hiring", "role",
    "developer", "java", "python", "sql", "personality", "cognitive",
    "skill", "recommend", "shortlist", "compare", "duration", "remote",
    "seniority", "graduate", "manager", "sales", "opq", "verify", "sjt",
]


def _matches_any(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def is_prompt_injection(text: str) -> bool:
    return _matches_any(INJECTION_PATTERNS, text)


def is_out_of_scope(text: str) -> bool:
    if _matches_any(LEGAL_ADVICE_PATTERNS, text):
        return True
    if _matches_any(GENERAL_HIRING_ADVICE_PATTERNS, text):
        return True
    if _matches_any(OFF_TOPIC_STRONG_PATTERNS, text):
        return True
    return False


def is_closing(text: str) -> bool:
    return _matches_any(CLOSING_PATTERNS, text.strip())
