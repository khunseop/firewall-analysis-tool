from fastapi import APIRouter, Depends
from app.api.api_v1.endpoints import (
    devices, firewall_sync, firewall_query, export, analysis, analysis_projects,
    websocket, sync_schedule, settings, notifications, deletion_workflow,
    users, policy_builder, health, system_import, access_control, wide_policy,
)
from app.api.api_v1.endpoints import auth
from app.core.auth import get_current_user

api_router = APIRouter()

# Public: auth endpoints (no authentication required)
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
# Public: 헬스체크 (모니터링 도구가 토큰 없이 호출)
api_router.include_router(health.router, tags=["health"])

# Protected: all other endpoints require a valid JWT
_auth = [Depends(get_current_user)]

api_router.include_router(devices.router, prefix="/devices", tags=["devices"], dependencies=_auth)
api_router.include_router(firewall_sync.router, prefix="/firewall", tags=["firewall-sync"], dependencies=_auth)
api_router.include_router(firewall_query.router, prefix="/firewall", tags=["firewall-query"], dependencies=_auth)
api_router.include_router(export.router, prefix="/firewall", tags=["export"], dependencies=_auth)
api_router.include_router(analysis.router, prefix="/analysis", tags=["analysis"], dependencies=_auth)
api_router.include_router(analysis_projects.router, prefix="/analysis/projects", tags=["analysis-projects"], dependencies=_auth)
api_router.include_router(websocket.router, tags=["websocket"])  # auth handled in-endpoint via query param
api_router.include_router(sync_schedule.router, prefix="/sync-schedules", tags=["sync-schedules"], dependencies=_auth)
api_router.include_router(settings.router, prefix="/settings", tags=["settings"], dependencies=_auth)
api_router.include_router(notifications.router, prefix="/notifications", tags=["notifications"], dependencies=_auth)
api_router.include_router(deletion_workflow.router, prefix="/deletion-workflow", tags=["deletion-workflow"], dependencies=_auth)
api_router.include_router(users.router, prefix="/users", tags=["users"], dependencies=_auth)
api_router.include_router(policy_builder.router, prefix="/policy-builder", tags=["policy-builder"], dependencies=_auth)
api_router.include_router(wide_policy.router, prefix="/wide-policy", tags=["wide-policy"], dependencies=_auth)
api_router.include_router(system_import.router, prefix="/system-import", tags=["system-import"], dependencies=_auth)
# 관리자 전용 (엔드포인트에서 require_admin)
api_router.include_router(access_control.router, prefix="/access-control", tags=["access-control"], dependencies=_auth)
