import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from control import RobotControl
from pid_config import pid_snapshot
from simulation.service import SimulationService
from websocket_api import RobotWebSocket


def controller():
    esp = MagicMock()
    esp.connected = esp.ready = True
    esp.get_feedback.return_value = {
        "position": [2048] * 3,
        "command": [120, 180, -100],
        "applied_command": [120, 180, -100],
        "valid": True,
        "servo": None,
    }
    control = RobotControl(esp)
    control.control_enabled = True
    control.physical.arm([90] * 3)
    control.controller.reset(enabled=True)
    return control, esp


def test_disable_zeros_only_selected_motor_and_invalidates_queued_commands():
    control, esp = controller()
    control.queue_real_command([100, 150, 200])
    previous_allowed = esp.request_command.call_args.kwargs["allowed"]
    control.physical_pid[1].integral = 15
    control.set_joint_enabled(1, False)
    assert control.control_enabled
    assert not previous_allowed()
    assert esp.request_command.call_args.args == (120, 0, -100)
    assert control.motor_command(1, 20) == 0
    assert control.physical_pid[1].integral == 0
    control.physical.reference[0] = 120
    assert control.motor_command(0, 90) > 0
    assert control.feedback()["joint_enabled"] == [True, False, True]
    control.set_joint_enabled(1, True)
    assert esp.request_command.call_args.args[1] == 0
    assert control.physical.reference[1] == pytest.approx(control._positions(esp.get_feedback())[1])


def test_dashboard_enable_message_is_authoritative_and_observers_cannot_change_it(tmp_path):
    async def scenario():
        control, _ = controller()
        api = RobotWebSocket(control, tmp_path / "pid.json")
        owner, observer = AsyncMock(), AsyncMock()
        await api.dispatch(owner, {"type": "set_joint_enabled", "motor": 0, "enabled": False})
        assert json.loads(owner.send_text.call_args.args[0])["joint_enabled"] == [False, True, True]
        with pytest.raises(ValueError, match="observer"):
            await api.dispatch(
                observer, {"type": "set_joint_enabled", "motor": 1, "enabled": False}
            )
        assert control.joint_enabled == [False, True, True]

    asyncio.run(scenario())


def test_disabled_simulated_joint_has_no_pid_or_gravity_compensation_output():
    simulation = SimulationService(Path(__file__).resolve().parents[1] / "robot_profile.yaml")
    simulation.initialize()
    simulation.configure({"compensation_enabled": True})
    simulation.start()
    control, _ = controller()
    simulation.step([110, 60, 100], pid_snapshot(control.pid), 0.01, enabled=[True, False, True])
    assert simulation.error is None
    assert simulation.pwm[1] == simulation.pid_pwm[1] == simulation.gravity_pwm[1] == 0
    assert simulation.pwm[0] != 0 and simulation.pwm[2] != 0
