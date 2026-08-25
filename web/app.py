"""FastAPI application exposing RemoteRecruiterAI as a web chat.

Endpoints
---------
- ``GET /``                    serve the chat UI (``web/static/index.html``).
- ``GET /static/{path}``       static assets (JS/CSS).
- ``POST /api/upload``         accept a CV/PDF upload, return an upload token.
- ``WS  /ws/chat``             the chat: receives ``start`` / ``decision``
  messages and streams progress, drafts, and the final report back.

The compiled LangGraph pipeline is built once (per process) and shared across
connections; each WebSocket session gets its own ``thread_id`` so checkpoints
remain isolated per conversation.
"""

from __future__ import annotations

import logging
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv
from fastapi import FastAPI, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from core.llm_gateway import get_llm
from graph.workflow import build_graph
from web.streaming import PROGRESS_STAGES, stream_initial, stream_resume

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "web" / "static"
UPLOADS_DIR = BASE_DIR / "uploads"

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md", ".text"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Build the graph and warm the LLM once at startup."""
    load_dotenv()
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

    # Fail fast on a missing LLM provider so the problem surfaces at startup
    # rather than on the first chat message (mirrors main.py).
    get_llm()

    app.state.graph = build_graph()
    app.state.uploads: Dict[str, Path] = {}
    logger.info("RemoteRecruiterAI web app ready.")
    yield


app = FastAPI(title="RemoteRecruiterAI", lifespan=lifespan)


@app.get("/")
async def index() -> FileResponse:
    """Serve the single-page chat UI."""
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/api/stages")
async def stages() -> JSONResponse:
    """Return the ordered progress stages so the UI can build its stepper."""
    return JSONResponse({"stages": PROGRESS_STAGES})


@app.post("/api/upload")
async def upload(request: Request, file: UploadFile) -> JSONResponse:
    """Accept a CV/PDF upload and return a token for the chat to reference.

    The file is written to ``uploads/`` under a random, extension-validated
    name (never the client-provided filename) to prevent path traversal, then
    registered in ``app.state.uploads`` so the WebSocket handler can resolve
    the token to a safe filesystem path.
    """
    filename = file.filename or "upload"
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        return JSONResponse(
            {"error": f"Unsupported file type '{suffix}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}"},
            status_code=400,
        )

    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        return JSONResponse(
            {"error": f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit."},
            status_code=413,
        )

    token = uuid.uuid4().hex
    dest = UPLOADS_DIR / f"{token}{suffix}"
    dest.write_bytes(data)

    request.app.state.uploads[token] = dest
    logger.info("Stored upload %s (%d bytes) at %s", filename, len(data), dest)

    return JSONResponse({"token": token, "original_name": filename})


async def _resolve_input(websocket: WebSocket, message: Dict[str, Any]) -> str:
    """Resolve the ``start`` message into a ``user_input`` string.

    A ``token`` references a previously uploaded file (resolved through the
    app's upload registry to a safe path). Otherwise the raw ``input`` field is
    used directly (a profile URL, or an empty string for the sample profile).
    """
    token = message.get("token")
    if token:
        path = websocket.app.state.uploads.get(token)
        if path is None:
            raise ValueError(f"Unknown upload token: {token}")
        return str(path)

    return str(message.get("input", "") or "").strip()


async def _handle_connection(websocket: WebSocket, graph: Any) -> None:
    """Drive a single chat session over the WebSocket.

    The protocol is request/response over a persistent socket:

    * client -> ``{"type": "start", "input": <url-or-empty>, "token": <optional>}``
    * client -> ``{"type": "decision", "decision": <APPROVE|EDIT|REJECT>, "note": <optional>}``

    and the server streams event dicts (see ``web.streaming``) in between.
    """
    session_id = uuid.uuid4().hex[:12]
    thread_id = f"web-{session_id}-1"
    await websocket.accept()
    await websocket.send_json(
        {"type": "hello", "session": session_id, "stages": PROGRESS_STAGES}
    )

    try:
        while True:
            message = await websocket.receive_json()
            mtype = message.get("type")

            if mtype == "start":
                user_input = await _resolve_input(websocket, message)
                await websocket.send_json(
                    {"type": "info", "message": f"Starting run for: {user_input or 'sample profile'}"}
                )
                async for event in stream_initial(graph, user_input, thread_id):
                    await websocket.send_json(event)
                    if event["type"] in ("drafts", "done", "error"):
                        break

            elif mtype == "decision":
                decision = {
                    "decision": str(message.get("decision", "")).strip().upper(),
                    "note": str(message.get("note", "")).strip(),
                }
                async for event in stream_resume(graph, decision, thread_id):
                    await websocket.send_json(event)
                    if event["type"] in ("drafts", "done", "error"):
                        break

            else:
                await websocket.send_json(
                    {"type": "error", "message": f"Unknown message type: {mtype!r}"}
                )
    except WebSocketDisconnect:
        logger.info("Chat session %s disconnected.", session_id)
    except Exception as exc:  # noqa: BLE001 - report and close cleanly
        logger.exception("Chat session %s failed", session_id)
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:  # noqa: BLE001 - socket may already be closed
            pass


@app.websocket("/ws/chat")
async def chat(websocket: WebSocket) -> None:
    """WebSocket chat endpoint."""
    await _handle_connection(websocket, websocket.app.state.graph)


def _run() -> None:
    """Launch the dev server, honouring ``WEB_HOST`` / ``WEB_PORT``.

    Prefer ``WEB_PORT`` (default 8080) over the well-known 8000, which is
    commonly occupied by other services.
    """
    import uvicorn

    host = os.getenv("WEB_HOST", "0.0.0.0")
    port = int(os.getenv("WEB_PORT", "8080"))
    uvicorn.run("web.app:app", host=host, port=port)


if __name__ == "__main__":
    _run()


