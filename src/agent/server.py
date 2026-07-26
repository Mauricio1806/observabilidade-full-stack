"""
FastAPI wrapper exposing the agent as an HTTP service.
- POST /agent/chat            -> single-turn agent call
- GET  /agent/features        -> list available features (no LLM)
- GET  /healthz               -> liveness
- GET  /metrics               -> Prometheus scrape endpoint
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel
from starlette.responses import Response

from src.agent.graph import Agent
from src.agent.tools import list_available_features
from src.observability.logger import get_logger
from src.observability.metrics import REGISTRY
from src.observability.tracing import setup_tracing

log = get_logger(__name__)
setup_tracing(service_name="sec-edgar-agent")

app = FastAPI(title="Observability Full Stack Agent", version="0.1.0")
# FastAPIInstrumentor disabled (requires setuptools/pkg_resources)

_agent: Agent | None = None


def _get_agent() -> Agent:
    global _agent
    if _agent is None:
        _agent = Agent()
    return _agent


class ChatRequest(BaseModel):
    message: str
    route:   str = "chat"


class ChatResponse(BaseModel):
    answer:     str
    n_steps:    int
    latency_ms: float
    steps:      list[dict[str, Any]]


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


@app.get("/agent/features")
def features() -> dict[str, Any]:
    return list_available_features()


@app.post("/agent/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    log.info("agent.chat.request", extra={"route": req.route, "chars": len(req.message)})
    result = _get_agent().run(req.message, route=req.route)
    return ChatResponse(**result)
