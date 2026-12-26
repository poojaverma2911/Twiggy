"""FastAPI application: Commerce API + MCP endpoint (/mcp) + Genie chat + static frontend."""
from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import config, db, seed
from . import services as svc
from .mcp_server import build_mcp_asgi, mcp

mcp_asgi = build_mcp_asgi()


async def _simulator() -> None:
    """Background order simulator: advances every active order along the lifecycle."""
    while True:
        try:
            svc.advance_all_active()
        except Exception as e:  # never let the loop die
            print("simulator error", e)
        await asyncio.sleep(1)


DEMO_EMAIL, DEMO_PASSWORD = "demo@twiggy.dev", "twiggy-demo-123"


def _ensure_demo_user() -> None:
    """A documented test login for reviewers (veg, peanut allergy, Bengaluru)."""
    if not db.one("SELECT 1 FROM users WHERE email=?", DEMO_EMAIL):
        svc.create_user(email=DEMO_EMAIL, password=DEMO_PASSWORD, name="Demo", diet="veg", allergens=["peanut"],
                        city="Bengaluru", address="12, 4th Cross, Indiranagar, Bengaluru", budget=500)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    seed.seed()
    _ensure_demo_user()
    task = asyncio.create_task(_simulator())
    async with mcp.session_manager.run():
        yield
    task.cancel()


app = FastAPI(title="Twiggy Commerce API", version="1.0.0", lifespan=lifespan,
              description="Commerce API + MCP server + Genie agent for Twiggy food delivery.")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["*"])


@app.exception_handler(svc.TwiggyError)
async def twiggy_error_handler(_: Request, e: svc.TwiggyError):
    status = {"BAD_CREDENTIALS": 401, "ORDER_NOT_FOUND": 404, "RESTAURANT_NOT_FOUND": 404, "DISH_NOT_FOUND": 404,
              "EMAIL_TAKEN": 409, "CART_CHANGED": 409, "CONFIRMATION_ALREADY_USED": 409}.get(e.code, 422)
    return JSONResponse({"error": e.as_dict()}, status_code=status)


# ------------------------------------------------------------------ auth dependency
def current_user(authorization: str | None = Header(default=None)) -> dict:
    token = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else None
    user = svc.authenticate_token(token)
    if not user:
        raise HTTPException(401, "Missing or invalid bearer token", headers={"WWW-Authenticate": "Bearer"})
    return user


_hits: dict[str, deque] = defaultdict(deque)


def _rate_limit(key: str, limit: int, per_seconds: int = 60) -> None:
    q, now = _hits[key], time.time()
    while q and q[0] < now - per_seconds:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many requests, slow down")
    q.append(now)


# ------------------------------------------------------------------ models
class Profile(BaseModel):
    diet: str = "nonveg"
    allergens: list[str] = []
    city: str = "Bengaluru"
    address: str = ""
    budget: int = Field(default=500, gt=0)


class SignupBody(Profile):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(default="Foodie", max_length=60)


class LoginBody(BaseModel):
    email: str
    password: str


class ProfileUpdate(BaseModel):
    name: Optional[str] = None
    diet: Optional[str] = None
    allergens: Optional[list[str]] = None
    city: Optional[str] = None
    address: Optional[str] = None
    budget: Optional[int] = Field(default=None, gt=0)


class EvalProfile(BaseModel):
    diet: str = "nonveg"
    allergens: list[str] = []
    city: str = "Bengaluru"
    budget: int = 500


class AddBody(BaseModel):
    dish_id: str
    quantity: int = 1
    mode: Literal["add", "set"] = "add"
    replace_cart: bool = False


class PreviewBody(BaseModel):
    budget: Optional[int] = None


class PlaceBody(BaseModel):
    confirmation_id: str
    acknowledge_high_value: bool = False
    acknowledge_over_budget: bool = False


def _bad(e: ValueError):
    raise HTTPException(422, str(e))


# ------------------------------------------------------------------ health / auth
@app.get("/api/health")
def health():
    return {"ok": True, "restaurants": db.one("SELECT COUNT(*) c FROM restaurants")["c"],
            "genie_llm": "gemini" if config.GEMINI_API_KEY else "offline-rules"}


@app.post("/api/auth/signup", status_code=201)
def signup(body: SignupBody, request: Request):
    _rate_limit("signup:" + (request.client.host if request.client else "?"), 20)
    try:
        user = svc.create_user(email=body.email, password=body.password, name=body.name, diet=body.diet,
                               allergens=body.allergens, city=body.city, address=body.address, budget=body.budget)
    except ValueError as e:
        _bad(e)
    return {"token": svc.issue_token(user["id"]), "user": user}


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request):
    _rate_limit("login:" + (request.client.host if request.client else "?"), 30)
    user, token = svc.login(body.email, body.password)
    return {"token": token, "user": user}


@app.get("/api/me")
def me(user: dict = Depends(current_user)):
    return {"user": user, "usual": svc.usuals(user)}


