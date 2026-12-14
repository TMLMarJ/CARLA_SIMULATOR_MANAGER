import threading
from dataclasses import dataclass, replace

import carla
import numpy as np
from PIL import Image

from preview.lidar_sweep import LidarSweepAccumulator, lidar_pose

IMAGE_SENSOR_TYPES = (
    "sensor.camera.rgb",
    "sensor.camera.depth",
    "sensor.camera.semantic_segmentation",
    "sensor.camera.instance_segmentation",
    "sensor.camera.normals",
    "sensor.camera.optical_flow",
    "sensor.camera.dvs",
    "sensor.camera.cosmos_visualization"
)

VALUE_SENSOR_TYPES = (
    "sensor.other.gnss",
    "sensor.other.imu"
)

EVENT_SENSOR_TYPES = (
    "sensor.other.collision",
    "sensor.other.lane_invasion",
    "sensor.other.obstacle",
    "sensor.other.v2x",
    "sensor.other.v2x_custom"
)

LIDAR_SENSOR_TYPES = (
    "sensor.lidar.ray_cast",
    "sensor.lidar.ray_cast_semantic",
)
SPATIAL_SENSOR_TYPES = LIDAR_SENSOR_TYPES + ("sensor.other.radar",)

LIDAR_DIAGNOSTIC_ATTRIBUTES = (
    "range", "channels", "points_per_second", "rotation_frequency",
    "sensor_tick", "dropoff_general_rate", "dropoff_intensity_limit",
    "dropoff_zero_intensity", "horizontal_fov", "upper_fov", "lower_fov",
)


@dataclass(frozen=True)
class LidarMeasurementDiagnostics:
    raw_bytes: int
    raw_points: int
    api_points: int | None
    frame: int | None
    timestamp: float | None
    horizontal_angle: float | None
    frame_step: int | None
    time_step: float | None


SEMANTIC_LIDAR_COLORS = np.array([
    (255, 255, 255),
    (70, 70, 70),
    (100, 40, 40),
    (55, 90, 80),
    (220, 20, 60),
    (153, 153, 153),
    (157, 234, 50),
    (128, 64, 128),
    (244, 35, 232),
    (107, 142, 35),
    (0, 0, 142),
    (102, 102, 156),
    (220, 220, 0),
    (70, 130, 180),
    (81, 0, 81),
    (150, 100, 100),
    (230, 150, 140),
    (180, 165, 180),
    (250, 170, 30),
    (110, 190, 160),
    (170, 120, 50),
    (45, 60, 150),
    (145, 170, 100)
], dtype=np.float32) / 255.0

class SensorPreviewBuffer:
    def __init__(self, blueprint_id):
        self.blueprint_id = blueprint_id
        self.image = None
        self.error = None
        self.started = False
        self.closed = False
        self.image_revision = 0
        self.lock = threading.Lock()

    def on_sensor_image(self, image):
        with self.lock:
            if self.closed:
                return

        try:
            if self.blueprint_id == "sensor.camera.dvs":
                latest_image = self._create_dvs_image(image)
            else:
                if self.blueprint_id == "sensor.camera.optical_flow":
                    image = image.get_color_coded_flow()

                if self.blueprint_id == "sensor.camera.depth":
                    image.convert(carla.ColorConverter.LogarithmicDepth)
                elif self.blueprint_id == "sensor.camera.semantic_segmentation":
                    image.convert(carla.ColorConverter.CityScapesPalette)
                elif self.blueprint_id != "sensor.camera.optical_flow":
                    image.convert(carla.ColorConverter.Raw)

                array = np.frombuffer(image.raw_data, dtype=np.uint8)
                array = np.reshape(array, (image.height, image.width, 4))

                if self.blueprint_id == "sensor.camera.instance_segmentation":
                    latest_image = self._create_instance_image(array)
                else:
                    rgb_array = array[:, :, :3][:, :, ::-1]
                    latest_image = Image.fromarray(rgb_array)

            with self.lock:
                if self.closed:
                    return
                self.image = latest_image
                self.image_revision += 1
        except Exception as error:
            self.set_error(str(error))

    def _create_dvs_image(self, event_array):
        events = np.frombuffer(event_array.raw_data, dtype=np.dtype([
            ("x", np.uint16),
            ("y", np.uint16),
            ("t", np.int64),
            ("pol", np.bool_)
        ]))
        rgb_array = np.zeros((event_array.height, event_array.width, 3), dtype=np.uint8)
        if len(events) > 0:
            positive = events["pol"]
            rgb_array[events["y"][positive], events["x"][positive], 2] = 255
            rgb_array[events["y"][~positive], events["x"][~positive], 0] = 255
        return Image.fromarray(rgb_array)

    def _create_instance_image(self, array):
        blue = array[:, :, 0].astype(np.uint32)
        green = array[:, :, 1].astype(np.uint32)
        semantic = array[:, :, 2].astype(np.uint32)
        instance_id = green * 256 + blue

        red_color = (instance_id * 37 + semantic * 17) % 256
        green_color = (instance_id * 73 + semantic * 29) % 256
        blue_color = (instance_id * 109 + semantic * 43) % 256
        rgb_array = np.stack((red_color, green_color, blue_color), axis=2).astype(np.uint8)
        rgb_array[(instance_id == 0) & (semantic == 0)] = 0
        return Image.fromarray(rgb_array)

    def set_started(self):
        with self.lock:
            if not self.closed:
                self.started = True

    def set_error(self, error):
        with self.lock:
            if not self.closed:
                self.error = error

    def get_snapshot(self):
        with self.lock:
            image = self.image.copy() if self.image is not None else None
            return self.image_revision, image, self.started, self.error

    def close(self):
        with self.lock:
            self.closed = True
            self.image = None
            self.image_revision += 1

