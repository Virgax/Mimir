"""Local HTTP API and web UI. Bound to loopback, bearer-token protected.

Extra protection against a web page in the user's browser reaching this port:
- Host header must be the loopback address and port we listen on (blocks DNS rebinding).
- Requests carrying an Origin must come from that same origin (blocks cross-site POSTs).
- The token is passed to the UI in the URL fragment, which browsers never send to servers.
"""

from __future__ import annotations

import hmac
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, ValidationError

from mimir import __version__
from mimir.agents.core_tools import category_tier
from mimir.agents.definitions import AgentDefinition
from mimir.core import Mimir
from mimir.runtime.approvals import TrustError


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None


class DecisionIn(BaseModel):
    approve: bool


class TrustIn(BaseModel):
    trusted: bool


class EnabledIn(BaseModel):
    enabled: bool


class RunIn(BaseModel):
    task: str | None = Field(default=None, max_length=4000)


def _ui_dir() -> Path:
    repo_ui = Path(__file__).resolve().parents[3] / "ui"
    if repo_ui.is_dir():
        return repo_ui
    return Path(str(resources.files("mimir") / "_ui"))


def create_app(mimir: Mimir, token: str, *, start_scheduler: bool = True) -> FastAPI:
    port = mimir.cfg.service.port
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
    allowed_origins = {f"http://{h}" for h in allowed_hosts}

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await mimir.load_connectors()
        if start_scheduler:
            mimir.scheduler.start()
        mimir.audit.record("system", "service.started", "ok", detail={"version": __version__})
        yield
        mimir.audit.record("system", "service.stopped", "ok")
        await mimir.aclose()

    app = FastAPI(title="Mimir", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request,
                    call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        host = request.headers.get("host", "")
        if host not in allowed_hosts:
            return JSONResponse({"detail": "bad host"}, status_code=421)
        origin = request.headers.get("origin")
        if origin is not None and origin not in allowed_origins:
            return JSONResponse({"detail": "bad origin"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self';"
            " img-src 'self' data:; frame-ancestors 'none'")
        return response

    def auth(request: Request) -> None:
        header = request.headers.get("authorization", "")
        scheme, _, supplied = header.partition(" ")
        if scheme != "Bearer" or not supplied or not hmac.compare_digest(supplied.strip(), token):
            raise HTTPException(status_code=401, detail="unauthorized")

    api = [Depends(auth)]

    # ---- UI -------------------------------------------------------------------------

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(_ui_dir() / "index.html")

    @app.get("/ui/{name}", include_in_schema=False)
    async def ui_asset(name: str) -> FileResponse:
        if name not in {"app.js", "style.css"}:
            raise HTTPException(404)
        return FileResponse(_ui_dir() / name)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    # ---- chat and approvals -----------------------------------------------------------

    @app.post("/api/chat", dependencies=api)
    async def chat(body: ChatIn) -> dict[str, Any]:
        reply = await mimir.chat(body.message, body.conversation_id)
        return reply.to_dict()

    @app.delete("/api/conversations/{conversation_id}", dependencies=api)
    async def forget(conversation_id: str) -> dict[str, str]:
        mimir.forget_conversation(conversation_id)
        return {"status": "forgotten"}

    @app.get("/api/approvals", dependencies=api)
    async def approvals() -> list[dict[str, Any]]:
        return [a.__dict__ for a in mimir.policy.pending()]

    @app.post("/api/approvals/{approval_id}", dependencies=api)
    async def decide(approval_id: str, body: DecisionIn) -> dict[str, Any]:
        try:
            outcome = await mimir.decide(approval_id, body.approve)
        except KeyError as exc:
            raise HTTPException(404, "no such approval") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return outcome.to_dict()

    # ---- trust ------------------------------------------------------------------------

    @app.get("/api/trust", dependencies=api)
    async def trust() -> dict[str, Any]:
        return {
            "threshold": mimir.policy.trust_threshold,
            "categories": [s.__dict__ for s in mimir.policy.all_trust()],
            "prompts": [p.__dict__ for p in mimir.policy.pending_trust_prompts()],
        }

    @app.post("/api/trust/{category}", dependencies=api)
    async def set_trust(category: str, body: TrustIn) -> dict[str, Any]:
        try:
            tier = category_tier(mimir.registry, category)
            state = mimir.policy.set_trusted(category, tier, body.trusted)
        except TrustError as exc:
            raise HTTPException(400, str(exc)) from exc
        return state.__dict__

    @app.post("/api/trust/{category}/decline", dependencies=api)
    async def decline_trust(category: str) -> dict[str, str]:
        mimir.policy.decline_trust(category)
        return {"status": "will keep asking"}

    # ---- agents -----------------------------------------------------------------------

    @app.get("/api/agents", dependencies=api)
    async def agents() -> list[dict[str, Any]]:
        next_runs = mimir.scheduler.next_runs()
        return [{**d.model_dump(mode="json"), "enabled": enabled, "builtin": builtin,
                 "next_run": next_runs.get(d.id)} for d, enabled, builtin in mimir.agents.list()]

    @app.post("/api/agents", dependencies=api)
    async def create_agent(body: dict[str, Any]) -> dict[str, Any]:
        """Direct creation from the UI form: the user is the one submitting, so no approval."""
        try:
            definition = AgentDefinition.model_validate(body)
            unknown = [t for t in definition.tools if mimir.registry.get(t) is None]
            if unknown:
                raise HTTPException(400, f"unknown tools: {unknown}")
            mimir.agents.create(definition)
        except (ValidationError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        mimir.scheduler.sync()
        return definition.model_dump(mode="json")

    @app.post("/api/agents/{agent_id}/enabled", dependencies=api)
    async def enable_agent(agent_id: str, body: EnabledIn) -> dict[str, str]:
        try:
            mimir.agents.set_enabled(agent_id, body.enabled)
        except KeyError as exc:
            raise HTTPException(404, "no such agent") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        mimir.scheduler.sync()
        return {"status": "ok"}

    @app.post("/api/agents/{agent_id}/run", dependencies=api)
    async def run_agent(agent_id: str, body: RunIn) -> dict[str, Any]:
        try:
            outcome = await mimir.run_agent_now(agent_id, body.task)
        except KeyError as exc:
            raise HTTPException(404, "no such agent") from exc
        return outcome.to_dict()

    @app.delete("/api/agents/{agent_id}", dependencies=api)
    async def delete_agent(agent_id: str) -> dict[str, str]:
        try:
            mimir.agents.delete(agent_id)
        except KeyError as exc:
            raise HTTPException(404, "no such agent") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        mimir.scheduler.sync()
        return {"status": "deleted"}

    @app.get("/api/requests", dependencies=api)
    async def requests() -> dict[str, Any]:
        if mimir.improve is None:
            return {"enabled": False, "requests": []}
        return {"enabled": True, "requests": mimir.improve.all()}

    @app.post("/api/requests/sync", dependencies=api)
    async def requests_sync() -> dict[str, Any]:
        if mimir.improve is None:
            raise HTTPException(404, "improvement requests are not configured")
        try:
            changed = await mimir.improve.sync()
        except Exception as exc:
            raise HTTPException(502, f"could not reach GitHub: {type(exc).__name__}") from exc
        return {"changed": changed, "requests": mimir.improve.all()}

    @app.post("/api/requests/seen", dependencies=api)
    async def requests_seen() -> dict[str, str]:
        if mimir.improve is not None:
            mimir.improve.mark_seen()
        return {"status": "ok"}

    @app.get("/api/skills", dependencies=api)
    async def skills() -> dict[str, Any]:
        if mimir.skills is None:
            return {"enabled": False, "skills": [], "errors": {}}
        mimir.skills.reload()
        return {"enabled": True, "errors": mimir.skills.errors, "skills": [
            {"name": s.name, "description": s.description, "source": s.source,
             "license": s.license, "has_scripts": s.has_scripts}
            for s in mimir.skills.all()]}

    @app.get("/api/connectors", dependencies=api)
    async def connectors() -> dict[str, Any]:
        return mimir.connector_status

    @app.get("/api/tools", dependencies=api)
    async def tools() -> list[dict[str, Any]]:
        return [{"name": t.name, "description": t.description, "tier": int(t.tier),
                 "category": t.category} for t in mimir.registry.all()]

    # ---- activity and audit ---------------------------------------------------------------

    @app.get("/api/runs", dependencies=api)
    async def runs() -> list[dict[str, Any]]:
        return mimir.recent_runs()

    @app.get("/api/audit", dependencies=api)
    async def audit(limit: int = 200, before: int | None = None) -> dict[str, Any]:
        ok, bad = mimir.audit.verify()
        return {"chain_ok": ok, "first_bad_seq": bad,
                "entries": [e.__dict__ for e in mimir.audit.entries(min(limit, 1000), before)]}

    return app
