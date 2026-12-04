"""Paths and control settings shared by the backend."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
URDF_MESH_DIR = BASE_DIR.parent / "FinalURDF_description" / "meshes"
PID_CONFIG_PATH = BASE_DIR / "pid_config.json"
ROBOT_PROFILE_PATH = Path(
    os.getenv("ROBOT_PROFILE", str(BASE_DIR / "robot_profile.yaml"))
).resolve()
SERIAL_PORT = os.getenv("SERIAL_PORT", "COM7")
SERIAL_BAUDRATE = int(os.getenv("SERIAL_BAUDRATE", "115200"))
MOVEIT_URL = os.getenv("MOVEIT_URL", "http://localhost:8081").rstrip("/")
MOTOR_COUNT = 3
FILTER_WINDOW = 3
DEADBAND = 1.0
RELEASE_ERROR = 2.0
SETTLING_CYCLES = 15
PWM_MIN = 60
PWM_MAX = 255
CONTROL_INTERVAL = 0.01
FEEDBACK_INTERVAL = 0.05
DEFAULT_PID_GAINS = {"kp": 16.0, "ki": 12.0, "kd": 0.0}
DEFAULT_PHYSICAL_PID_GAINS = {"kp": 2.0, "ki": 0.0, "kd": 0.02}
PHYSICAL_PID_CONFIG_PATH = BASE_DIR / "physical_pid_config.json"
FEEDBACK_TIMEOUT = 0.25
COMMAND_ACK_TIMEOUT = 0.25
EXECUTION_LEASE_TIMEOUT = 3.0
HOST_ARCHITECTURE = os.getenv("HOST_ARCHITECTURE", "current_asyncio_backend")
if HOST_ARCHITECTURE not in ("current_asyncio_backend", "sequential", "concurrent"):
    raise ValueError("HOST_ARCHITECTURE must be current_asyncio_backend, sequential or concurrent")
EXPERIMENT_DB = os.getenv("EXPERIMENT_DB", str(BASE_DIR / "data" / "experiments.sqlite"))
