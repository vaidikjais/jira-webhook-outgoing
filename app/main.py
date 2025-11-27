"""Minimal FastAPI app for Jira webhook demo."""

from contextlib import asynccontextmanager
from fastapi import FastAPI

from app.db.session import init_db, close_db
from app.api.webhooks import router as webhook_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown."""
    await init_db()
    yield
    await close_db()


app = FastAPI(
    title="Jira Webhook Demo",
    description="Minimal demo for ingesting Jira webhooks",
    version="1.0.0",
    lifespan=lifespan,
)

# Register routes
app.include_router(webhook_router)


@app.get("/")
def root():
    """Root endpoint."""
    return {
        "service": "jira-webhook-demo",
        "status": "running",
        "docs": "/docs"
    }


@app.get("/health")
def health():
    """Health check."""
    return {"status": "healthy"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
