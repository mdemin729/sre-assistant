"""Stands in for vm/workspace-agent in the runner's tests: `kill <pid>` and `sweep`.

Writes what it was asked to the file named by FAKE_CONTROL_LOG, and ends the process
for `kill` (the real helper kills a process group as another user).
"""

import os
import signal
import sys

with open(os.environ["FAKE_CONTROL_LOG"], "a", encoding="utf-8") as log:
    log.write(" ".join(sys.argv[1:2]) + "\n")
if sys.argv[1] == "kill":
    os.kill(int(sys.argv[2]), signal.SIGTERM)
