from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import config
from .. import services as svc
from . import agent

router = APIRouter(prefix="/api/genie", tags=["genie"])


def _user(authorization: str | None = Header(default=None)) -> dict:
    from ..main import current_user
    return current_user(authorization)


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    brain: Optional[str] = None  # "gemini" | "rules" (for evals); default picks Gemini when a key is set


@router.post("/chat")
async def chat(body: ChatBody, authorization: str | None = Header(default=None), user: dict = Depends(_user)):
    token = authorization[7:].strip()

    async def sse():
        async for ev in agent.run_turn(user, token, body.message.strip(), brain=body.brain):
            yield f"data: {json.dumps(ev, default=str)}\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/session")
def session(user: dict = Depends(_user)):
    st = agent.load_state(user["id"])
    return {"messages": st.display, "cart": svc.view_cart(user), "pending": bool(st.pending), "constraints": st.constraints,
            "usual": svc.usuals(user), "brain": f"gemini:{config.GEMINI_MODEL}" if config.GEMINI_API_KEY else "offline-rules",
            "last_order_id": st.last_order_id}


@router.delete("/session")
def reset(user: dict = Depends(_user)):
    agent.reset_state(user["id"])
    svc.clear_cart(user)
    return {"ok": True}


@router.get("/suggestions")
def suggestions(user: dict = Depends(_user)):
    """Bonus: suggestions by time of day (IST) and the user's own history."""
    now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    h = now.hour
    if 6 <= h < 11:
        slot, chips = "breakfast", ["Something light for breakfast", "Masala dosa under 200", "Idli sambar, mild"]
    elif 11 <= h < 16:
        slot, chips = "lunch", ["A quick lunch under 300", "Spicy biryani, arrives in 30 min", "Light healthy lunch"]
    elif 16 <= h < 19:
        slot, chips = "snack", ["Street food snack", "Something sweet under 150", "Chaat and a dessert"]
    else:
        slot, chips = "dinner", ["Dinner under 350", "Something spicy, arrives in 30 minutes", "Surprise me with a dessert"]
    if user["diet"] in ("veg", "jain"):
        chips = [c.replace("biryani", "paneer biryani") for c in chips]
    u = svc.usuals(user)
    return {"slot": slot, "chips": chips, "usual": u}
