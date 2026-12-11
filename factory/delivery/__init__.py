"""M07 delivery and integrations: report, zip, preview hand-off and the opt-in outward
actions (GitHub branch and pull request, local write-back, notifications).

M05's `deliver` node finds `build_delivery` here. The worker's `push_branch` and
`write_back` jobs call `factory.delivery.jobs.handle_job`.
"""

from factory.delivery.build import build_delivery

__all__ = ["build_delivery"]
