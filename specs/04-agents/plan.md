# M04 Agents: plan

## Approach

Shared base and context helpers first, then agents in the order the flow needs them: classifier (mostly rules), planner (mostly rules), developer, QA, reviewer, analyst, architect, combined spec. Write fixtures alongside each agent.

## Files

```
factory/agents/base.py            BaseAgent: call_structured(), call_code(), continuation, repair
factory/agents/context.py         spec_digest, code_context, language_brief
factory/agents/types.py           BugDraft, DeveloperFixInput, ClassifierInput, ...
factory/agents/classifier.py      rules + optional LLM
factory/agents/analyst.py
factory/agents/architect.py
factory/agents/spec_combined.py
factory/agents/planner.py
factory/agents/developer.py
factory/agents/qa.py              contract test generator + criteria tests + report
factory/agents/reviewer.py
factory/agents/prompts/_shared.md, classifier.md, analyst.md, architect.md, spec_combined.md,
                       planner.md, developer.md, developer_fix.md, qa_criteria.md, reviewer.md
config/policy.yaml                fill in the agents, classifier and routes sections (defined by M00)
fixtures/mock_llm/<agent>/*.yaml
fixtures/agents/requests.yaml     20 labelled classifier samples
tests/unit/m04/
```

## Design notes

- `BaseAgent.call_structured(model, messages)`: call → extract_json → (repair once) → model. `call_code(messages)`: call → continuation if truncated → parse blocks → handoff note split.
- Keep JSON schema hints tiny: field names and types only, generated from the Pydantic model with descriptions stripped.
- Prompt sizes: target system prompt under 400 tokens per agent.
- Contract test generator uses a Jinja template per framework (start with FastAPI only).
- The reviewer's architecture check uses the M03 index of the task workspace.
- Any policy setting beyond the M00 sections must be requested in the M00 contract change table.

## Test approach

Everything on the mock provider with fixtures; snapshot tests for prompt sizes; import-boundary test with `importlib` and module scanning.
