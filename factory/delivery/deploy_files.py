"""Deployment files for new apps, generated from templates: README, Dockerfile, compose file
and a sample CI workflow. Existing files are never overwritten, so the project template's own
README and Dockerfile win and a second call changes nothing. These files describe how to run
the app locally; the factory never deploys anything."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from factory.core.paths import safe_join

TEMPLATES = Path(__file__).parent / "templates"
FILES = {
    "README.md": "readme.md.j2",
    "Dockerfile": "Dockerfile.j2",
    "compose.yml": "compose.yml.j2",
    ".github/workflows/ci.yml": "ci.yml.j2",
}


def write_deploy_files(main: Path, app_name: str) -> list[str]:
    """Create the missing files in `main`; return the relative paths created."""
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), keep_trailing_newline=True,
                      autoescape=False)
    created: list[str] = []
    for relative, template in FILES.items():
        target = safe_join(main, relative)
        if target.exists():
            continue
        text = env.get_template(template).render(name=app_name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
        created.append(relative)
    return created


def present_deploy_files(main: Path) -> list[str]:
    """The deployment files that exist in `main` (created now or shipped by the template)."""
    return [relative for relative in FILES if safe_join(main, relative).is_file()]


__all__ = ["FILES", "present_deploy_files", "write_deploy_files"]