@app.put("/api/me")
def update_me(body: ProfileUpdate, user: dict = Depends(current_user)):
    try:
        return {"user": svc.update_profile(user["id"], **body.model_dump(exclude_none=True))}
    except ValueError as e:
        _bad(e)


@app.post("/api/eval/token")
def eval_token(body: EvalProfile, request: Request):
    """Contract endpoint: creates a fresh user with this profile and returns a bearer token (also valid for /mcp)."""
    if not config.EVAL_TOKEN_ENABLED:
        raise HTTPException(404, "Not found")
    _rate_limit("eval:" + (request.client.host if request.client else "?"), 300)
    try:
        user = svc.create_user(name="Eval user", diet=body.diet, allergens=body.allergens, city=body.city,
                               budget=body.budget, is_eval=True)
    except ValueError as e:
        _bad(e)
    return {"token": svc.issue_token(user["id"], kind="eval")}


# ------------------------------------------------------------------ commerce
@app.get("/api/restaurants")
def api_search(q: Optional[str] = None, cuisine: Optional[str] = None, city: Optional[str] = None, veg: bool = False,
               max_price: Optional[int] = None, min_rating: Optional[float] = None, max_eta: Optional[int] = None,
               min_spice: Optional[int] = None, max_spice: Optional[int] = None, include_closed: bool = False,
               sort_by: str = "relevance", limit: int = 10, user: dict = Depends(current_user)):
    return svc.search_restaurants(user, query=q, cuisine=cuisine, city=city, veg_only=veg, max_price=max_price,
                                  min_rating=min_rating, max_eta_minutes=max_eta, min_spice=min_spice, max_spice=max_spice,
                                  include_closed=include_closed, sort_by=sort_by, limit=limit)


@app.get("/api/restaurants/{rid}/menu")
def api_menu(rid: str, veg: bool = False, max_price: Optional[int] = None, show_unsafe: bool = False,
             user: dict = Depends(current_user)):
    return svc.get_menu(user, rid, veg_only=veg, max_price=max_price, hide_unsafe=not show_unsafe)


@app.get("/api/cart")
def api_cart(user: dict = Depends(current_user)):
    return svc.view_cart(user)


@app.post("/api/cart/items")
def api_add(body: AddBody, user: dict = Depends(current_user)):
    return svc.add_to_cart(user, body.dish_id, body.quantity, mode=body.mode, replace_cart=body.replace_cart)


@app.delete("/api/cart")
def api_clear(user: dict = Depends(current_user)):
    return svc.clear_cart(user)


@app.post("/api/orders/preview")
def api_preview(body: PreviewBody, user: dict = Depends(current_user)):
    return svc.preview_order(user, body.budget)


@app.post("/api/orders", status_code=201)
def api_place(body: PlaceBody, user: dict = Depends(current_user)):
    return svc.place_order(user, body.confirmation_id, acknowledge_high_value=body.acknowledge_high_value,
                           acknowledge_over_budget=body.acknowledge_over_budget)


@app.get("/api/orders")
def api_orders(user: dict = Depends(current_user)):
    return {"orders": svc.list_orders(user)}


@app.get("/api/orders/{oid}")
def api_order(oid: str, user: dict = Depends(current_user)):
    return svc.track_order(user, oid)


@app.post("/api/orders/{oid}/cancel")
def api_cancel(oid: str, user: dict = Depends(current_user)):
    return svc.cancel_order(user, oid)


@app.get("/api/orders/{oid}/stream")
async def api_order_stream(oid: str, request: Request, user: dict = Depends(current_user)):
    """G3: live tracking over Server-Sent Events. Emits an event whenever the status changes."""
    svc.track_order(user, oid)  # 404 if not yours

    async def gen():
        last = None
        while True:
            if await request.is_disconnected():
                return
            o = svc.track_order(user, oid)
            sig = (o["status"], o["eta_remaining_minutes"])
            if sig != last:
                last = sig
                yield f"event: order\ndata: {json.dumps(o)}\n\n"
            if o["status"] in ("DELIVERED", "CANCELLED"):
                yield "event: done\ndata: {}\n\n"
                return
            await asyncio.sleep(1)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ genie
from .genie.routes import router as genie_router  # noqa: E402

app.include_router(genie_router)

# ------------------------------------------------------------------ static frontend (single-URL deploy)
_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if _DIST.exists():
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (_DIST / path).resolve()
        if path and f.is_file() and _DIST in f.parents:
            return FileResponse(f)
        return FileResponse(_DIST / "index.html")


class _Root:
    """Routes /mcp to the MCP ASGI app (no trailing-slash redirect) and everything else to FastAPI."""

    def __init__(self, fastapi_app, mcp_app):
        self.fastapi, self.mcp = fastapi_app, mcp_app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and scope["path"] in ("/mcp", "/mcp/"):
            scope = dict(scope, path="/", raw_path=b"/")
            return await self.mcp(scope, receive, send)
        return await self.fastapi(scope, receive, send)

    def __getattr__(self, name):  # lifespan etc.
        return getattr(self.fastapi, name)


application = _Root(app, mcp_asgi)
