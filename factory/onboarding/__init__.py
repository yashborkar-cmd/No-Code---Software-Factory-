"""M03 project onboarding: sources, detection, code index, database analysis, baseline.

Entry point: `onboard(project, *, force=False) -> ProjectProfile`. No LLM calls.
"""

from factory.onboarding.service import onboard

__all__ = ["onboard"]