class SensorValuesPreviewBuffer:
    def __init__(self, blueprint_id):
        self.blueprint_id = blueprint_id
        self.values = []
        self.error = None
        self.started = False
        self.closed = False
        self.revision = 0
        self.lock = threading.Lock()

    def on_sensor_data(self, data):
        with self.lock:
            if self.closed:
                return

        try:
            if self.blueprint_id == "sensor.other.gnss":
                values = [
                    ("Latitude", f"{data.latitude:.8f} deg"),
                    ("Longitude", f"{data.longitude:.8f} deg"),
                    ("Altitude", f"{data.altitude:.3f} m"),
                    ("Frame", str(data.frame))
                ]
            else:
                values = [
                    ("Accelerometer X", f"{data.accelerometer.x:.4f} m/s^2"),
                    ("Accelerometer Y", f"{data.accelerometer.y:.4f} m/s^2"),
                    ("Accelerometer Z", f"{data.accelerometer.z:.4f} m/s^2"),
                    ("Gyroscope X", f"{data.gyroscope.x:.5f} rad/s"),
                    ("Gyroscope Y", f"{data.gyroscope.y:.5f} rad/s"),
                    ("Gyroscope Z", f"{data.gyroscope.z:.5f} rad/s"),
                    ("Compass", f"{data.compass:.5f} rad / {np.degrees(data.compass):.2f} deg"),
                    ("Frame", str(data.frame))
                ]

            with self.lock:
                if self.closed:
                    return
                self.values = values
                self.revision += 1
        except Exception as error:
            self.set_error(str(error))

    def set_started(self):
        with self.lock:
            if not self.closed:
                self.started = True

    def set_error(self, error):
        with self.lock:
            if not self.closed:
                self.error = error

    def get_snapshot(self):
        with self.lock:
            return self.revision, list(self.values), self.started, self.error

    def close(self):
        with self.lock:
            self.closed = True
            self.values = []
            self.revision += 1

