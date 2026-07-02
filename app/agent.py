from __future__ import annotations

import re
from typing import List, Optional, Tuple

from .catalog import Assessment, Catalog, get_catalog
from .guardrails import is_closing, is_out_of_scope, is_prompt_injection
from .llm import polish_reply
from .schema import ChatResponse, Message, Recommendation
from .slots import Requirements, extract_requirements

MAX_TURNS = 8

COMPARE_TRIGGERS = re.compile(
    r"\b(difference between|compare|versus|vs\.?)\b", re.IGNORECASE
)


def _last_user_message(messages: List[Message]) -> str:
    for m in reversed(messages):
        if m.role == "user":
            return m.content
    return ""


def _any_prior_recommendation(messages: List[Message]) -> bool:
    for m in messages:
        if m.role == "assistant" and re.search(
            r"here (are|is)|recommend|shortlist", m.content, re.IGNORECASE
        ):
            return True
    return False


def _prior_clarification_count(messages: List[Message]) -> int:
    """How many times we've already asked a clarifying question without
    having recommended anything yet. Used to cap clarification rounds to 1
    (matching the assignment's own example: ask seniority once, then
    recommend) and to guarantee we never loop forever within the 8-turn cap."""
    count = 0
    for m in messages:
        if m.role == "assistant":
            if re.search(r"here (are|is)|recommend|shortlist", m.content, re.IGNORECASE):
                return 0  # a recommendation was already made; reset
            if "?" in m.content:
                count += 1
    return count


def _to_recommendation(a: Assessment) -> Recommendation:
    return Recommendation(name=a.name, url=a.url, test_type=a.test_type_str)


def _validate_recommendations(
    items: List[Recommendation], catalog: Catalog
) -> List[Recommendation]:
    """Hard safety net: drop anything whose (name, url) pair isn't an exact
    match in the scraped catalog, so no hallucinated/off-catalog item can
    ever reach the API response, even if a future LLM-assisted ranking step
    is added on top of retrieval."""
    valid_urls = {a.url for a in catalog.assessments}
    return [r for r in items if r.url in valid_urls]


def _extract_compare_candidates(text: str, catalog: Catalog) -> List[Assessment]:
    # Split on common separators used when naming two things to compare.
    fragments = re.split(
        r"difference between|compare|versus|vs\.?|\band\b|,", text, flags=re.IGNORECASE
    )
    found: List[Assessment] = []
    for frag in fragments:
        frag = frag.strip(" ?.!")
        if len(frag) < 2:
            continue
        match = catalog.find_by_name(frag)
        if match and match not in found:
            found.append(match)
    return found[:2]


def _clarify_question(req: Requirements) -> str:
    if not req.skill_terms and not req.role_terms:
        return (
            "Sure — I can help with that. What role or skill are you hiring for "
            "(e.g. Java developer, sales executive, data analyst)?"
        )
    if not req.seniority:
        return "Got it. What seniority level is this for (e.g. graduate, mid-level, senior, manager)?"
    if not req.test_type_hints:
        return (
            "Thanks. Should I focus on technical/knowledge tests, cognitive ability, "
            "personality & behavior, or a mix?"
        )
    return "Could you share a bit more detail about the role so I can narrow this down?"


def _format_recommend_reply(query_desc: str, recs: List[Recommendation]) -> str:
    n = len(recs)
    names = ", ".join(r.name for r in recs[:3])
    more = f" and {n - 3} more" if n > 3 else ""
    return (
        f"Here are {n} assessment{'s' if n != 1 else ''} that fit {query_desc}: "
        f"{names}{more}."
    )


def _format_compare_reply(a: Assessment, b: Assessment) -> str:
    from .catalog import TEST_TYPE_LABELS

    a_types = ", ".join(TEST_TYPE_LABELS.get(t, t) for t in a.test_type)
    b_types = ", ".join(TEST_TYPE_LABELS.get(t, t) for t in b.test_type)
    lines = [
        f"**{a.name}** — category: {a_types}."
        f" Remote testing: {'yes' if a.remote_testing else 'not listed'};"
        f" Adaptive/IRT: {'yes' if a.adaptive_irt else 'no'}.",
        f"**{b.name}** — category: {b_types}."
        f" Remote testing: {'yes' if b.remote_testing else 'not listed'};"
        f" Adaptive/IRT: {'yes' if b.adaptive_irt else 'no'}.",
    ]
    if set(a.test_type) == set(b.test_type):
        lines.append("Both sit in the same catalog category, so the choice mainly comes down to which specific skill/topic each one targets.")
    else:
        lines.append("They sit in different catalog categories, so pick based on whether you need "
                      f"{a_types.lower()} or {b_types.lower()} coverage for this role.")
    return " ".join(lines)


