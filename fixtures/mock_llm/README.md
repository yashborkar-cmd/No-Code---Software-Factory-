# Mock LLM fixtures

Used by `factory/llm/providers/mock.py` (M01). One folder per agent. Each YAML file holds
one canned answer:

```yaml
match: "substring of the last user message"   # or
regex: "a regex searched in the last user message"
response: |
  the text the mock returns
```

Files are tried in name order; `default.yaml` (no `match`) is the agent's fallback, then
the top-level `default.yaml`. All content is fake.
