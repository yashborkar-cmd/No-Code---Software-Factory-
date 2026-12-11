"""Leave tracker API."""

from fastapi import FastAPI

from app.routers import leaves

app = FastAPI(title="Leave tracker")
app.include_router(leaves.router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
