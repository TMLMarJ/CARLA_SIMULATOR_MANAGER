import math
from dataclasses import dataclass

import numpy as np


def lidar_attribute(attributes, name, default):
    try:
        value = float(attributes.get(name))
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


@dataclass(frozen=True)
class LidarSweep:
    points: np.ndarray
    values: np.ndarray
    duration: float
    packet_count: int
    incomplete_reason: str | None


class LidarSweepAccumulator:
    """Assemble bounded, consecutive scan windows on the sensor callback."""

    max_points = 250_000
    max_packets = 512

    def __init__(self):
        self.period = None
        self.full_fov = False
        self.minimum_step = 0.0
        self.clear()

    def configure(self, attributes):
        frequency = lidar_attribute(attributes, "rotation_frequency", 0.0)
        horizontal_fov = lidar_attribute(attributes, "horizontal_fov", 0.0)
        channels = lidar_attribute(attributes, "channels", 0.0)
        points_per_second = lidar_attribute(attributes, "points_per_second", 0.0)
        self.period = 1.0 / frequency if frequency > 0 else None
        self.full_fov = math.isclose(horizontal_fov, 360.0, abs_tol=0.01)
        self.minimum_step = 0.5 * channels / points_per_second if points_per_second > 0 else 0.0
        self.clear()

    def clear(self):
        self.latest = None
        self._reset_window()

    def _reset_window(self):
        self._packets = []
        self._point_count = 0
        self._duration = 0.0
        self._incomplete_reason = None

    def add(self, points, values, pose, frame_step, time_step, invalid_records=False):
        # The first packet has no known start time. It can still be shown
        # as Latest Frame while a sweep is being collected.
        if self.period is None or time_step is None or not math.isfinite(time_step):
            return
        if time_step <= 0:
            if time_step < 0:
                self.clear()
            return

        consecutive = frame_step == 1
        long_gap = not consecutive and time_step >= self.period
        if long_gap:
            self._reset_window()
        else:
            self._duration += time_step

        if not consecutive:
            self._incomplete_reason = "missing frames"
        elif time_step + 1e-7 < self.minimum_step:
            # CARLA may resend the previous detections when the ray
            # budget rounds to zero. Do not accumulate that packet.
            self._incomplete_reason = "step too short for a ray"
            pose = None
        elif invalid_records:
            self._incomplete_reason = "invalid point records"

        if pose is None:
            self._incomplete_reason = self._incomplete_reason or "sensor pose unavailable"
        elif self._point_count + len(points) > self.max_points:
            self._incomplete_reason = "point buffer limit"
            self._publish(values.dtype)
            return
        else:
            self._packets.append((points, values, pose))
            self._point_count += len(points)

        if len(self._packets) >= self.max_packets:
            self._incomplete_reason = self._incomplete_reason or "packet buffer limit"
            self._publish(values.dtype)
        elif long_gap or self._duration + 1e-7 >= self.period:
            self._publish(values.dtype)

    def _publish(self, value_dtype):
        xyz = np.empty((self._point_count, 3), dtype=np.float32)
        values = np.empty(self._point_count, dtype=value_dtype)
        if self._packets:
            reference = self._packets[-1][2]
            world_to_reference = reference[:3, :3]
            offset = 0
            for packet_points, packet_values, pose in self._packets:
                end = offset + len(packet_points)
                rotation = pose[:3, :3].T @ world_to_reference
                translation = (pose[:3, 3] - reference[:3, 3]) @ world_to_reference
                xyz[offset:end] = packet_points @ rotation + translation
                values[offset:end] = packet_values
                offset = end
        xyz.setflags(write=False)
        values.setflags(write=False)
        reason = self._incomplete_reason
        if reason is None and not self.full_fov:
            reason = "horizontal FOV below 360° or unavailable"
        self.latest = LidarSweep(
            xyz, values, self._duration, len(self._packets), reason,
        )
        self._reset_window()


def lidar_pose(measurement):
    try:
        matrix = np.asarray(measurement.transform.get_matrix(), dtype=np.float64)
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return None
    return matrix if matrix.shape == (4, 4) and np.isfinite(matrix).all() else None
