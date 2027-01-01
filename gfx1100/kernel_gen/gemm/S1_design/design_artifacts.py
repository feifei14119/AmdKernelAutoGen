"""Publish matching design artifacts under the same directory locks."""
import fcntl
import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory


def publish_files(files):
    """Stage one design together and roll back earlier replacements on a publish failure."""
    with ExitStack() as stack:
        staging = {}
        for directory in sorted({path.parent.resolve() for path in files}):
            directory.mkdir(parents=True, exist_ok=True)
            fd = os.open(directory, os.O_RDONLY)
            stack.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
            staging[directory] = Path(stack.enter_context(TemporaryDirectory(dir=directory)))
        staged, originals = {}, {}
        for index, (path, content) in enumerate(files.items()):
            directory = staging[path.parent.resolve()]
            staged[path] = directory / str(index)
            if isinstance(content, bytes):
                staged[path].write_bytes(content)
            else:
                staged[path].write_text(content, encoding="utf-8")
            if path.exists():
                originals[path] = directory / f"old-{index}"
                originals[path].hardlink_to(path)
        published = []
        try:
            for path, temporary in staged.items():
                temporary.replace(path)
                published.append(path)
        except OSError:
            for path in reversed(published):
                if path in originals:
                    originals[path].replace(path)
                else:
                    path.unlink()
            raise

