"""Same-UID cooperative admission across service instances, independent of home."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat
import time
import uuid


def queue_root():
    root = Path("/tmp") / f"agent-harness-{os.getuid()}"
    root.mkdir(mode=0o700, exist_ok=True)
    st = root.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("unsafe queue")
    return root


def waiting():
    return sorted(p.name for p in queue_root().glob("*.ticket"))


@contextmanager
def lease(kind, timeout):
    """Readers can overlap until a measurement asks for exclusive access."""
    if kind not in {"cpu", "compile", "gpu", "probe", "trace", "stress"} or timeout <= 0:
        raise ValueError("invalid reservation")
    exclusive = kind not in {"cpu", "compile"}
    root = queue_root()
    start = time.monotonic()
    name = f"{time.monotonic_ns():022}-{kind}-{os.getpid()}-{uuid.uuid4().hex}.ticket"
    slot = root / name
    with (root / "turn").open("a") as turn, (root / "active").open("a") as active:
        temp = slot.with_suffix(".new")
        with temp.open("x") as own:
            fcntl.flock(own, fcntl.LOCK_EX)
            temp.rename(slot)
            try:
                while True:
                    try:
                        fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        for older in waiting():
                            if older >= name:
                                break
                            try:
                                with (root / older).open() as check:
                                    fcntl.flock(check, fcntl.LOCK_EX | fcntl.LOCK_NB)
                                    (root / older).unlink(missing_ok=True)
                            except FileNotFoundError:
                                continue
                        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
                        fcntl.flock(active, mode | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() - start >= timeout:
                            raise TimeoutError(f"{kind} reservation timed out")
                    finally:
                        fcntl.flock(turn, fcntl.LOCK_UN)
                    time.sleep(min(0.05, timeout))
                slot.unlink(missing_ok=True)
                yield dict(ticket=name, kind=kind, waited=time.monotonic() - start)
            finally:
                slot.unlink(missing_ok=True)
