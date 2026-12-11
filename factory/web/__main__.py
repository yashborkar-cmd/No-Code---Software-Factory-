"""`python -m factory.web`: start the web app with uvicorn."""

from __future__ import annotations

import argparse

import uvicorn

from factory.core.logging import setup_logging
from factory.web.app import create_app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="AI Software Factory web app")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    setup_logging()
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
