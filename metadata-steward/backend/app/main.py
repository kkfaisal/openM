"""FastAPI application entrypoint."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import audit, ontology, proposals, rag, settings as settings_router, sources
from .config import settings
from .db import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    from .services import scheduler

    scheduler.start()
    yield
    from .services import rag as rag_service

    rag_service.close()


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description=(
        "Build and maintain an organisation-wide ontology: agents read your sources and "
        "propose concepts and relations, people review them, and each section is "
        "published as an Apache Ossie document."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (
    ontology.router,
    proposals.router,
    sources.router,
    rag.router,
    audit.router,
    settings_router.router,
):
    app.include_router(router)


@app.get("/")
def root() -> dict:
    return {"app": settings.app_name, "version": settings.version, "docs": "/docs"}


@app.get("/api/ping")
def ping() -> dict:
    return {"status": "ok"}
