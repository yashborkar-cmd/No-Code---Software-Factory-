# M04 Agents: tasks

## Base

- [ ] T04-01 `BaseAgent` with structured and code calls, repair, continuation (AC-M04-03)
- [ ] T04-02 Context helpers: spec digest, code context, language brief
- [ ] T04-03 Use the `agents`, `classifier` and `routes` policy sections defined by M00; log any further policy needs as an M00 contract change request
- [ ] T04-04 Shared prompt and per-agent prompt files with versions (AC-M04-01)

## Agents

- [ ] T04-05 Classifier rules + 20 labelled samples + LLM fallback (AC-M04-02)
- [ ] T04-06 Planner deterministic split + LLM edge fallback (AC-M04-05)
- [ ] T04-07 Developer: build mode, file and edit blocks, handoff, scope checks (AC-M04-06)
- [ ] T04-08 Developer fix mode with minimal context (AC-M04-07)
- [ ] T04-09 QA contract test generator for FastAPI (AC-M04-08)
- [ ] T04-10 QA criteria tests for pytest and Jest; bug drafts by fingerprint (AC-M04-09)
- [ ] T04-11 Reviewer deterministic checks; optional LLM review (AC-M04-10)
- [ ] T04-12 Analyst with alert-7 question rules (AC-M04-03, AC-M04-04)
- [ ] T04-13 Architect (AC-M04-03)
- [ ] T04-14 Combined spec for features (AC-M04-03)

## Quality gates

- [ ] T04-15 Import-boundary test (AC-M04-11)
- [ ] T04-16 Prompt size snapshot (AC-M04-12)
- [ ] T04-17 Mock fixtures for new app, feature and bug fix flows
- [ ] T04-18 `context.as_data` markers, escaping, shared prompt rule (AC-M04-13)

## Done when

- [ ] All AC-M04 tests pass; `specs/README.md` status updated
