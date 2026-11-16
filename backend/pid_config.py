"""Validated, atomic persistence of the independent motor gains."""

import json
import logging
import math
import os
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)
GAIN_NAMES = ("kp", "ki", "kd")


def finite_number(value):
    if isinstance(value, bool):
        raise ValueError("The value must be numeric")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("The value must be finite")
    return number


def pid_snapshot(controllers):
    return {
        f"motor_{index}": {name: getattr(controller, name) for name in GAIN_NAMES}
        for index, controller in enumerate(controllers)
    }


def load_pid_config(path, controllers):
    path = Path(path)
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        # Validate the entire document before changing any controller.
        gains = [
            {
                name: finite_number(data.get(f"motor_{i}", {}).get(name, getattr(pid, name)))
                for name in GAIN_NAMES
            }
            for i, pid in enumerate(controllers)
        ]
        for controller, values in zip(controllers, gains, strict=True):
            for name, value in values.items():
                setattr(controller, name, value)
            controller.reset()
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        logger.error("Erro ao carregar PID config: %s", exc)


def save_pid_config(path, controllers):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(pid_snapshot(controllers), stream, indent=2, allow_nan=False)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
