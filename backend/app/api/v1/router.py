"""Central FastAPI v1 API router uniting all platform capabilities."""

from fastapi import APIRouter

from backend.app.api.v1.endpoints import (
    agents,
    auth,
    chat,
    code,
    debugging,
    deployment,
    generator,
    github,
    health,
    imports,
    intelligence,
    jobs,
    knowledge,
    organizations,
    projects,
    reports,
    security,
    testing,
    users,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(users.router)
api_v1_router.include_router(organizations.router)
api_v1_router.include_router(imports.router)
api_v1_router.include_router(projects.router)
api_v1_router.include_router(intelligence.router)
api_v1_router.include_router(jobs.router)
api_v1_router.include_router(knowledge.router)
api_v1_router.include_router(chat.router)
api_v1_router.include_router(agents.router)
api_v1_router.include_router(code.router)
api_v1_router.include_router(debugging.router)
api_v1_router.include_router(security.router)
api_v1_router.include_router(testing.router)
api_v1_router.include_router(github.router)
api_v1_router.include_router(deployment.router)
api_v1_router.include_router(generator.router)
api_v1_router.include_router(reports.router)
