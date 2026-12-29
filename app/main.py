import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError

from app.api.admin import router as admin_router
from app.api.agent import router as agent_router
from app.api.agent_runs import router as agent_runs_router
from app.api.approvals import router as approvals_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.evaluations import router as evaluations_router
from app.api.knowledge import router as knowledge_router
from app.api.llm_config import router as llm_config_router
from app.api.observability import router as observability_router
from app.api.overview import router as overview_router
from app.api.pricing import router as pricing_router
from app.api.replies import router as replies_router
from app.api.tickets import router as tickets_router
from app.api.mcp import router as mcp_router
from app.api.messages import router as messages_router
from app.api.notes import router as notes_router
from app.api.dependencies import get_vectors
from app.core.chroma import chroma
from app.core.database import SessionLocal, engine
from app.core.exceptions import RateLimitExceededError, VectorStoreError
from app.core.migrations import init_database
from app.models import activity as _activity_model  # noqa: F401  (registers ticket messages and history)
from app.models import knowledge as _knowledge_model  # noqa: F401  (registers knowledge tables)
from app.models import llm_config as _llm_config_model  # noqa: F401  (registers the LLM config table)
from app.models import pricing as _pricing_model  # noqa: F401  (registers the model prices table)
from app.models import reply as _reply_model  # noqa: F401  (registers the reply drafts table)
from app.models import ticket as _ticket_model  # noqa: F401  (registers the Ticket table)
from app.models import user as _user_model  # noqa: F401  (registers the users table)
from app.models import workflow as _workflow_model  # noqa: F401  (registers the workflow runs table)
from app.models import note as _note_model  # noqa: F401  (registers the internal notes table)
from app.models import trace as _trace_model  # noqa: F401  (registers trace and evaluation tables)
from app.repositories.knowledge_repository import KnowledgeRepository
from app.workflows.checkpoints import get_checkpointer

logger = logging.getLogger(__name__)

# The web page lives in the project's "frontend" folder, next to "app".
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
# Windows can map .js to text/plain, and browsers then refuse to run the page scripts.
mimetypes.add_type("text/javascript", ".js")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create any missing tables and upgrade older ones when the server starts.
    init_database(engine)
    # Create the workflow's checkpoint tables now, not on the first request. PostgreSQL builds their
    # indexes only after every open transaction ends, so a request that did this would wait for itself.
    get_checkpointer()
    check_vectors()
    yield
    chroma.close()


def check_vectors() -> None:
    """Open ChromaDB now, and say when it does not match the documents. The app also starts without it."""
    try:
        with SessionLocal() as db:
            missing = KnowledgeRepository(db).chunk_ids() - get_vectors().stored().keys()
    except VectorStoreError as exc:
        logger.warning("Searches use only keywords: %s", exc)
        return
    if missing:
        logger.warning(
            "%d knowledge chunks have no vector. Stop the app and run: python scripts/migrate_to_chroma.py", len(missing)
        )


app = FastAPI(
    title="AI Customer Support Ticket System",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(request: Request, exc: SQLAlchemyError):
    # Hide database details from the client; log them on the server instead.
    return JSONResponse(status_code=500, content={"detail": "A database error occurred"})


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception):
    # The server still logs the error. The client gets JSON, like for every other error.
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server"})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    # Leave out the rejected input: FastAPI would send it back, and it can hold an API key.
    errors = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.exception_handler(RateLimitExceededError)
async def rate_limit_handler(request: Request, exc: RateLimitExceededError):
    return JSONResponse(
        status_code=429,
        content={"detail": str(exc)},
        headers={"Retry-After": str(exc.retry_after_seconds)},
    )


app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(agent_router)
app.include_router(overview_router)
app.include_router(tickets_router)
app.include_router(messages_router)
app.include_router(agent_runs_router)
app.include_router(approvals_router)
app.include_router(mcp_router)
app.include_router(chat_router)
app.include_router(notes_router)
app.include_router(replies_router)
app.include_router(llm_config_router)
app.include_router(pricing_router)
app.include_router(knowledge_router)
app.include_router(observability_router)
app.include_router(evaluations_router)

# Serve the web page at "/". This is added last, so the /api routes are checked first.
class FrontendFiles(StaticFiles):
    """Makes the browser check for a newer file on every load.

    Without this it may keep an old script after an update, and a page with mixed versions does not start.
    Unchanged files are still not downloaded again (304).
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/", FrontendFiles(directory=FRONTEND_DIR, html=True), name="frontend")
