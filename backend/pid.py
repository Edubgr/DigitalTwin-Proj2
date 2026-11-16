import time


class PID:
    def __init__(
        self,
        kp=1.5,
        ki=0.0,
        kd=0.02,
        output_min=-255,
        output_max=255,
        time_fn=None,
        quantize_output=True,
        derivative_on_measurement=False,
        derivative_filter_tau=0.0,
        conditional_integration=False,
    ):
        self.kp = kp
        self.ki = ki
        self.kd = kd

        self.output_min = output_min
        self.output_max = output_max

        self.integral = 0.0
        self.previous_error = 0.0
        self.previous_time = None

        self._time_fn = time_fn or time.perf_counter
        self.quantize_output = quantize_output
        self.derivative_on_measurement = derivative_on_measurement
        self.derivative_filter_tau = derivative_filter_tau
        self.conditional_integration = conditional_integration
        self.previous_measurement = None
        self.filtered_derivative = 0.0

    def update(self, target, current):

        now = self._time_fn()

        error = target - current

        if self.previous_time is None:
            dt = 0.01
        else:
            dt = now - self.previous_time

            if dt <= 0:
                dt = 0.01

        candidate_integral = max(-100, min(100, self.integral + error * dt))
        if self.derivative_on_measurement:
            derivative = (
                0.0
                if self.previous_measurement is None
                else -(current - self.previous_measurement) / dt
            )
        else:
            derivative = (error - self.previous_error) / dt
        if self.derivative_filter_tau > 0:
            alpha = dt / (self.derivative_filter_tau + dt)
            self.filtered_derivative += alpha * (derivative - self.filtered_derivative)
        else:
            self.filtered_derivative = derivative
        derivative = self.filtered_derivative

        candidate_output = self.kp * error + self.ki * candidate_integral + self.kd * derivative
        drives_saturation = (candidate_output > self.output_max and error > 0) or (
            candidate_output < self.output_min and error < 0
        )
        if not self.conditional_integration or not drives_saturation:
            self.integral = candidate_integral

        output = self.kp * error + self.ki * self.integral + self.kd * derivative

        output = max(self.output_min, min(self.output_max, output))

        self.previous_error = error
        self.previous_time = now
        self.previous_measurement = current

        return int(output) if self.quantize_output else output

    def reset(self):

        self.integral = 0.0
        self.previous_error = 0.0
        self.previous_time = None
        self.previous_measurement = None
        self.filtered_derivative = 0.0
