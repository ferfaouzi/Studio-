from fastapi import APIRouter

from app.api.v1 import admin, devices, projects

api_router = APIRouter()
api_router.include_router(admin.router)
api_router.include_router(devices.router)
api_router.include_router(projects.router)
