"""Agentic Brain endpoints (/api/agent/run, /api/agent/traces)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from auth import auth_rate_limiter, get_current_user
from database import get_db
from models import User
from schemas import AgentRunRequest, AgentRunResponse, AgentTraceOut
from services.agent_orchestrator import list_agent_traces, run_agent_orchestration

router = APIRouter(prefix="/api/agent", tags=["Agentic Brain"])


@router.post("/run", response_model=AgentRunResponse)
def run_agent(
    payload: AgentRunRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentRunResponse:
    """
    Run the Gemini Function Calling agent (read-only audit + simulation)
    and pause at a PENDING_APPROVAL Human-in-the-Loop checkpoint.
    """
    # Each run can spend Gemini quota.
    auth_rate_limiter.check(f"agent:{current_user.id}", max_requests=10, window_seconds=300)
    req = payload or AgentRunRequest()
    return run_agent_orchestration(
        db=db,
        user=current_user,
        focus_prompt=req.focus_prompt,
    )


@router.get("/traces", response_model=list[AgentTraceOut])
def get_agent_traces(
    run_id: str | None = Query(
        default=None,
        description="Opsional run_id tertentu; default mengembalikan run terbaru.",
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AgentTraceOut]:
    """Return reasoning & tool-calling trace timeline for the active user."""
    return list_agent_traces(db=db, user=current_user, run_id=run_id)
