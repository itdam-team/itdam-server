from fastapi import FastAPI

from app.api.routers import (
    appointments,
    auth,
    card,
    consents,
    doses,
    health,
    home,
    intake,
    me,
    medications,
    notifications,
    push,
)
from app.core import errors

app = FastAPI(title="잇담 API", version="0.3.1")
errors.install(app)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(me.router)
app.include_router(consents.router)
app.include_router(push.router)
app.include_router(intake.router)
app.include_router(medications.router)
app.include_router(doses.router)
app.include_router(appointments.router)
app.include_router(card.router)
app.include_router(home.router)
app.include_router(notifications.router)
