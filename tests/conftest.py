"""Do not let synthetic reservations join a real measurement queue."""
import pytest

from harness import resources


@pytest.fixture(autouse=True)
def isolated_queue(tmp_path, monkeypatch):
    queue = tmp_path / "reservation-queue"
    queue.mkdir(mode=0o700)
    monkeypatch.setattr(resources, "queue_root", lambda: queue)
    return queue
