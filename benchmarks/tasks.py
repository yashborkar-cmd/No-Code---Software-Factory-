"""Benchmark task definitions: loaded and validated from `benchmarks/tasks.yaml`."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

ROOT = Path(__file__).resolve().parents[1]
TASKS_FILE = Path(__file__).with_name("tasks.yaml")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(Strict):
    kind: Literal["local", "new"]
    path: str | None = None


class Expect(Strict):
    route: str
    changed: list[str] = []
    contains: dict[str, list[str]] = {}


class Task(Strict):
    id: str
    title: str
    complexity: Literal["simple", "medium", "complex"]
    source: Source
    request: str
    expect: Expect
    validation_tests: str | None = None

    @property
    def source_path(self) -> Path | None:
        return ROOT / self.source.path if self.source.path else None


def load_tasks(path: Path | None = None) -> list[Task]:
    data = yaml.safe_load(Path(path or TASKS_FILE).read_text(encoding="utf-8"))
    tasks = [Task.model_validate(item) for item in data["tasks"]]
    ids = [t.id for t in tasks]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate benchmark task ids")
    for task in tasks:
        if task.source.kind == "local" and not (task.source_path and task.source_path.is_dir()):
            raise ValueError(f"{task.id}: source folder not found: {task.source.path}")
        if task.validation_tests and not (ROOT / task.validation_tests).is_dir():
            raise ValueError(f"{task.id}: validation folder not found: {task.validation_tests}")
    return tasks


__all__ = ["ROOT", "Task", "load_tasks"]
