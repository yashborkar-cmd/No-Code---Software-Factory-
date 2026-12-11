"""Delivery errors. All derive from `FactoryError`; none carries a secret value."""

from __future__ import annotations

from factory.core.errors import FactoryError


class DeliveryError(FactoryError):
    """A delivery step could not be completed (the message is safe to show)."""


class OutgoingBlocked(DeliveryError):
    """The factory's own diff introduced a secret; nothing leaves the workspace."""

    def __init__(self, count: int) -> None:
        super().__init__(f"{count} secret(s) introduced by the factory; push and "
                         "write-back are blocked")
        self.count = count


class WritebackRefused(DeliveryError):
    """Write-back was refused for a stated reason (dirty branch, folder not allowed)."""


__all__ = ["DeliveryError", "OutgoingBlocked", "WritebackRefused"]
