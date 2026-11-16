"""Joint validation and IK seed generation without ROS dependencies."""

import math

JOINT_NAMES = ["revbase", "revlink1", "relink2"]
JOINT_LIMITS = dict.fromkeys(JOINT_NAMES, (-3.141593, 3.141593))


def vector(values, label="q"):
    if not isinstance(values, list) or len(values) != len(JOINT_NAMES):
        raise ValueError(f"{label} requires 3 values")
    if any(isinstance(value, bool) for value in values):
        raise ValueError(f"{label} requires numeric values")
    numbers = [float(value) for value in values]
    if not all(math.isfinite(value) for value in numbers):
        raise ValueError(f"{label} requires finite values")
    return numbers


def clamp_to_limits(q):
    return [
        max(low, min(high, value))
        for value, (low, high) in zip(vector(q), JOINT_LIMITS.values(), strict=True)
    ]


def validate_limits(limits):
    if limits is None:
        return None
    if not isinstance(limits, list) or len(limits) != len(JOINT_NAMES):
        raise ValueError("limits requires 3 [min, max] pairs")
    validated = []
    for pair, (minimum, maximum) in zip(limits, JOINT_LIMITS.values(), strict=True):
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Each limit requires [min, max]")
        if any(isinstance(value, bool) for value in pair):
            raise ValueError("Limits must be numeric")
        low, high = map(float, pair)
        if not (math.isfinite(low) and math.isfinite(high) and minimum <= low <= high <= maximum):
            raise ValueError("Invalid limits or limits outside the URDF bounds")
        validated.append([low, high])
    return validated


def scaling_factor(value):
    factor = float(value)
    if not math.isfinite(factor) or not 0 < factor <= 1:
        raise ValueError("Velocity/acceleration scaling must be between 0 and 1")
    return factor


def ik_seeds(xyz, seed, limits=None, hint=None):
    ranges = limits or list(JOINT_LIMITS.values())

    def inside(index, value):
        low, high = ranges[index]
        return max(low, min(high, float(value)))

    def fraction_of(index, fraction):
        low, high = ranges[index]
        return low + (high - low) * fraction

    attempts = [vector(hint, "seed")] if hint is not None else []
    attempts.append(list(seed))
    if len(JOINT_NAMES) != 3:
        for fraction in (0.25, 0.5, 0.75):
            attempts.append([fraction_of(index, fraction) for index in range(len(JOINT_NAMES))])
        return attempts
    azimuth = math.atan2(xyz[1], xyz[0])
    base = inside(0, azimuth)
    attempts.append([base, seed[1], seed[2]])
    # Intermediate seeds, then corners: workspace edges need joint extremes.
    for fraction in (0.35, 0.65, 0.15, 0.85):
        attempts.append([base, fraction_of(1, fraction), fraction_of(2, fraction)])
    for first in (0.0, 1.0):
        for second in (0.0, 1.0):
            attempts.append([base, fraction_of(1, first), fraction_of(2, second)])
    for fraction in (0.25, 0.5, 0.75):
        attempts.append([fraction_of(0, fraction), fraction_of(1, 0.5), fraction_of(2, 0.5)])
    return attempts
