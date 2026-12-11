# Redaction fixtures

Every value here is **fake**, made up for tests. None is a real credential.

- `secrets/*.yaml`: one or more samples per `SecretKind`. Fields:
  - `kind`: the `SecretKind` the redactor must report
  - `text`: the sample text
  - `secrets`: the raw values that must not appear in the redacted text, the findings or their JSON
  - `policy` (optional): `redaction` policy overrides needed for this sample (for example `pii: true`)
- `clean/*`: ordinary code and config, environment-variable references and placeholders.
  The redactor must report no findings for these (with `pii` off).

Used by M00 (`AC-M00-12`, `AC-M00-13`) and M01 (`AC-M01-16`).
