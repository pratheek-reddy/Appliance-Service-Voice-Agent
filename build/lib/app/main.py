from fastapi import FastAPI

from app.api import cases, health
from app.config import settings

app = FastAPI(title=settings.app_name, version="0.1.0")
app.include_router(health.router)
app.include_router(cases.router, prefix=settings.api_prefix)
