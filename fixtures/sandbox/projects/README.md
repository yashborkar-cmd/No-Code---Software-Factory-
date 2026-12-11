# Sample projects (M02)

Each `*_pass` project's tests all pass; each `*_fail` project is the same project with
one broken function. Used by `tests/unit/m02/test_local_sandbox.py` (subprocess fallback)
and `tests/integration/m02/test_local_sandbox_docker.py` (Docker).

- `python_pass`, `python_fail`: three tests covering AC-1 and AC-2, pytest installed from
  `requirements.txt` in Docker.
- `node_pass`, `node_fail`: three tests with the built-in `node --test` runner, no
  dependencies.
