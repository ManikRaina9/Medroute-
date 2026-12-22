from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.database import engine, Base
import app.models  # Ensures all models are registered with Base.metadata
from app.routers import (
    auth_router,
    admin_router,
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

# Configure CORS from environment variable
cors_origins = settings.cors_origins_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials="*" not in cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(auth_router)
app.include_router(admin_router)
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
