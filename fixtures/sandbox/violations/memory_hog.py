# Sandbox violation sample: run only inside the Docker sandbox.
chunks = []
while True:
    chunks.append(bytearray(32 * 1024 * 1024))  # zero-filled, so the pages are touched
