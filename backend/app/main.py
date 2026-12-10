from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.config import settings
from app.database import engine, Base
import app.models  # Ensures all models are registered with Base.metadata
from app.routers import (
    auth_router,
    protected_router,
    scan_router,
    donations_router,
    stats_router,
    chat_router,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create all tables on startup (works for SQLite and PostgreSQL)
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Backend API for MedRoute medicine donation platform",
    version="1.0.0",
    lifespan=lifespan,
)

# Include routers
app.include_router(auth_router)
app.include_router(protected_router)
app.include_router(scan_router)
app.include_router(donations_router)
app.include_router(stats_router)
app.include_router(chat_router)


@app.get("/", tags=["Health"])
def root():
    return {
        "status": "healthy",
        "app": settings.PROJECT_NAME,
        "environment": settings.ENVIRONMENT,
    }
