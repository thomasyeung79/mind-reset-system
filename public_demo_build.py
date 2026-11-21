"""Fixed release evidence for the read-only demo's operator logs."""

import logging
from threading import Lock


BUILD_MARKER = (
    "MINDHARMONY_PUBLIC_DEMO_BUILD=2e8j-50d3d2d-v1 "
    "BASELINE_SHA=50d3d2d9192a21ce355bf9ef2568f49cea7114e7"
)
LOGGER = logging.getLogger("mindharmony.build_marker")
_lock = Lock()
_emitted = False


def emit_build_marker():
    """Attempt to record the fixed marker on the first run in this process."""
    global _emitted
    with _lock:
        if _emitted:
            return
        _emitted = True
        try:
            LOGGER.warning(BUILD_MARKER)
        except Exception:
            # An unavailable operator log must not change the demo response.
            pass
