"""Host-local atomic reservations shared by explicitly coordinated process runs."""
from __future__ import annotations

from threading import RLock


class ResourceReservations:
    """One in-memory reservation authority per host; not a distributed lock or device lease.

    Hosts must share this instance and serialize each ProcessRuntime's calls. No TTL
    releases resources: uncertain physical state requires explicit reconciliation.
    """

    def __init__(self) -> None:
        """Create an empty authority with unique run identities and exclusive resources."""
        self._lock = RLock()
        self._runs: set[str] = set()
        self._owners: dict[str, tuple[str, str]] = {}

    def register(self, run_id: str) -> None:
        """Prevent separate runtime instances from impersonating the same reservation owner."""
        with self._lock:
            if run_id in self._runs:
                raise ValueError('Run ID already registered with reservation authority.')
            self._runs.add(run_id)

    def available(self, resources: list[str], owner: tuple[str, str]) -> bool:
        """Report availability without granting a reservation; acquisition rechecks atomically."""
        with self._lock:
            return all(key not in self._owners or self._owners[key] == owner for key in resources)

    def acquire(self, resources: list[str], owner: tuple[str, str]) -> None:
        """Acquire all resources or none, preventing partial acquisition deadlocks."""
        with self._lock:
            if owner[0] not in self._runs:
                raise ValueError('Reservation owner is not registered.')
            if not self.available(resources, owner):
                raise ValueError('Shared resources are reserved by another step.')
            self._owners.update({key: owner for key in resources})

    def release(self, owner: tuple[str, str]) -> None:
        """Release an owner's resources only after runtime completion or explicit reconciliation."""
        with self._lock:
            self._owners = {key: value for key, value in self._owners.items() if value != owner}

    def snapshot(self) -> dict[str, dict[str, str]]:
        """Return independent ownership data for diagnostics and host persistence."""
        with self._lock:
            return {key: {'run_id': owner[0], 'step_id': owner[1]}
                    for key, owner in sorted(self._owners.items())}
