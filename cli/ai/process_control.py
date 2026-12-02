"""Stop a spawned agent or local service using the host's process API."""

import os
import signal
import subprocess
import sys
from typing import Any


def signal_process(process: subprocess.Popen[Any], *, force: bool = False) -> None:
    try:
        if sys.platform == "win32":
            if force:
                process.kill()
            else:
                process.terminate()
        else:
            os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
    except ProcessLookupError:
        pass
