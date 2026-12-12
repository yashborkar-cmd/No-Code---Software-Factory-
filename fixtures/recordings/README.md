# Recorded backup run

`mock/` holds the LLM exchanges of one good run of the four benchmark tasks (strategy `parallel`,
cache off, mock provider, seed 0), recorded with `features.record_replay`. The responses are the
mock provider's fixtures, **not** a real provider's: this folder only proves the mechanism and
gives a demo that needs neither fixtures nor a key.

Replay it:

```powershell
python -m benchmarks.run --provider replay_demo --strategies parallel
```

or set `LLM_PROVIDER=replay_demo` for the whole factory (the demo requests are the four
benchmark tasks; any other request has no recording and fails loudly).

On competition day, record a real run the same way and keep it in `recordings/` (git-ignored):
see `docs/competition-day.md`. Recorded requests are already redacted by the gateway and
the values of secret settings are scrubbed again before saving; look through a recording before
sharing it anyway.

Re-record (same commit, same result):

```powershell
python -m benchmarks.run --strategies parallel --record-to fixtures/recordings
```
