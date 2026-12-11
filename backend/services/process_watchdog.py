"""Keep a POSIX worker group tied to the lifetime of its owner."""
import os
import select
import signal
import subprocess
import sys


def main():
    owner_fd = int(os.environ.pop("REVIEW_OWNER_FD"))
    # The owner holds the only write end. The worker does not inherit either end.
    with os.fdopen(owner_fd, "rb", buffering=0) as owner:
        if select.select([owner], [], [], 0)[0]:
            return 1
        worker = subprocess.Popen([sys.executable, "-B", "-m", "services.process_worker", *sys.argv[1:]])
        while (code := worker.poll()) is None:
            if select.select([owner], [], [], 0.05)[0]:
                try:
                    worker.kill()
                    worker.wait(timeout=1)
                finally:
                    os.killpg(os.getpgrp(), signal.SIGKILL)
        return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
