import os

API_KEY = os.environ["LLM_API_KEY"]
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN")
db_password = os.getenv("DB_PASSWORD", "")
secret_key = settings.SECRET_KEY