class SensorEventsPreviewBuffer:
    max_events = 30

    def __init__(self, blueprint_id):
        self.blueprint_id = blueprint_id
        self.events = []
        self.error = None
        self.started = False
        self.closed = False
        self.revision = 0
        self.lock = threading.Lock()

    def on_sensor_data(self, data):
        with self.lock:
            if self.closed:
                return

        try:
            rows = self._create_rows(data)
            if not rows:
                return
            with self.lock:
                if self.closed:
                    return
                self.events.extend(rows)
                self.events = self.events[-self.max_events:]
                self.revision += 1
        except Exception as error:
            self.set_error(str(error))

    def _create_rows(self, data):
        if self.blueprint_id == "sensor.other.collision":
            actor = data.other_actor
            impulse = data.normal_impulse
            return [(
                data.frame,
                actor.id if actor is not None else "-",
                actor.type_id if actor is not None else "Unknown",
                f"X: {impulse.x:.3f}, Y: {impulse.y:.3f}, Z: {impulse.z:.3f}"
            )]

        if self.blueprint_id == "sensor.other.lane_invasion":
            markings = ", ".join(
                str(marking.type).replace("LaneMarkingType.", "")
                for marking in data.crossed_lane_markings
            )
            return [(data.frame, markings or "Unknown")]

        if self.blueprint_id == "sensor.other.obstacle":
            actor = data.other_actor
            return [(
                data.frame,
                actor.id if actor is not None else "-",
                actor.type_id if actor is not None else "Unknown",
                f"{data.distance:.3f} m",
                getattr(data, "timestamp", None),
            )]

        rows = []
        for message in data:
            message_data = str(message.get())
            rows.append((data.frame, f"{message.power:.2f} dBm", message_data))
        return rows

    def set_started(self):
        with self.lock:
            if not self.closed:
                self.started = True

    def set_error(self, error):
        with self.lock:
            if not self.closed:
                self.error = error

    def get_snapshot(self):
        with self.lock:
            return self.revision, list(self.events), self.started, self.error

    def close(self):
        with self.lock:
            self.closed = True
            self.events = []
            self.revision += 1

