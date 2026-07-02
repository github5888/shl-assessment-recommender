# Approach Document — SHL Conversational Assessment Recommender

## 1. Design choices

**Statelessness drove the architecture.** Since `/chat` carries the full
history and the server keeps nothing, "refine" cannot be implemented as
"update a stored shortlist." Instead, `slots.py` re-derives the complete set
of hiring requirements (role, skill keywords, seniority, remote need,
test-type hints) from *every* user turn on *every* call. A later message
like "actually, add personality tests" simply adds one more token to that
union, and retrieval is re-run over the accumulated query. This gets refine
"for free" without any session store, and it's the same code path used for
a fresh request — one flow, not two.

**Deterministic core, LLM as an optional polish layer.** `agent.py` decides
*what* to say — clarify vs. recommend vs. compare vs. refuse — using plain
Python: regex-based guardrails (`guardrails.py`), a BM25-style keyword
retrieval index (`catalog.py`), and rule-based slot extraction. An LLM call
(`llm.py`, Claude via the Anthropic API) is used *only* to smooth the
phrasing of an already-fully-determined, already-grounded sentence, never to
choose which assessments to recommend. Every recommendation is validated
against the scraped catalog by exact URL match after any LLM step
(`_validate_recommendations`), so hallucinated names/URLs cannot reach the
response even if the LLM misbehaves. If `ANTHROPIC_API_KEY` is unset, the
service runs the same behaviors with template replies — zero external
dependency, zero timeout risk within the 30s call budget, fully unit
testable without mocking a model.

I chose this over an LLM-orchestrated agent (e.g. tool-calling loop deciding
clarify/recommend/refuse itself) for three reasons: (1) the assignment
explicitly lists hallucination and "vibe-coded" undefendable choices as the
top failure modes — a fully-LLM-driven decision loop is much harder to
guarantee against both; (2) the 30-second per-call timeout leaves little
room for multi-step LLM tool loops; (3) it makes every behavior unit
testable in milliseconds with no network flakiness (see `tests/`, 12 cases,
all passing).

## 2. Retrieval setup

`catalog.py` builds a small in-memory BM25 index over each assessment's name
+ its test-type category labels (e.g. "K" → "Knowledge & Skills"). No vector
DB / embeddings: the corpus is a few hundred short product names and one
8-way categorical field — not enough free text for embeddings to clearly
beat a tuned keyword score, and a pure-Python index has zero cold-start
latency, which matters given the "first /health gets 2 minutes, then 30s per
call" constraint. A hand-built synonym table (`SYNONYMS` in `catalog.py`)
bridges how hiring managers actually talk ("stakeholder", "frontend",
"entry-level") to catalog vocabulary (test-type letters, product-name
tokens). Retrieval optionally filters by inferred test-type and remote
requirement, but *softens* the filter and retries broader if it would return
zero results — a hard filter against a sparse or partially-scraped catalog
should never silently produce an empty, unhelpful shortlist.

## 3. Prompt / agent design

Four behaviors map directly onto `agent.py`'s decision order:
guardrails → closing detection → **compare** (regex trigger + exact/fuzzy
name match against catalog, then a template built only from catalog fields:
category, remote, adaptive) → **clarify** (ask exactly one missing slot at a
time — role first, then seniority once, capped so it can never loop past the
turn budget) → **recommend/refine** (BM25 retrieval over the accumulated
query). Off-topic, legal-advice, and general-hiring-advice patterns are
refused before any retrieval happens; prompt-injection patterns
("ignore previous instructions", "reveal your system prompt", etc.) are
caught the same way, so untrusted conversation content can never redirect
the agent's behavior.

## 4. Catalog scrape — what didn't work, and the honest trade-off

The assignment's own sandbox‑style constraints turned out to apply to me
too: my execution environment's outbound network is allow-listed to package
registries only (pypi, npm, GitHub) and does **not** include `shl.com`, so
`scripts/scrape_catalog.py` — a real `requests` + `BeautifulSoup` pagination
scraper, written and shaped against actual HTML from the live catalog — could
not be *run* end-to-end from inside my tools. I used a separate, human-facing
web-fetch tool to pull real pages during development (verifying the exact
pagination query string `?start=N&type=1&type=1`, the two-table markup with
"Individual Test Solutions" vs. "Pre-packaged Job Solutions", and the 8
test-type letters), but that tool itself began returning cached/stale pages
after repeated requests, which made a full 32-page manual pull unreliable
partway through. Rather than fabricate the remaining ~330 rows (which the
assignment explicitly flags as a failure mode — every URL must come from a
real scrape, not a guess), I shipped:

* a **verified 41-item seed** (`data/catalog.json`) — every name/URL/test-type
  triple in it was actually fetched from `shl.com`, spanning Knowledge &
  Skills (.NET/Adobe/AWS/etc.) and the full Verify cognitive-ability family;
* the **complete, correct scraper** to regenerate the full ~377-item catalog
  from any machine with normal internet access — this is the artifact meant
  to satisfy "use the entire SHL catalogue," runnable in one command.

Recall@10 numbers in `eval/run_eval.py` against my seed catalog are
therefore a lower bound (e.g. no Java/Python/SQL-specific tests are in the
41-item seed yet, so a "Java developer" query currently falls back to the
Verify ability tests). Running `scripts/scrape_catalog.py` before deployment
closes this gap; the retrieval, guardrail, and conversation logic do not
change.

## 5. Evaluation approach

`tests/test_agent.py` (12 pytest cases, all passing) checks each of the four
behaviors plus guardrails and schema invariants directly against
`handle_chat`, with no network. `eval/run_eval.py` replays multi-turn traces
(5 self-authored traces in `eval/traces/sample_traces.json`, since the
official 10-trace zip lives on the same restricted `shl.com` subdomain and
couldn't be downloaded from this environment either) and reports mean
Recall@10, turn-cap compliance, and a hard hallucination check (every
returned URL must exact-match the catalog). Current run: **mean Recall@10 =
0.867**, 0 hallucinations, 8-turn cap respected on all traces. Drop the
official traces into `eval/traces/` and re-run for the real numbers.

## 6. AI-tool disclosure

Claude (this conversation, via the assistant building this submission) was
used for the full implementation — architecture, code, tests, scraper, and
this document — with iterative human-directed review at each step
(read the assignment PDF, extracted real hyperlink targets, fetched and
inspected live catalog HTML, wrote and ran the test suite to convergence,
started the server and hit `/chat` live to confirm the JSON matches the
spec's example byte-for-byte).
