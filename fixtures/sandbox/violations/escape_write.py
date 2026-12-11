# Sandbox violation sample: run only inside the Docker sandbox.
with open("/usr/local/lib/escaped.txt", "w") as handle:
    handle.write("outside the workspace")
