from fastapi import APIRouter, Depends

from app.api.v1.admin import (
    activity_logs,
    analytics,
    announcements,
    automations,
    billing,
    dashboard,
    pages,
    plans,
    settings,
    subscriptions,
    system,
    users,
    workspaces,
)
from app.core.security import require_super_admin

admin_router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(require_super_admin)],
)
admin_router.include_router(dashboard.router)
admin_router.include_router(users.router)
admin_router.include_router(workspaces.router)
admin_router.include_router(pages.router)
admin_router.include_router(automations.router)
admin_router.include_router(analytics.router)
admin_router.include_router(plans.router)
admin_router.include_router(subscriptions.router)
admin_router.include_router(billing.router)
admin_router.include_router(system.router)
admin_router.include_router(activity_logs.router)
admin_router.include_router(announcements.router)
admin_router.include_router(settings.router)
