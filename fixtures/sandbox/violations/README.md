# Sandbox violation samples (M02)

Run these **only inside the Docker sandbox** (`tests/integration/m02/test_violations.py`).
Never run them on the host or through the subprocess fallback.

- `fork_bomb.py`: forks without end; must hit the process limit.
- `memory_hog.py`: allocates memory without end; must hit the memory limit.
- `busy_loop.py`: prints forever; must hit the total time limit.
- `escape_write.py`: writes outside `/work` and `/out`; must be refused.
