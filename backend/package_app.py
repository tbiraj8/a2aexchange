"""One HTTP entry point for the packaged workspace dashboard and gateway."""

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.gateway import app as gateway, gateway_lifespan
from backend.main import ROOT

# Mounted applications do not run their own lifespan. Initialize the DB here.
app = FastAPI(lifespan=gateway_lifespan, openapi_url=None)
app.mount("/api", gateway)
app.mount("/", StaticFiles(directory=ROOT / "dashboard", html=True), name="dashboard")
