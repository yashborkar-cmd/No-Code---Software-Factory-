"""M06 web app and board: FastAPI + Jinja + server-sent events with a polling fallback.

The web app reads the database and enqueues jobs. It never runs agents, the sandbox or
the orchestrator, and it never moves tickets between columns.
"""
