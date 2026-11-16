"""Test references evaluated by the backend clock, independent of browser timers."""

PROFILE_DURATIONS = {
    "ramp_5s": 5,
    "sweep_2s": 6,
    "triangle_6s": 6,
    "step_90": 2,
    "pulse_3s": 6,
    "square_4s": 8,
}


def evaluate_profile(name, elapsed):
    if name == "ramp_5s":
        return 90 * min(1, elapsed / 5)
    if name == "sweep_2s":
        return 90 * ((elapsed % 2) / 2)
    if name == "triangle_6s":
        return 90 * (1 - abs((elapsed % 6) - 3) / 3)
    if name == "step_90":
        return 0 if elapsed < 1 else 90
    if name == "pulse_3s":
        return 90 * (1 - abs((elapsed % 3) - 1.5) / 1.5)
    if name == "square_4s":
        return 0 if elapsed % 4 < 2 else 180
    raise ValueError("Unknown test profile")
