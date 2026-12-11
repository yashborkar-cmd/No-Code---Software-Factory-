"""Cache of deterministic LLM responses, keyed by M01's request hash.

Callers store only redacted content (the gateway redacts before caching).
"""

from __future__ import annotations

from factory.schemas.common import utcnow
from factory.schemas.llm import LLMResponse
from factory.storage.db import dt_to_str, transaction
from factory.storage.repos.base import Repo


class CacheRepo(Repo):
    def get(self, key: str) -> LLMResponse | None:
        """Return the cached response (and count the hit), or None."""
        with transaction(self.conn):
            row = self.conn.execute("SELECT response FROM llm_cache WHERE key = ?",
                                    (key,)).fetchone()
            if row is None:
                return None
            self.conn.execute("UPDATE llm_cache SET hits = hits + 1 WHERE key = ?", (key,))
        return LLMResponse.model_validate_json(row["response"])

    def put(self, key: str, response: LLMResponse) -> None:
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO llm_cache (key, response, hits, created_at) VALUES (?,?,0,?) "
                "ON CONFLICT (key) DO UPDATE SET response = excluded.response",
                (key, response.model_dump_json(), dt_to_str(utcnow())))

    def hits(self, key: str) -> int:
        row = self.conn.execute("SELECT hits FROM llm_cache WHERE key = ?", (key,)).fetchone()
        return row["hits"] if row else 0

    def clear(self) -> int:
        with transaction(self.conn):
            return self.conn.execute("DELETE FROM llm_cache").rowcount
