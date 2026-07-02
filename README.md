# SHL Conversational Assessment Recommender

A stateless FastAPI agent that turns a vague hiring need into a grounded
shortlist of SHL **Individual Test Solutions**, through dialogue — clarifying
when needed, refining on new constraints, comparing named assessments, and
refusing anything outside SHL-assessment scope.

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

```bash
curl http://localhost:8000/health
curl -X POST http://localhost:8000/chat -H "Content-Type: application/json" -d '{
  "messages": [{"role":"user","content":"Hiring a Java developer who works with stakeholders"}]
}'
```

Optional: set `ANTHROPIC_API_KEY` (see `.env.example`) to let Claude lightly
polish reply phrasing. The agent is fully functional and passes all tests
without it — see `app/llm.py` for why this is optional by design.

## Project layout

```
app/
  main.py       FastAPI app: GET /health, POST /chat
  schema.py     Pydantic models matching the exact API spec
  agent.py      Orchestration: guardrails -> compare -> clarify -> recommend/refine
  slots.py      Stateless requirement extraction from full transcript
  guardrails.py Scope control + prompt-injection + closing detection
  catalog.py    Catalog loading + BM25-style retrieval index
  llm.py        Optional, tightly-scoped Claude call for reply phrasing
data/
  catalog.json  Scraped catalog (seed sample — see approach.md)
scripts/
  scrape_catalog.py  Full production scraper (run outside this sandbox)
eval/
  run_eval.py        Recall@10 + hard-eval + behavior-probe harness
  traces/            Conversation traces (drop the official 10 traces here)
tests/
  test_agent.py      12 pytest cases covering all 4 behaviors + guardrails
```

## Regenerating the full catalog

```bash
python scripts/scrape_catalog.py
```

This paginates `https://www.shl.com/products/product-catalog/?type=1`
(Individual Test Solutions only) and overwrites `data/catalog.json` with the
complete ~377-item catalog. Requires network access to `shl.com` — run it
locally or as a CI/build step, not inside a network-restricted sandbox.
See `approach.md` for why the shipped `data/catalog.json` is a verified
41-item seed rather than the full scrape.

## Running tests / eval

```bash
pip install pytest httpx
pytest tests/ -v
python eval/run_eval.py                       # sample traces
python eval/run_eval.py path/to/official.json  # official traces, once dropped in
```

## Deploying

Any container host works (Render / Fly / Railway / Modal / HF Spaces).
Example with the included `Dockerfile`:

```bash
docker build -t shl-agent .
docker run -p 8000:8000 -e ANTHROPIC_API_KEY=sk-... shl-agent
```

`GET /health` and `POST /chat` must both be reachable at the deployed URL
before submission.
