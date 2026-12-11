"""Sample FastAPI app for M02 preview and smoke tests."""

from itertools import count

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Leave sample")
_ids = count(1)
_leaves: dict[int, dict] = {}


class LeaveIn(BaseModel):
    employee: str
    days: int


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/leaves", status_code=201)
def create_leave(leave: LeaveIn) -> dict:
    leave_id = next(_ids)
    _leaves[leave_id] = {"id": leave_id, **leave.model_dump()}
    return _leaves[leave_id]


@app.get("/leaves/{leave_id}")
def get_leave(leave_id: int) -> dict:
    if leave_id not in _leaves:
        raise HTTPException(status_code=404, detail="not found")
    return _leaves[leave_id]


@app.get("/leaves")
def list_leaves() -> list[dict]:
    return list(_leaves.values())
