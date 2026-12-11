# Sandbox violation sample: run only inside the Docker sandbox.
import time

while True:
    print("still running", flush=True)
    time.sleep(0.2)
