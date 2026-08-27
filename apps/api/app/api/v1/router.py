from fastapi import APIRouter

from app.api.v1 import (
    auth,
    credits,
    feedback,
    generations,
    integrations,
    listening,
    playlists,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(credits.router)
api_router.include_router(feedback.router)
api_router.include_router(generations.router)
api_router.include_router(integrations.router)
api_router.include_router(listening.router)
api_router.include_router(playlists.router)
