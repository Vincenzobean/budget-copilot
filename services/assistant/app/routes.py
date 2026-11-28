import logging
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from budgetcommon.db import get_session
from budgetcommon.security import CurrentUser, require_user
from budgetcommon.settings import env

from .models import Conversation

log = logging.getLogger("assistant")
router = APIRouter(prefix="/assistant", tags=["assistant"])

MAX_MESSAGES = 80  # beyond this, start a fresh conversation rather than editing history


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None


class RateLimiter:
    """Per-user sliding window. Each chat costs real LLM tokens, so cap bursts."""

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit, self.window = limit, window_s
        self._hits: dict[int, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, user_id: int) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[user_id]
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True


limiter = RateLimiter(int(env("CHAT_RATE_LIMIT", "20")), float(env("CHAT_RATE_WINDOW_S", "600")))


def _owned(db: Session, user: CurrentUser, conversation_id: int) -> Conversation:
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conv


def transcript(conv: Conversation) -> list[dict]:
    """User-visible turns only (no tool plumbing or thinking blocks)."""
    out, turn = [], 0
    for m in conv.messages:
        if m["role"] == "user" and isinstance(m["content"], str):
            out.append({"role": "user", "text": m["content"]})
        elif m["role"] == "assistant":
            text = "\n\n".join(b.get("text", "") for b in m["content"] if b.get("type") == "text").strip()
            if text and not any(b.get("type") == "tool_use" for b in m["content"]):
                out.append({"role": "assistant", "text": text,
                            "proposals": [p for p in conv.proposals if p.get("turn") == turn]})
                turn += 1
    return out


@router.post("/chat", summary="Send a message to the budgeting agent")
def chat(body: ChatRequest, request: Request, user: CurrentUser = Depends(require_user),
         db: Session = Depends(get_session)) -> dict:
    if not limiter.allow(user.id):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many messages; try again in a few minutes")

    conv = _owned(db, user, body.conversation_id) if body.conversation_id else None
    if conv is None or len(conv.messages) > MAX_MESSAGES:
        conv = Conversation(user_id=user.id, title=body.message[:80], messages=[], proposals=[])
        db.add(conv)
        db.flush()

    try:
        result = request.app.state.runner(conv.messages, body.message, user.token)
    except Exception:
        log.exception("agent invocation failed")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The assistant is unavailable right now")

    turn = sum(1 for t in transcript(conv) if t["role"] == "assistant")
    proposals = [{**p, "turn": turn, "id": f"{conv.id}-{turn}-{i}"} for i, p in enumerate(result["proposals"])]
    conv.messages = result["messages"]
    conv.proposals = [*conv.proposals, *proposals]
    db.commit()
    return {
        "conversation_id": conv.id,
        "reply": result["reply"],
        "proposals": proposals,
        "tool_calls": result["tool_calls"],
        "mode": request.app.state.mode,
    }


@router.get("/conversations", summary="Your conversations, most recent first")
def list_conversations(user: CurrentUser = Depends(require_user), db: Session = Depends(get_session)) -> list[dict]:
    rows = db.scalars(select(Conversation).where(Conversation.user_id == user.id)
                      .order_by(Conversation.updated_at.desc()).limit(50))
    return [{"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat()} for c in rows]


@router.get("/conversations/{conversation_id}", summary="Conversation transcript")
def get_conversation(conversation_id: int, user: CurrentUser = Depends(require_user),
                     db: Session = Depends(get_session)) -> dict:
    conv = _owned(db, user, conversation_id)
    return {"id": conv.id, "title": conv.title, "turns": transcript(conv)}


@router.delete("/conversations/{conversation_id}", status_code=204, summary="Delete a conversation")
def delete_conversation(conversation_id: int, user: CurrentUser = Depends(require_user),
                        db: Session = Depends(get_session)) -> Response:
    db.delete(_owned(db, user, conversation_id))
    db.commit()
    return Response(status_code=204)


@router.get("/info", summary="Which agent backend is active")
def info(request: Request) -> dict:
    return {"mode": request.app.state.mode}
