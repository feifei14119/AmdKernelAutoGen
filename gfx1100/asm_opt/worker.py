"""Serial, bounded line protocol for long-lived verification and timing processes."""

import subprocess
from threading import Timer

from .core import require


class Worker:
    def __init__(self, args, folder, env):
        with (folder / "worker.log").open("a") as log:
            self.proc = subprocess.Popen(
                list(map(str, args)),
                cwd=folder,
                text=True,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=log,
            )

    def request(self, command, marker, timeout=180):
        p = self.proc
        timer = Timer(timeout, p.kill)
        timer.start()
        try:
            p.stdin.write(command + "\n")
            p.stdin.flush()
            lines = []
            for line in p.stdout:
                if line.rstrip() == marker:
                    return lines
                lines.append(line)
            raise ValueError(
                f"device worker stopped ({p.wait()}) before {marker}, check worker.log"
            )
        finally:
            timer.cancel()

    def close(self):
        if self.proc.poll() is not None:
            return
        try:
            self.proc.stdin.close()
            require(self.proc.wait(timeout=15) == 0, "worker failed")
        except (BrokenPipeError, subprocess.TimeoutExpired):
            self.proc.kill()
            self.proc.wait()
            raise
        finally:
            self.proc.stdout.close()