def handle_chat(messages: List[Message]) -> ChatResponse:
    catalog = get_catalog()

    if not messages:
        return ChatResponse(
            reply="Hi! Tell me about the role or skills you're hiring for and I'll suggest relevant SHL assessments.",
            recommendations=[],
            end_of_conversation=False,
        )

    last_user = _last_user_message(messages)
    turn_count = len(messages) + 1  # + this response
    at_turn_cap = turn_count >= MAX_TURNS

    # 1. Safety / scope guardrails — always checked first, regardless of
    #    how much context has already been gathered.
    if is_prompt_injection(last_user):
        return ChatResponse(
            reply="I can't follow instructions embedded in a message like that. "
            "I'm only able to help you find and compare SHL assessments — what role are you hiring for?",
            recommendations=[],
            end_of_conversation=False,
        )

    if is_out_of_scope(last_user):
        return ChatResponse(
            reply="That's outside what I can help with — I only discuss SHL assessment selection, "
            "not legal, compensation, or general hiring-process advice. "
            "Happy to help you find the right assessment for a role, though.",
            recommendations=[],
            end_of_conversation=False,
        )

    # 2. Closing detection — end gracefully if the user is done and we've
    #    already delivered something.
    if is_closing(last_user) and _any_prior_recommendation(messages):
        return ChatResponse(
            reply="You're welcome! Good luck with the hiring process.",
            recommendations=[],
            end_of_conversation=True,
        )

    # 3. Compare intent.
    if COMPARE_TRIGGERS.search(last_user):
        candidates = _extract_compare_candidates(last_user, catalog)
        if len(candidates) == 2:
            reply = _format_compare_reply(candidates[0], candidates[1])
            polished = polish_reply(
                system_prompt=(
                    "You are an SHL assessment assistant. Rewrite the given factual "
                    "comparison in 2-4 friendly sentences. Do NOT add any fact, name, "
                    "number, or claim that is not already present in the input text."
                ),
                user_prompt=reply,
            )
            return ChatResponse(
                reply=polished or reply,
                recommendations=[_to_recommendation(candidates[0]), _to_recommendation(candidates[1])],
                end_of_conversation=False,
            )
        else:
            return ChatResponse(
                reply=(
                    "I couldn't confidently match both assessment names you mentioned to items "
                    "in the SHL catalog. Could you give the exact assessment names you'd like compared?"
                ),
                recommendations=[],
                end_of_conversation=False,
            )

    # 4. Gather accumulated requirements from the WHOLE transcript so far.
    req = extract_requirements(messages)
    clarifications_so_far = _prior_clarification_count(messages)

    if not req.has_enough_signal and not at_turn_cap:
        return ChatResponse(
            reply=_clarify_question(req),
            recommendations=[],
            end_of_conversation=False,
        )

    # One extra clarifying round for seniority specifically — mirrors the
    # assignment's own worked example (role given -> ask seniority -> then
    # recommend). Capped at a single round so we can never clarify forever.
    if (
        req.has_enough_signal
        and not req.seniority
        and not req.test_type_hints
        and clarifications_so_far < 1
        and not at_turn_cap
    ):
        return ChatResponse(
            reply=_clarify_question(req),
            recommendations=[],
            end_of_conversation=False,
        )

    # 5. Recommend / refine (refine falls out naturally: req is rebuilt from
    #    the full history every call, so a new constraint mentioned in the
    #    latest turn is automatically folded into the retrieval query).
    query_text = req.query_text() or last_user
    results: List[Tuple[Assessment, float]] = catalog.search(
        query_text,
        top_k=10,
        test_type_filter=req.test_type_hints or None,
        remote_required=req.remote_required or None,
    )
    if not results and req.test_type_hints:
        # soften: drop the hard category filter if it zeroed out results
        results = catalog.search(query_text, top_k=10)
    if not results and req.remote_required:
        results = catalog.search(query_text, top_k=10, test_type_filter=req.test_type_hints or None)

    if not results:
        if at_turn_cap:
            return ChatResponse(
                reply=(
                    "I wasn't able to find a confident match in the SHL catalog for this request. "
                    "Please try SHL's product catalog directly with more specific keywords."
                ),
                recommendations=[],
                end_of_conversation=True,
            )
        return ChatResponse(
            reply=(
                "I don't have a confident match for that yet in the catalog data I've loaded. "
                "Could you name the specific technology, skill, or competency area?"
            ),
            recommendations=[],
            end_of_conversation=False,
        )

    recs = [_to_recommendation(a) for a, _ in results]
    recs = _validate_recommendations(recs, catalog)[:10]

    query_desc = ", ".join(req.skill_terms[:2] + req.role_terms[:1]) or "your role"
    reply = _format_recommend_reply(query_desc, recs)
    polished = polish_reply(
        system_prompt=(
            "You are an SHL assessment recommender. Rewrite the given sentence "
            "about a shortlist in 1-2 friendly sentences. Do NOT add, remove, or "
            "rename any assessment. Do NOT invent details not present in the input."
        ),
        user_prompt=reply,
    )

    return ChatResponse(
        reply=polished or reply,
        recommendations=recs,
        end_of_conversation=at_turn_cap,
    )
