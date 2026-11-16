"""Joint-side DC motor approximation: torque-speed curve and friction."""

import math

import numpy as np


class Actuators:
    def __init__(self, joints):
        self.joints = joints

    def torque(self, pwm, velocity):
        output = []
        for joint, command, speed in zip(self.joints, pwm, velocity, strict=True):
            duty = max(-1.0, min(1.0, command / 255))
            if abs(command) <= joint.deadzone_pwm:
                duty = 0.0
            drive = joint.direction * joint.stall_torque * duty
            # Zero command coasts (the firmware disables the H-bridge).
            if duty:
                drive -= joint.stall_torque / joint.no_load_speed * speed
            drive = max(-joint.stall_torque, min(joint.stall_torque, drive))
            friction = joint.viscous_friction * speed
            friction += joint.coulomb_friction * math.tanh(speed / 0.01)
            output.append(drive - friction)
        return np.array(output)

    def gravity_pwm(self, torque):
        return np.array(
            [
                joint.direction * value / joint.stall_torque * 255
                for joint, value in zip(self.joints, torque, strict=True)
            ]
        )
