from fastapi import FastAPI

from app.api.routers import health

app = FastAPI(title="잇담 API", version="0.3.1")

app.include_router(health.router)
