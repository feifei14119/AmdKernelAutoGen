"""Detect live edits even if source bytes are restored before the next hash.

The Linux parent owns the watch from before Online imports until publication.
Workers still validate the content hashes. No GPU or repository imports here.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import ctypes
import os
from pathlib import Path
import struct


VERSION = "live-source/1"
_active = ContextVar("online_source_guard", default=None)
_EVENT = struct.Struct("iIII")
# inotify(7): MODIFY, MOVED_FROM/TO, CREATE, DELETE, DELETE_SELF, MOVE_SELF.
_CHANGES = 0x002 | 0x040 | 0x080 | 0x100 | 0x200 | 0x400 | 0x800
_ISDIR = 0x40000000
_OVERFLOW = 0x4000
_IGNORED = 0x8000
_SKIP = {"out", "test", "tests", "__pycache__", "runs", "selected", "report",
         "plans", ".build", ".pytest_cache", ".ruff_cache", ".workflow"}
_EXT = {".py", ".cpp", ".h", ".hpp", ".inc", ".in", ".html", ".js", ".json", ".sh"}


class SourceDrift(RuntimeError):
    pass


def check():
    """A detected edit invalidates the whole run, including serial fallback."""
    guard = _active.get()
    if guard is not None:
        guard()


@contextmanager
def observe(root):
    """Watch executable inputs. Ignore generated stage trees and test output."""
    if _active.get() is not None:
        check()
        yield
        return
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "cannot start online source guard")
    paths = {}
    failure = None

    def watch(folder):
        wd = libc.inotify_add_watch(fd, os.fsencode(folder), _CHANGES)
        if wd < 0:
            raise OSError(ctypes.get_errno(), "cannot watch online inputs", str(folder))
        paths[wd] = folder

    def poll():
        nonlocal failure
        if failure:
            raise SourceDrift(failure)
        while True:
            try:
                packet = os.read(fd, 65536)
            except BlockingIOError:
                return
            pos = 0
            while pos < len(packet):
                wd, mask, _, size = _EVENT.unpack_from(packet, pos)
                pos += _EVENT.size
                name = os.fsdecode(packet[pos:pos+size].rstrip(b"\0"))
                pos += size
                if mask & (_OVERFLOW | _IGNORED) or wd not in paths:
                    failure = "online source watch lost events"
                else:
                    path = paths[wd] / name
                    if name and mask & _ISDIR and name in _SKIP:
                        continue
                    if (name and not mask & _ISDIR and path.suffix not in _EXT
                            and not (path.suffix == ".md" and "knowledge" in path.parts)):
                        continue
                    failure = f"online source changed during run: {path}"
                raise SourceDrift(failure)

    def watch_tree(folder):
        # Install the parent watch before listing subdirectories so a racing
        # create, rename or removal cannot hide a subtree from the scan.
        watch(folder)
        for child in folder.iterdir():
            if child.name not in _SKIP and child.is_dir() and not child.is_symlink():
                watch_tree(child)

    try:
        watch(root)
        roots = [root / name for name in (
            "workflow", "S0_algorithm", "S1_design", "S2_hip", "S3_asm",
            "S4_preSchedule", "S5_isaOpt", "S7_report", "asm_opt_plugin", "common", "knowledge")]
        roots.extend(root.parents[1] / name for name in ("asm_opt", "ttrace_tools", "clock_control"))
        sim = root.parents[1] / "gpu_sim"
        if sim.is_dir():
            watch(sim)
            roots.extend((sim / "fast", sim / "profiles"))
        for base in roots:
            if not base.is_dir():
                continue
            watch_tree(base)
        token = _active.set(poll)
        try:
            check()
            yield
            check()
        finally:
            _active.reset(token)
    finally:
        os.close(fd)
