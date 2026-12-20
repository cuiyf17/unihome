import pytest

from ..ha.conftest import spec_loader  # noqa: F401  (spec loader fixture)
from ..te2e.conftest import _loopback_only, sockdir  # noqa: F401  (loopback-only sockets)


@pytest.fixture(autouse=True)
def _disable_io_hub_for_virtual_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disable native Tokio IoHub on VirtualLoop soak tests that warp time.monotonic() and snapshot process FDs."""
    monkeypatch.setenv("UNIHOME_DISABLE_IO_HUB", "1")