class SpatialSensorPreviewBuffer:
    radar_max_points = 10000

    def __init__(self, blueprint_id):
        self.blueprint_id = blueprint_id
        self.is_lidar = blueprint_id in LIDAR_SENSOR_TYPES
        self.points = np.empty((0, 3), dtype=np.float32)
        self.point_values = np.empty(0, dtype=np.float32)
        self.total_points = 0
        self.error = None
        self.started = False
        self.closed = False
        self.revision = 0
        self.last_frame = None
        self.lidar_diagnostics = None
        self.lidar_attributes = {}
        self.lidar_sweep = LidarSweepAccumulator() if self.is_lidar else None
        self.sweep_snapshot = None
        self.ingest_lock = threading.Lock()
        self.lock = threading.Lock()

    def set_lidar_attributes(self, attributes):
        with self.ingest_lock, self.lock:
            if not self.closed:
                self.lidar_attributes = {
                    key: attributes.get(key) for key in LIDAR_DIAGNOSTIC_ATTRIBUTES
                }
                self.lidar_sweep.configure(self.lidar_attributes)
                self.sweep_snapshot = None

    def on_sensor_data(self, data):
        frame = getattr(data, "frame", None) if self.is_lidar else None
        with self.lock:
            if self.closed or self._is_old_frame(frame):
                return

        try:
            if self.is_lidar:
                # CARLA exposes a borrowed view into the measurement's memory.
                # Retained NumPy arrays must outlive the sensor callback.
                raw_data = bytes(data.raw_data)
                timestamp = getattr(data, "timestamp", None)
                angle = getattr(data, "horizontal_angle", None)
                try:
                    api_points = len(data)
                except TypeError:
                    api_points = None
            if self.blueprint_id == "sensor.lidar.ray_cast":
                points, values, total_points = self._decode_lidar(raw_data)
                record_bytes = 16
            elif self.blueprint_id == "sensor.lidar.ray_cast_semantic":
                points, values, total_points = self._decode_semantic_lidar(raw_data)
                record_bytes = 24
            else:
                points, values, total_points = self._decode_radar(data)

            if self.is_lidar:
                # Snapshots share these arrays with Tk. Later callbacks
                # replace the pair instead of modifying a published frame.
                points.setflags(write=False)
                values.setflags(write=False)

            diagnostics = None
            if self.is_lidar:
                diagnostics = LidarMeasurementDiagnostics(
                    len(raw_data), len(raw_data) // record_bytes, api_points,
                    frame, timestamp, angle, None, None,
                )
            self._publish_measurement(points, values, total_points, diagnostics, data)
        except Exception as error:
            with self.lock:
                if not self.closed and not self._is_old_frame(frame):
                    self.error = str(error)

    def _publish_measurement(self, points, values, total_points, diagnostics, data):
        frame = diagnostics.frame if diagnostics is not None else None
        with self.ingest_lock:
            with self.lock:
                if self.closed or self._is_old_frame(frame):
                    return
                previous = self.lidar_diagnostics
            if diagnostics is not None:
                diagnostics = self._accumulate_lidar(points, values, diagnostics, previous, data)
            with self.lock:
                self.points = points
                self.point_values = values
                self.total_points = total_points
                self.last_frame = frame
                self.lidar_diagnostics = diagnostics
                self.sweep_snapshot = self.lidar_sweep.latest if self.is_lidar else None
                self.revision += 1

    def _accumulate_lidar(self, points, values, current, previous, data):
        if previous is None:
            return current
        frame_step = None
        time_step = None
        if current.frame is not None and previous.frame is not None:
            frame_step = current.frame - previous.frame
        if current.timestamp is not None and previous.timestamp is not None:
            time_step = current.timestamp - previous.timestamp
        self.lidar_sweep.add(
            points, values, lidar_pose(data), frame_step, time_step,
            invalid_records=len(points) != current.raw_points,
        )
        return replace(current, frame_step=frame_step, time_step=time_step)

    def _is_old_frame(self, frame):
        return frame is not None and self.last_frame is not None and frame <= self.last_frame

    @staticmethod
    def _decode_lidar(raw_data):
        data = np.frombuffer(raw_data, dtype="<f4").reshape(-1, 4)
        finite = np.isfinite(data).all(axis=1)
        points = data if finite.all() else data[finite]
        return points[:, :3], points[:, 3], len(data)

    @staticmethod
    def _decode_semantic_lidar(raw_data):
        data = np.frombuffer(raw_data, dtype=np.dtype([
            ("x", "<f4"),
            ("y", "<f4"),
            ("z", "<f4"),
            ("cos_inc_angle", "<f4"),
            ("object_idx", "<u4"),
            ("object_tag", "<u4")
        ]))
        points = np.column_stack((data["x"], data["y"], data["z"]))
        tags = data["object_tag"]
        finite = np.isfinite(points).all(axis=1)
        if not finite.all():
            points, tags = points[finite], tags[finite]
        return points, tags, len(data)

    def _decode_radar(self, measurement):
        data = np.frombuffer(measurement.raw_data, dtype=np.float32)
        data = np.reshape(data, (-1, 4))
        sampled_data = self._sample_data(data)

        velocity = sampled_data[:, 0]
        azimuth = sampled_data[:, 1]
        altitude = sampled_data[:, 2]
        depth = sampled_data[:, 3]
        horizontal_depth = depth * np.cos(altitude)
        points = np.column_stack((
            horizontal_depth * np.cos(azimuth),
            horizontal_depth * np.sin(azimuth),
            depth * np.sin(altitude)
        )).astype(np.float32, copy=False)
        return points, velocity.copy(), len(data)

    def _sample_data(self, data):
        if len(data) <= self.radar_max_points:
            return data
        step = int(np.ceil(len(data) / self.radar_max_points))
        return data[::step][:self.radar_max_points]

    def set_started(self):
        with self.lock:
            if not self.closed:
                self.started = True

    def set_error(self, error):
        with self.lock:
            if not self.closed:
                self.error = error

    def get_snapshot(self, include_diagnostics=False, *, include_sweep=False):
        with self.lock:
            snapshot = (
                self.revision,
                self.points if self.is_lidar else self.points.copy(),
                self.point_values if self.is_lidar else self.point_values.copy(),
                self.total_points,
                self.started,
                self.error
            )
            if include_diagnostics:
                snapshot += (self.lidar_diagnostics, self.lidar_attributes.copy())
            if include_sweep:
                snapshot += (self.sweep_snapshot,)
            return snapshot

    def close(self):
        with self.ingest_lock, self.lock:
            self.closed = True
            self.points = np.empty((0, 3), dtype=np.float32)
            self.point_values = np.empty(0, dtype=np.float32)
            self.total_points = 0
            self.lidar_diagnostics = None
            self.sweep_snapshot = None
            if self.lidar_sweep is not None:
                self.lidar_sweep.clear()
            self.revision += 1

