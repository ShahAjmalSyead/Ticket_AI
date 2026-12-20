from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError

from app.api.knowledge import router as knowledge_router
from app.api.llm_config import router as llm_config_router
from app.api.tickets import router as tickets_router
from app.core.database import Base, engine
from app.models import knowledge as _knowledge_model  # noqa: F401  (registers knowledge tables)
from app.models import llm_config as _llm_config_model  # noqa: F401  (registers the LLM config table)
from app.models import ticket as _ticket_model  # noqa: F401  (registers the Ticket table)

# The web page lives in the project's "frontend" folder, next to "app".
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create any missing tables when the server starts.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="AI Customer Support Ticket System",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(request: Request, exc: SQLAlchemyError):
    # Hide database details from the client; log them on the server instead.
    return JSONResponse(status_code=500, content={"detail": "A database error occurred"})


app.include_router(tickets_router)
app.include_router(llm_config_router)
app.include_router(knowledge_router)

# Serve the web page at "/". This is added last, so the /api routes are checked first.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
