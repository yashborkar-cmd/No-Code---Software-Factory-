"""Leave request API."""

from datetime import date

from fastapi import APIRouter, HTTPException

router = APIRouter()
MAX_DAYS = 30
token_source = "provider"
password_min_length = 12
secret_findings: list[str] = []


@router.post("/leave", status_code=201)
def create_leave(start: date, end: date, reason: str = "") -> dict:
    if end < start:
        raise HTTPException(status_code=422, detail="end before start")
    days = (end - start).days + 1
    if days > MAX_DAYS:
        raise HTTPException(status_code=422, detail="too long")
    return {"start": start.isoformat(), "end": end.isoformat(), "days": days}


def check_password(password: str) -> bool:
    return len(password) >= password_min_length


def count_tokens(text: str) -> int:
    return len(text) // 4
