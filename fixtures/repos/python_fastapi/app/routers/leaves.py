"""Leave request endpoints."""

from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services import LeaveService, calculate_balance

router = APIRouter()
_service = LeaveService()
_requests: dict[int, dict] = {}


class LeaveIn(BaseModel):
    employee_id: int
    start: date
    end: date


@router.get("/leaves")
def list_leaves() -> list[dict]:
    return list(_requests.values())


@router.post("/leaves", status_code=201)
def create_leave(leave: LeaveIn) -> dict:
    if leave.end < leave.start:
        raise HTTPException(status_code=422, detail="end before start")
    leave_id = len(_requests) + 1
    _requests[leave_id] = {"id": leave_id, "status": "pending", **leave.model_dump()}
    return _requests[leave_id]


@router.get("/leaves/{leave_id}")
def get_leave(leave_id: int) -> dict:
    if leave_id not in _requests:
        raise HTTPException(status_code=404, detail="not found")
    return _requests[leave_id]


@router.get("/balance/{used}")
def balance(used: int) -> dict:
    return {"remaining": calculate_balance(_service.allowance, used)}
