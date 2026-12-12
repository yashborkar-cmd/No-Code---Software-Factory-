"""Turn the demo feature flags in config/policy.yaml on or off (the file is hot-reloaded).

    python scripts/demo_flags.py on     sse, drag_drop, strategy_comparison, record_replay stays as is
    python scripts/demo_flags.py off    back to the defaults (everything off)
    python scripts/demo_flags.py show

Only the `features:` lines are edited, so comments and everything else stay as they are.
Flags that need credentials or a real repository (`github_pr`, `local_writeback`,
`notifications`) are never switched by this script.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

POLICY = Path(__file__).resolve().parents[1] / "config" / "policy.yaml"
DEMO_FLAGS = ("sse", "drag_drop", "strategy_comparison", "bisect")


def set_flags(text: str, value: bool, flags: tuple[str, ...] = DEMO_FLAGS) -> str:
    out = text
    for flag in flags:
        out, count = re.subn(rf"^(\s+{flag}:\s*)(true|false)\b", rf"\g<1>{str(value).lower()}",
                             out, flags=re.MULTILINE)
        if count != 1:
            raise SystemExit(f"flag {flag!r} not found exactly once in {POLICY}")
    return out


def show(text: str) -> str:
    block = text.split("\nfeatures:", 1)[1].split("\n\n", 1)[0]
    return "features:" + block


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1 or args[0] not in {"on", "off", "show"}:
        print(__doc__)
        return 2
    text = POLICY.read_text(encoding="utf-8")
    if args[0] != "show":
        text = set_flags(text, args[0] == "on")
        POLICY.write_text(text, encoding="utf-8", newline="\n")
    print(show(text))
    return 0


if __name__ == "__main__":
    sys.exit(main())
