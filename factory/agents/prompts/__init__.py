"""Versioned prompt files. Each file starts with a `version:` header, then `---`, then the
prompt. `_shared.md` holds the rules every agent gets once."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from factory.core.errors import ConfigError
from factory.core.paths import safe_join

PROMPTS_DIR = Path(__file__).resolve().parent
SHARED = "_shared"
_HEADER_RE = re.compile(r"\Aversion:[ \t]*(?P<version>[A-Za-z0-9._-]+)[ \t]*\r?\n---[ \t]*\r?\n")


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    text: str


@lru_cache(maxsize=64)
def _load(path: Path, mtime_ns: int) -> Prompt:
    del mtime_ns  # part of the cache key only: an edited file is read again
    raw = path.read_text(encoding="utf-8")
    match = _HEADER_RE.match(raw)
    if not match:
        raise ConfigError(f"prompt {path.name} has no 'version:' header")
    return Prompt(name=path.stem, version=match.group("version"),
                  text=raw[match.end():].strip())


def load_prompt(name: str) -> Prompt:
    path = safe_join(PROMPTS_DIR, f"{name}.md")
    if not path.is_file():
        raise ConfigError(f"missing prompt file {name}.md")
    return _load(path, path.stat().st_mtime_ns)


def system_prompt(name: str) -> tuple[str, str]:
    """The system text (shared rules once, then the agent's prompt) and the combined
    version sent with every call, e.g. `developer@1+_shared@1`."""
    shared, own = load_prompt(SHARED), load_prompt(name)
    return (f"{shared.text}\n\n{own.text}",
            f"{own.name}@{own.version}+{shared.name}@{shared.version}")


def prompt_names() -> list[str]:
    return sorted(p.stem for p in PROMPTS_DIR.glob("*.md"))


__all__ = ["PROMPTS_DIR", "SHARED", "Prompt", "load_prompt", "prompt_names", "system_prompt"]
