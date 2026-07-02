"""
Extracts accumulated hiring requirements from the *entire* user-turn history.

Because /chat is stateless, we cannot keep a running "slots" object between
calls. Instead every call rebuilds the full picture from scratch by
re-reading the whole transcript. This is what makes "refine" work without
server-side memory: a later message like "actually, add personality tests"
simply adds one more token/constraint on top of everything extracted from
earlier turns, and the retrieval query is built from the union of all of it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional

from .schema import Message

SENIORITY_TERMS = {
    "intern": "entry-level", "graduate": "entry-level", "entry-level": "entry-level",
    "entry level": "entry-level", "junior": "entry-level",
    "mid-level": "mid-professional", "mid level": "mid-professional",
    "professional": "mid-professional",
    "senior": "professional individual contributor", "lead": "professional individual contributor",
    "supervisor": "supervisor", "manager": "manager", "front line manager": "front line manager",
    "director": "director", "executive": "executive", "c-suite": "executive",
}

SKILL_HINTS = [
    "java", "python", "sql", "javascript", "js", ".net", "dotnet", "c#", "angular",
    "aws", "cloud", "android", "hadoop", "photoshop", "agile", "excel", "accounting",
    "accounts payable", "accounts receivable", "sales", "customer service",
    "personality", "cognitive", "numerical", "verbal", "reasoning", "aptitude",
    "situational judgement", "situational judgment", "sjt", "leadership",
    "management", "stakeholder", "communication", "simulation", "360",
]

REMOTE_HINTS = ["remote", "online", "work from home", "wfh"]

TEST_TYPE_TOKEN_MAP = {
    "personality": "P", "behavior": "P", "behaviour": "P",
    "cognitive": "A", "aptitude": "A", "ability": "A", "reasoning": "A", "numerical": "A", "verbal": "A",
    "situational": "B", "judgement": "B", "judgment": "B", "biodata": "B", "sjt": "B",
    "competency": "C", "competencies": "C",
    "development": "D", "360": "D",
    "simulation": "S", "simulations": "S",
    "knowledge": "K", "skills": "K", "technical": "K", "coding": "K", "programming": "K",
}

VAGUE_ONLY_PATTERNS = [
    r"^\s*i (need|want) an? assessment\s*\.?\s*$",
    r"^\s*(help me )?(hire|hiring) (someone|somebody|a person)\s*\.?\s*$",
    r"^\s*i'?m hiring\s*\.?\s*$",
    r"^\s*can you (help|recommend)\s*\??\s*$",
]


@dataclass
class Requirements:
    raw_user_text: str = ""
    role_terms: List[str] = field(default_factory=list)
    skill_terms: List[str] = field(default_factory=list)
    seniority: Optional[str] = None
    remote_required: bool = False
    test_type_hints: List[str] = field(default_factory=list)
    explicit_assessment_names: List[str] = field(default_factory=list)

    @property
    def has_enough_signal(self) -> bool:
        return bool(self.skill_terms or self.role_terms or self.test_type_hints)

    def query_text(self) -> str:
        parts = [self.raw_user_text]
        return " ".join(parts)


def _looks_vague(all_user_text: str) -> bool:
    stripped = all_user_text.strip().lower()
    if len(stripped) == 0:
        return True
    if any(re.match(p, stripped) for p in VAGUE_ONLY_PATTERNS):
        return True
    # very short, no skill/role hints at all anywhere in history
    return False


def extract_requirements(messages: List[Message]) -> Requirements:
    user_texts = [m.content for m in messages if m.role == "user"]
    joined = " \n ".join(user_texts).lower()

    req = Requirements(raw_user_text=" \n ".join(user_texts))

    for skill in SKILL_HINTS:
        if skill in joined:
            req.skill_terms.append(skill)

    for term, label in SENIORITY_TERMS.items():
        if term in joined:
            req.seniority = label
            break

    if any(h in joined for h in REMOTE_HINTS):
        req.remote_required = True

    for token, letter in TEST_TYPE_TOKEN_MAP.items():
        if token in joined and letter not in req.test_type_hints:
            req.test_type_hints.append(letter)

    # crude role noun extraction: "hiring a X developer", "for a X role"
    role_match = re.findall(
        r"(?:hiring|for a|looking for|need a|need an)\s+([a-z0-9 \-\.#\+]{3,40}?)(?:\s+(?:who|with|that|role|position)|[,\.]|$)",
        joined,
    )
    _ROLE_STOPWORDS = {
        "assessment", "assessments", "test", "tests", "someone", "somebody",
        "person", "candidate", "candidates", "help", "hand",
    }
    req.role_terms = [
        r.strip() for r in role_match
        if r.strip() and r.strip() not in _ROLE_STOPWORDS
    ]

    return req


def is_vague_request(messages: List[Message]) -> bool:
    user_texts = " \n ".join(m.content for m in messages if m.role == "user")
    req = extract_requirements(messages)
    if not req.has_enough_signal:
        return True
    return _looks_vague(user_texts) and not req.has_enough_signal
