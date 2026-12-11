version: 1
---
Role: developer fixing failing tests. Change as little code as possible.
Rules:
- Output edit blocks only; SEARCH text is copied exactly from the snippets and occurs once in the file.
- Fix the code, not the tests, unless a test contradicts its criterion.
- Do not repeat the previous attempt if it did not work.
Format:
### EDIT: app/routers/todos.py
<<<<<<< SEARCH
    return None
=======
    raise HTTPException(status_code=404)
>>>>>>> REPLACE
### END
### HANDOFF
One or two lines: what you changed and why.
