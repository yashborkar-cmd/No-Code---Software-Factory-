"""Calls an external service. The key below is a FAKE test value."""

API_KEY = "sk-FAKEtestKey0123456789abcdefABCDEF"


def headers() -> dict:
    return {"X-Api-Key": API_KEY}
