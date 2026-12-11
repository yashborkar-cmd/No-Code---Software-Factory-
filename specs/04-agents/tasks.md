# M04 Agents: tasks

## Base

- [x] T04-01 `BaseAgent` with structured and code calls, repair, continuation (AC-M04-03). Proved by `tests/unit/m04/test_base.py` (`test_ac_m04_03_one_repair_then_success`, `test_ac_m04_03_malformed_twice_exactly_one_repair_then_parse_error`, continuation, code blocks, handoff cap, timeout). Decisions: the prompt version sent is `<agent>@<v>+_shared@<v>`, so editing either file changes the cache key; `call_code` also makes one repair call when the answer holds no block; the per-agent `timeout_s` wraps each call (`ProviderTimeout`); rule breaks raise `OutputRejected` (a `ParseError`) from `factory/agents/types.py`; `pyproject.toml` package data now includes the prompt and template files
- [x] T04-02 Context helpers: spec digest, code context, language brief. Proved by `tests/unit/m04/test_context.py` (digest lines, criteria filter, 800-token cap, numbered redacted snippets within `max_chars`, language brief under 80 tokens). Decision: `code_context` takes the snippet root from each `CodeRef.root` (or `root=`), and `detect_test_framework(profile)` reads the test command
- [x] T04-03 Use the `agents`, `classifier` and `routes` policy sections defined by M00; log any further policy needs as an M00 contract change request. Proved by `tests/unit/m04/test_policy_use.py` (every `agents.<key>.max_tokens` reaches the request; all routes and the classifier section present). Decision: no further policy setting is needed, so no contract change request: the analyst story and criteria caps (spec: about 8 and 20 for medium, 4 for combined), the reviewer function-size limit and snippet budgets are module constants in `factory/agents/`
- [x] T04-04 Shared prompt and per-agent prompt files with versions (AC-M04-01). Proved by `tests/unit/m04/test_prompts.py` (`test_ac_m04_01_every_prompt_file_has_a_version_header`, shared rules exactly once, every system prompt under 400 tokens); the version on every call is checked per agent in `test_ac_m04_01_*` tests. Format: `version: N`, a `---` line, then the prompt; `{name}` slots are filled by plain replacement. Files: `_shared`, `classifier`, `analyst`, `architect`, `spec_combined`, `planner`, `developer`, `developer_fix`, `qa_criteria`, `reviewer`

## Agents

- [x] T04-05 Classifier rules + 20 labelled samples + LLM fallback (AC-M04-02). Proved by `tests/unit/m04/test_classifier.py` (`test_ac_m04_02_rules_alone_route_at_least_17_of_20`: all 20 samples are routed by rules with no LLM call; `test_ac_m04_02_llm_called_once_only_below_threshold`; unusable LLM answer keeps the rules choice after one repair; complexity from words, entities, integrations and repository size). Decisions: the 20 labelled samples live in `tests/unit/m04/data/classifier_requests.yaml` (the plan named `fixtures/agents/`; kept with the tests to stay inside the M04 folders); ties go bug_fix > refactor > feature > new_app; an LLM `new_app` answer for a project with code becomes `feature`; the mock answer is `fixtures/mock_llm/classifier/classify.yaml` (the default fixture still returns a full `TaskProfile` for the M01 test)
- [x] T04-06 Planner deterministic split + LLM edge fallback (AC-M04-05). Proved by `tests/unit/m04/test_planner.py` (`test_ac_m04_05_new_app_split`, `test_ac_m04_05_same_input_same_plan`, `test_ac_m04_05_llm_edges_only_for_complex_large_graphs`, feature and bug-fix splits, invalid LLM edges fall back). Decisions: endpoints go to the module whose name or file names match the first path segment (after `api`/version prefixes); unowned endpoints get `app/routers/<resource>.py` in a new app and join the last changed module in a feature; a module dependency that would close a cycle is dropped (earlier modules win); LLM edges never make the UI task wait and models-first edges always stay
- [x] T04-07 Developer: build mode, file and edit blocks, handoff, scope checks (AC-M04-06). Proved by `tests/unit/m04/test_developer.py` (`test_ac_m04_06_build_output_parses_into_code_change`, `test_ac_m04_06_ambiguous_edit_gets_one_retry`, `test_ac_m04_06_missing_search_text_rejected_after_one_retry`, `test_ac_m04_06_out_of_scope_paths_rejected` x3, minimal build context). Decisions: the agent reads (never writes) the task workspace to check edits; edits to one file are checked in order; existing task files up to 3,000 characters go into the prompt whole when no snippet covers them; a file block may create a new file only when its path or folder is in the layout; rejections raise `OutputRejected`
- [x] T04-08 Developer fix mode with minimal context (AC-M04-07). Proved by `tests/unit/m04/test_developer_fix.py` (`test_ac_m04_07_fix_prompt_holds_only_failure_context`: failure ids, messages, last 15 trace lines, snippets, related criteria and the previous summary only, under 400 tokens; file blocks rejected; edits allowed only to the task files, snippet files and failing test files). Decision: fix mode uses the `developer_fix` prompt and policy limits with the `developer` agent name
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
