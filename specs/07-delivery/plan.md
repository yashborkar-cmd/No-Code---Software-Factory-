# M07 Delivery and integrations: plan

## Approach

Report and zip first (needed for every run), then the delivery builder, then the flagged outward actions, each tested against local fakes.

## Files

```
factory/delivery/__init__.py     build_delivery()
factory/delivery/report.py       Jinja templates -> markdown + HTML
factory/delivery/package.py      zip with exclusions
factory/delivery/deploy_files.py Dockerfile, compose, CI workflow templates for new apps
factory/delivery/github.py       git push via subprocess, PR via httpx to the REST API
factory/delivery/writeback.py
factory/delivery/notify.py       SlackNotifier, EmailNotifier, NullNotifier
factory/delivery/templates/report.md.j2, report.html.j2, ci.yml.j2, compose.yml.j2
tests/unit/m07/
```

## Dependencies

`jinja2`, `httpx` (already). Email via the standard `smtplib`. Git via the `git` command line.

## Design notes

- GitHub API base URL configurable (for tests: a local stub). Use `POST /repos/{owner}/{repo}/pulls`.
- Parse owner and repo from the project's GitHub URL; reject anything that is not `github.com/<owner>/<repo>` unless a GitHub Enterprise base URL is configured.
- Report HTML uses the same CSS variables as the web app for a consistent look.
- Keep `build_delivery` idempotent: re-running it for the same run overwrites files and the row.

## Test approach

Local bare git repository for push; httpx mock transport for the GitHub API and Slack; `smtpd`-style local stub or a mocked `smtplib.SMTP` for email.
