from app.routers.auth import router as auth_router
from app.routers.protected import router as protected_router
from app.routers.scan import router as scan_router
from app.routers.donations import router as donations_router
from app.routers.stats import router as stats_router
from app.routers.chat import router as chat_router

__all__ = [
    "auth_router",
    "protected_router",
    "scan_router",
    "donations_router",
    "stats_router",
    "chat_router",
]
