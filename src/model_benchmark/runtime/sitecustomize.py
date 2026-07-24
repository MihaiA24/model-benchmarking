from __future__ import annotations

import os
import sys

from model_benchmark.runtime.hermes_mounted_launch import (
    _RELOCATED_PYTHON_LAUNCHER_PATH,
)

sys.executable = _RELOCATED_PYTHON_LAUNCHER_PATH
os.environ.pop("LD_LIBRARY_PATH", None)
os.environ.pop("PYTHONHOME", None)
os.environ.pop("PYTHONPATH", None)
