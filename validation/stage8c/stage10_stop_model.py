"""Disconnected stop-policy model; requests do not operate an interlock."""
import math


class StopModel:
    def __init__(self, minimum, maximum, acceleration):
        if not (math.isfinite(minimum) and math.isfinite(maximum)
                and math.isfinite(acceleration) and minimum < maximum
                and acceleration > 0):
            raise ValueError("invalid modeled limits")
        self.minimum = minimum
        self.maximum = maximum
        self.acceleration = acceleration
        self.state = "running"
        self.fault = None
        self.safety_reason = None
        self.pending_command = None

    def command(self, target):
        if self.state != "running":
            raise RuntimeError("excitation is latched off")
        if not math.isfinite(target):
            raise ValueError("invalid target")
        self.pending_command = target

    def stop(self, reason, position, velocity, trustworthy, independent=False):
        self.pending_command = None
        if self.state == "safety_request":
            return
        if reason != "normal" and self.fault is None:
            self.fault = reason
        if independent or not trustworthy:
            self.state = "safety_request"
            self.safety_reason = reason
            return
        target = self._endpoint(position, velocity)
        if target is None:
            self.state = "safety_request"
            self.safety_reason = "braking_unavailable"
        else:
            self.state = "fault_braking" if self.fault else "normal_braking"

    def braking_target(self, position, velocity, trustworthy):
        if self.state not in ("normal_braking", "fault_braking"):
            raise RuntimeError("braking is not permitted")
        target = self._endpoint(position, velocity) if trustworthy else None
        if target is None:
            self.state = "safety_request"
            self.safety_reason = "braking_unavailable"
        return target

    def _endpoint(self, position, velocity):
        if not math.isfinite(position) or not math.isfinite(velocity):
            return None
        target = position + velocity * abs(velocity) / (2 * self.acceleration)
        if not self.minimum <= position <= self.maximum:
            return None
        return target if self.minimum <= target <= self.maximum else None
