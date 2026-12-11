# Sandbox violation sample: run only inside the Docker sandbox.
import os
import time

while True:
    os.fork()
    time.sleep(0.01)
