from unittest.mock import MagicMock

import pytest
from moveit_bridge.http_api import Handler
from moveit_bridge.validation import (
    clamp_to_limits,
    ik_seeds,
    scaling_factor,
    validate_limits,
    vector,
)


@pytest.mark.parametrize("value", [[0, 1], [0, 1, float("nan")], [True, 0, 0], [0, "bad", 0]])
def test_invalid_joint_vector(value):
    with pytest.raises((ValueError, TypeError)):
        vector(value)


@pytest.mark.parametrize(
    "limits",
    [[[0, 1]], [[0, 1], [1, 0], [0, 1]], [[-4, 1], [0, 1], [0, 1]], [[0, float("inf")]] * 3],
)
def test_invalid_operational_limits(limits):
    with pytest.raises(ValueError):
        validate_limits(limits)


@pytest.mark.parametrize("factor", [0, -1, 1.1, float("nan"), float("inf")])
def test_invalid_scaling_factor(factor):
    with pytest.raises(ValueError):
        scaling_factor(factor)


def test_joint_clamping():
    assert clamp_to_limits([-10, 0, 10]) == [-3.141593, 0, 3.141593]


def test_ik_seeds_include_hint_corners_and_opposite_azimuth():
    limits = [[-3, 3], [0, 1], [-1, 0]]
    hint = [2, 0.5, -0.5]
    seeds = ik_seeds([-1, 0, 0], [0, 0, 0], limits, hint)
    assert seeds[0] == hint
    assert [3, 0, -1] in seeds
    assert [3, 1, 0] in seeds


def test_joint_goal_outside_operational_limits_never_reaches_planner():
    handler = object.__new__(Handler)
    handler.bridge = MagicMock()
    with pytest.raises(ValueError, match="Target outside"):
        handler._plan(
            {"start": [0, 0, 0], "goal": {"type": "joint", "q": [2, 0, 0]}, "limits": [[-1, 1]] * 3}
        )
    handler.bridge.plan.assert_not_called()
