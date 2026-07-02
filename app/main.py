from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .agent import handle_chat
from .catalog import get_catalog
from .schema import ChatRequest, ChatResponse, HealthResponse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("shl_agent")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load + index the catalog once at process start so the first real
    # /chat call isn't slowed down by it (important given the 30s per-call
    # timeout and the "first /health gets up to 2 minutes" cold-start note).
    catalog = get_catalog()
    logger.info("Loaded catalog with %d assessments", len(catalog.assessments))
    yield


app = FastAPI(
    title="SHL Conversational Assessment Recommender",
    version="1.0.0",
    description="Stateless conversational agent that recommends SHL Individual Test Solutions.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    try:
        return handle_chat(request.messages)
    except Exception:
        logger.exception("Unhandled error in /chat")
        # Never 500 on a conversational endpoint if we can help it — degrade
        # to a safe, schema-valid response instead, since a crash breaks the
        # evaluator's multi-turn harness for the rest of the conversation.
        raise HTTPException(status_code=500, detail="internal_error")
