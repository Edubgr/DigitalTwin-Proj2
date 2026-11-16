"""Shared PWM PID, settling and hysteresis rules for real and virtual motors."""

from config import DEADBAND, PWM_MAX, PWM_MIN, RELEASE_ERROR, SETTLING_CYCLES


class MotorController:
    def __init__(self, controllers, *, continuous=False, pwm_min=PWM_MIN):
        self.pid = controllers
        self.continuous = continuous
        self.pwm_min = pwm_min
        self.stopped = [True] * len(controllers)
        self.settling = [0] * len(controllers)

    def reset(self, *, enabled=False):
        for controller in self.pid:
            controller.reset()
        self.stopped[:] = [not enabled] * len(self.pid)
        self.settling[:] = [0] * len(self.pid)

    def command(self, index, target, position):
        if self.continuous:
            return self.pid[index].update(target, position)
        error = target - position
        if self.stopped[index]:
            if abs(error) <= RELEASE_ERROR:
                self.settling[index] = 0
                return 0
            self.settling[index] += 1
            if self.settling[index] < SETTLING_CYCLES:
                return 0
            self.stopped[index] = False
            self.settling[index] = 0
        if abs(error) <= DEADBAND:
            self.stopped[index] = True
            self.settling[index] = 0
            self.pid[index].reset()
            return 0
        output = max(-PWM_MAX, min(PWM_MAX, self.pid[index].update(target, position)))
        if output and abs(output) < self.pwm_min:
            output = self.pwm_min if output > 0 else -self.pwm_min
        return output
