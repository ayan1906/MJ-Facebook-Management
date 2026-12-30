from fastapi import APIRouter

from app.api.v1 import (
    ai,
    analytics,
    announcements,
    auth,
    billing,
    comments,
    customers,
    dashboard,
    health,
    knowledge,
    logs,
    messenger,
    pages,
    scheduled_posts,
    settings,
    tasks,
    team,
    webhooks,
    workspaces,
)
from app.api.v1.admin.router import admin_router

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(billing.router)
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(analytics.router)
api_v1_router.include_router(announcements.router)
api_v1_router.include_router(workspaces.router)
api_v1_router.include_router(pages.router)
api_v1_router.include_router(scheduled_posts.router)
api_v1_router.include_router(comments.router)
api_v1_router.include_router(customers.router)
api_v1_router.include_router(messenger.router)
api_v1_router.include_router(knowledge.router)
api_v1_router.include_router(settings.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(team.router)
api_v1_router.include_router(logs.router)
api_v1_router.include_router(ai.router)
api_v1_router.include_router(webhooks.router)
api_v1_router.include_router(admin_router)
