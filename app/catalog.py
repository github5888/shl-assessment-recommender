"""
Loads the scraped SHL catalog and builds an in-memory retrieval index.

Design choice: we avoid a vector DB / embeddings dependency. The catalog is a
few hundred short product names plus an 8-way categorical test_type field —
not enough raw text to make embeddings clearly outperform a well-tuned
keyword/BM25-style score, and a pure-Python index means the service has zero
cold-start latency and no external vector-store dependency to keep alive
inside a 30s request timeout. See approach.md for the trade-off discussion.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "catalog.json"

TEST_TYPE_LABELS = {
    "A": "Ability & Aptitude",
    "B": "Biodata & Situational Judgement",
    "C": "Competencies",
    "D": "Development & 360",
    "E": "Assessment Exercises",
    "K": "Knowledge & Skills",
    "P": "Personality & Behavior",
    "S": "Simulations",
}

# Domain synonym expansion: maps a query token to extra tokens that should
# also match. This is the "context engineering" glue between how a hiring
# manager talks ("I need something for a sales role") and how the catalog is
# actually labelled (test_type letters, product names).
SYNONYMS: Dict[str, List[str]] = {
    "java": ["java", "programming", "developer", "coding", "backend"],
    "python": ["python", "programming", "developer", "coding", "backend"],
    "sql": ["sql", "database", "query", "data"],
    "javascript": ["javascript", "js", "frontend", "web"],
    ".net": ["net", "dotnet", "microsoft", "csharp"],
    "personality": ["personality", "behavior", "behaviour", "p"],
    "cognitive": ["ability", "aptitude", "reasoning", "verify", "a"],
    "reasoning": ["ability", "aptitude", "reasoning", "verify", "a"],
    "aptitude": ["ability", "aptitude", "reasoning", "verify", "a"],
    "numerical": ["numerical", "number", "ability", "verify"],
    "verbal": ["verbal", "language", "ability", "verify"],
    "situational": ["situational", "judgement", "judgment", "biodata", "b"],
    "sjt": ["situational", "judgement", "judgment", "biodata", "b"],
    "sales": ["sales", "customer", "business", "commercial"],
    "leadership": ["leadership", "manager", "management", "360", "development"],
    "360": ["360", "development", "feedback", "multi-rater"],
    "simulation": ["simulation", "simulator", "hands-on", "s"],
    "competency": ["competency", "competencies", "c"],
    "aws": ["aws", "cloud", "amazon"],
    "cloud": ["aws", "cloud", "azure"],
    "stakeholder": ["stakeholder", "communication", "personality", "collaboration"],
    "frontend": ["javascript", "angular", "react", "web", "frontend"],
    "backend": ["java", "python", "net", "sql", "backend"],
    "graduate": ["graduate", "entry-level", "junior"],
    "entry": ["graduate", "entry-level", "junior"],
    "junior": ["graduate", "entry-level", "junior"],
    "senior": ["senior", "lead", "mid-professional", "professional"],
    "manager": ["manager", "management", "leadership", "supervisor"],
}


def _tokenize(text: str) -> List[str]:
    text = text.lower()
    text = text.replace(".net", " dotnet net ")
    tokens = re.findall(r"[a-z0-9+#]+", text)
    return tokens


def _expand(tokens: List[str]) -> List[str]:
    expanded = list(tokens)
    for t in tokens:
        expanded.extend(SYNONYMS.get(t, []))
    return expanded


@dataclass
class Assessment:
    name: str
    url: str
    test_type: List[str]
    remote_testing: bool = False
    adaptive_irt: bool = False
    _doc_tokens: List[str] = field(default_factory=list, repr=False)

    @property
    def test_type_str(self) -> str:
        return " ".join(self.test_type)

    @property
    def test_type_labels(self) -> List[str]:
        return [TEST_TYPE_LABELS.get(t, t) for t in self.test_type]


class Catalog:
    def __init__(self, path: Path = DATA_PATH):
        raw = json.loads(Path(path).read_text())
        self.source = raw.get("source", "")
        self.assessments: List[Assessment] = []
        for item in raw["assessments"]:
            a = Assessment(
                name=item["name"],
                url=item["url"],
                test_type=item.get("test_type", []),
                remote_testing=item.get("remote_testing", False),
                adaptive_irt=item.get("adaptive_irt", False),
            )
            doc = f"{a.name} " + " ".join(a.test_type_labels) + " " + " ".join(a.test_type)
            a._doc_tokens = _expand(_tokenize(doc))
            self.assessments.append(a)

        self._build_index()

    def _build_index(self) -> None:
        # simple BM25-ish inverted index
        self.doc_freq: Dict[str, int] = {}
        self.doc_term_counts: List[Dict[str, int]] = []
        for a in self.assessments:
            counts: Dict[str, int] = {}
            for tok in a._doc_tokens:
                counts[tok] = counts.get(tok, 0) + 1
            self.doc_term_counts.append(counts)
            for tok in counts:
                self.doc_freq[tok] = self.doc_freq.get(tok, 0) + 1

        self.n_docs = len(self.assessments)
        self.avg_doc_len = (
            sum(sum(c.values()) for c in self.doc_term_counts) / max(self.n_docs, 1)
        )

    def _bm25_score(self, query_tokens: List[str], idx: int, k1: float = 1.5, b: float = 0.75) -> float:
        counts = self.doc_term_counts[idx]
        doc_len = sum(counts.values()) or 1
        score = 0.0
        for tok in set(query_tokens):
            if tok not in counts:
                continue
            df = self.doc_freq.get(tok, 0)
            if df == 0:
                continue
            idf = math.log(1 + (self.n_docs - df + 0.5) / (df + 0.5))
            tf = counts[tok]
            denom = tf + k1 * (1 - b + b * doc_len / self.avg_doc_len)
            score += idf * (tf * (k1 + 1)) / denom
        return score

    def search(
        self,
        query: str,
        top_k: int = 10,
        test_type_filter: List[str] | None = None,
        remote_required: bool | None = None,
    ) -> List[Tuple[Assessment, float]]:
        q_tokens = _expand(_tokenize(query))
        scored: List[Tuple[Assessment, float]] = []
        for idx, a in enumerate(self.assessments):
            if test_type_filter and not (set(a.test_type) & set(test_type_filter)):
                continue
            if remote_required and not a.remote_testing:
                continue
            score = self._bm25_score(q_tokens, idx)
            # exact substring boost — if the raw query literally contains
            # the product name (or vice versa), it is almost certainly what
            # the user means (e.g. "OPQ", "Verify G+", ".NET MVC").
            name_lower = a.name.lower()
            if name_lower in query.lower() or any(
                w in name_lower for w in query.lower().split() if len(w) > 3
            ):
                score += 2.0
            if score > 0:
                scored.append((a, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    def find_by_name(self, name: str) -> Assessment | None:
        name_l = name.lower().strip()
        for a in self.assessments:
            if a.name.lower() == name_l:
                return a
        # fuzzy contains fallback
        for a in self.assessments:
            if name_l in a.name.lower() or a.name.lower() in name_l:
                return a
        return None


_catalog_singleton: Catalog | None = None


def get_catalog() -> Catalog:
    global _catalog_singleton
    if _catalog_singleton is None:
        _catalog_singleton = Catalog()
    return _catalog_singleton
