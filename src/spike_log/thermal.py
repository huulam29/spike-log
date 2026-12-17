"""macOS thermal state via NSProcessInfo (D-059)."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

NOMINAL, FAIR, SERIOUS, CRITICAL = 0, 1, 2, 3
LABELS = {NOMINAL: "nominal", FAIR: "fair", SERIOUS: "serious", CRITICAL: "critical"}



class _Reader:
    def __init__(self) -> None:
        self.info = None
        self.failed = False

    def read(self) -> int:
        if self.failed:
            return NOMINAL
        try:
            if self.info is None:
                from Foundation import NSProcessInfo

                self.info = NSProcessInfo.processInfo()
            return min(max(int(self.info.thermalState()), NOMINAL), CRITICAL)
        except Exception as exc:
            self.failed = True
            log.warning("Thermal state unavailable, reporting nominal: %s", exc)
            return NOMINAL


_reader = _Reader()


def state() -> int:
    """0 nominal, 1 fair, 2 serious, 3 critical; 0 when the system cannot say. Never raises."""
    return _reader.read()


def label(level: int) -> str:
    return LABELS.get(level, "unknown")
