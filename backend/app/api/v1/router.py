from fastapi import APIRouter

from app.api.v1 import admin, assistant, devices, execution, models_api, projects, providers

api_router = APIRouter()
api_router.include_router(admin.router)
api_router.include_router(devices.router)
api_router.include_router(projects.router)
api_router.include_router(providers.router)
api_router.include_router(models_api.router)
api_router.include_router(assistant.router)
api_router.include_router(execution.router)
