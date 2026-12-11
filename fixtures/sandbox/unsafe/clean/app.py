# Clean sample: none of these may be flagged.
import ast
import os
import subprocess

API_KEY = os.environ["API_KEY"]


def run(args, model, text):
    subprocess.run(["ls", *args], check=True)
    model.eval()
    value = ast.literal_eval(text)
    path = os.path.join("data", "out.txt")
    route = "/api/leaves"
    return value, path, route
