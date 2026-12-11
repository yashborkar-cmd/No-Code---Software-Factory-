# {{APP_NAME}}

{{APP_DESCRIPTION}}

## Run

```
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000 for the page and http://localhost:8000/docs for the API.

## Test

```
python -m pytest
```

## Layout

- `app/main.py`: application and routers
- `app/db.py`: SQLite connection and schema (`DATABASE_PATH`, default `data/app.db`)
- `app/models.py`: request and response models
- `app/routers/`: one module per resource
- `static/index.html`: the web page
- `tests/`: pytest tests with a temporary database

## Endpoints

{{ENDPOINTS}}
