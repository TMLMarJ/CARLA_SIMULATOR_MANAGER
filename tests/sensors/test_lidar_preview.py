import queue
import struct
import threading
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np
import carla
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from gui.tabs.sensors import CustomSensorFrame
from gui.windows.sensor_preview import SpatialSensorPreviewTop
from preview.sensor_buffers import SEMANTIC_LIDAR_COLORS, SpatialSensorPreviewBuffer
from services.sensors import SensorService


LIDAR = "sensor.lidar.ray_cast"
SEMANTIC_LIDAR = "sensor.lidar.ray_cast_semantic"


def measurement(raw_data, frame=1, timestamp=None, transform=None):
    return SimpleNamespace(
        raw_data=raw_data, frame=frame, timestamp=timestamp,
        transform=transform if transform is not None else carla.Transform(),
        horizontal_angle=0.0,
    )


def configure_sweep(buffer, **attributes):
    buffer.set_lidar_attributes({
        "range": "50", "rotation_frequency": "10", "horizontal_fov": "360",
        "upper_fov": "10", "lower_fov": "-30",
        **attributes,
    })


class LidarPreviewTests(unittest.TestCase):
    def test_latest_frame_and_sweep_own_data_from_recycled_callback_memory(self):
        for kind, raw, expected in (
            (LIDAR, struct.pack("<ffff", 1, 2, 3, 0.125), 0.125),
            (SEMANTIC_LIDAR, struct.pack("<ffffII", 1, 2, 3, 0.5, 20, 7), 7),
        ):
            with self.subTest(kind=kind):
                buffer = SpatialSensorPreviewBuffer(kind)
                configure_sweep(buffer)
                buffer.on_sensor_data(measurement(b"", 1, 0.0))
                storage = bytearray(raw)
                buffer.on_sensor_data(measurement(memoryview(storage).toreadonly(), 2, 0.05))
                storage[:] = b"\xff" * len(raw)
                latest = buffer.get_snapshot()
                np.testing.assert_array_equal(latest[1], [[1, 2, 3]])
                np.testing.assert_array_equal(latest[2], [expected])

                buffer.on_sensor_data(measurement(raw, 3, 0.10))
                sweep = buffer.get_snapshot(include_sweep=True)[-1]
                np.testing.assert_array_equal(sweep.points, [[1, 2, 3], [1, 2, 3]])
                np.testing.assert_array_equal(sweep.values, [expected, expected])

    def test_renderer_uses_lowest_color_for_nonfinite_intensity(self):
        view = SpatialSensorPreviewTop.__new__(SpatialSensorPreviewTop)
        view.is_lidar = True
        view.blueprint_id = LIDAR
        view.axes = Figure().add_subplot(projection="3d")
        view.fast_preview = SimpleNamespace(get=lambda: False)
        view._create_lidar_markers()
        points = np.array([[1, 2, 3], [4, 5, 6]], dtype=np.float32)
        with np.errstate(invalid="raise"):
            self.assertEqual(2, view._update_points(points, np.array([np.nan, 1.0]), 2))
        np.testing.assert_array_equal(view.lidar_markers[0].get_data_3d(), [[1], [2], [3]])

    def test_sweep_boundaries_use_simulation_time_not_reported_angle(self):
        buffer = SpatialSensorPreviewBuffer(LIDAR)
        configure_sweep(buffer)
        for frame, timestamp in enumerate((0.0, 0.02, 0.055, 0.085), start=1):
            buffer.on_sensor_data(measurement(struct.pack("<ffff", frame, 0, 0, 0.5), frame, timestamp))
        self.assertIsNone(buffer.get_snapshot(include_sweep=True)[-1])
        buffer.on_sensor_data(measurement(struct.pack("<ffff", 5, 0, 0, 0.5), 5, 0.102))
        first = buffer.get_snapshot(include_sweep=True)[-1]
        self.assertIsNone(first.incomplete_reason)
        self.assertAlmostEqual(0.102, first.duration)
        self.assertEqual(4, first.packet_count)
        np.testing.assert_array_equal(first.points[:, 0], [2, 3, 4, 5])

        # A pause or a stale packet cannot advance or replace the sweep.
        buffer.on_sensor_data(measurement(b"", 5, 0.102))
        buffer.on_sensor_data(measurement(b"", 4, 0.085))
        self.assertIs(first, buffer.get_snapshot(include_sweep=True)[-1])
        for frame, timestamp in ((6, 0.15), (7, 0.202)):
            buffer.on_sensor_data(measurement(struct.pack("<ffff", frame, 0, 0, 0.5), frame, timestamp))
        second = buffer.get_snapshot(include_sweep=True)[-1]
        self.assertIsNone(second.incomplete_reason)
        np.testing.assert_array_equal(second.points[:, 0], [6, 7])

    def test_gaps_and_restricted_field_of_view_prevent_complete_status(self):
        raw = struct.pack("<ffff", 1, 2, 3, 0.5)
        for attributes, timeline, reason in (
            ({"sensor_tick": "0.05"}, [(1, 0.0), (3, 0.05), (5, 0.1)], "missing frames"),
            ({}, [(1, 0.0), (2, 0.03), (20, 1.0)], "missing frames"),
            ({"horizontal_fov": "180"}, [(1, 0.0), (2, 0.1)], "horizontal FOV below 360° or unavailable"),
        ):
            with self.subTest(timeline=timeline):
                buffer = SpatialSensorPreviewBuffer(LIDAR)
                configure_sweep(buffer, **attributes)
                for frame, timestamp in timeline:
                    buffer.on_sensor_data(measurement(raw, frame, timestamp))
                sweep = buffer.get_snapshot(include_sweep=True)[-1]
                self.assertEqual(reason, sweep.incomplete_reason)
                self.assertEqual(1 if timeline[-1][1] == 1.0 else len(timeline) - 1, len(sweep.points))

    def test_compensated_sweep_aligns_stationary_point_for_both_sensor_types(self):
        positions = (
            carla.Transform(carla.Location(x=1)),
            carla.Transform(carla.Location(x=3, y=1), carla.Rotation(yaw=90)),
        )
        for kind in (LIDAR, SEMANTIC_LIDAR):
            with self.subTest(kind=kind):
                buffer = SpatialSensorPreviewBuffer(kind)
                configure_sweep(buffer)
                buffer.on_sensor_data(measurement(b"", 1, 0))
                for frame, xyz, pose in zip((2, 3), ((4, 2, 1), (1, -2, 1)), positions):
                    if kind == LIDAR:
                        raw = struct.pack("<ffff", *xyz, 0.125)
                    else:
                        raw = struct.pack("<ffffII", *xyz, 0.5, 20, 7)
                    buffer.on_sensor_data(measurement(raw, frame, (frame - 1) * 0.05, pose))
                sweep = buffer.get_snapshot(include_sweep=True)[-1]
                self.assertIsNone(sweep.incomplete_reason)
                np.testing.assert_allclose(sweep.points, [[1, -2, 1], [1, -2, 1]], atol=1e-6)
                np.testing.assert_array_equal(sweep.values, [0.125, 0.125] if kind == LIDAR else [7, 7])
                self.assertFalse(sweep.points.flags.writeable)

    def test_packets_without_a_pose_or_a_ray_budget_leave_sweep_incomplete(self):
        raw = struct.pack("<ffff", 1, 2, 3, 0.5)
        for attributes, pose, reason in (
            ({}, SimpleNamespace(), "sensor pose unavailable"),
            ({"channels": "32", "points_per_second": "50"}, carla.Transform(), "step too short for a ray"),
        ):
            with self.subTest(reason=reason):
                buffer = SpatialSensorPreviewBuffer(LIDAR)
                configure_sweep(buffer, **attributes)
                buffer.on_sensor_data(measurement(raw, 1, 0.0, pose))
                buffer.on_sensor_data(measurement(raw, 2, 0.1, pose))
                _, points, _, _, _, _, sweep = buffer.get_snapshot(include_sweep=True)
                self.assertEqual(1, len(points))
                self.assertEqual(0, len(sweep.points))
                self.assertEqual(reason, sweep.incomplete_reason)

    def test_sweep_memory_is_bounded_and_close_releases_both_windows(self):
        buffer = SpatialSensorPreviewBuffer(LIDAR)
        configure_sweep(buffer, rotation_frequency="0.001")
        buffer.lidar_sweep.max_points = 5
        buffer.lidar_sweep.max_packets = 2
        for frame in range(1, 21):
            count = 3 if frame <= 10 else 1
            raw = struct.pack("<ffff", 1, 2, 3, 0.5) * count
            buffer.on_sensor_data(measurement(raw, frame, frame * 0.01))
            sweep = buffer.get_snapshot(include_sweep=True)[-1]
            if sweep is not None:
                self.assertLessEqual(len(sweep.points), 5)
                self.assertLessEqual(sweep.packet_count, 2)
        self.assertEqual("packet buffer limit", sweep.incomplete_reason)
        buffer.close()
        self.assertIsNone(buffer.get_snapshot(include_sweep=True)[-1])
        self.assertEqual([], buffer.lidar_sweep._packets)

    def test_diagnostics_distinguish_raw_api_decoded_and_sample_timing(self):
        class Measurement:
            raw_data = (
                struct.pack("<ffff", 1, 2, 3, 0.5)
                + struct.pack("<ffff", float("nan"), 2, 3, 0.5)
            )
            frame = 10
            timestamp = 2.0
            horizontal_angle = 0.75

            def __len__(self):
                return 2

        buffer = SpatialSensorPreviewBuffer(LIDAR)
        first = Measurement()
        second = Measurement()
        second.frame = 12
        second.timestamp = 2.012
        buffer.on_sensor_data(first)
        buffer.on_sensor_data(second)
        buffer.on_sensor_data(first)

        _, points, _, total, _, error, meta, _ = buffer.get_snapshot(include_diagnostics=True)
        self.assertIsNone(error)
        self.assertEqual((32, 2, 2, 2, 1), (
            meta.raw_bytes, meta.raw_points, meta.api_points, total, len(points),
        ))
        self.assertEqual((12, 2.012, 0.75, 2), (
            meta.frame, meta.timestamp, meta.horizontal_angle, meta.frame_step,
        ))
        self.assertAlmostEqual(0.012, meta.time_step)

    def test_listener_copies_runtime_attributes_for_the_selected_sensor(self):
        sensor = mock.Mock(is_alive=True, attributes={
            "range": "50.0", "points_per_second": "100000", "dropoff_general_rate": "0.45",
        })
        sensor.is_listening.return_value = False
        sensor.listen.side_effect = lambda callback: callback(measurement(
            struct.pack("<ffff", 1, 2, 3, 0.5),
        ))
        other = mock.Mock()
        database = SimpleNamespace(
            lock=threading.Lock(),
            sensors_db=SimpleNamespace(sensors={1: sensor, 2: other}),
        )
        service = SensorService(database, None, set(), {})
        buffer = SpatialSensorPreviewBuffer(LIDAR)

        service.start_preview({
            "sensor_id": 1,
            "preview_buffer": buffer,
            "image_callback": buffer.on_sensor_data,
        })

        _, points, _, _, started, error, meta, attributes = buffer.get_snapshot(
            include_diagnostics=True,
        )
        self.assertEqual((1, 1), (len(points), meta.raw_points))
        self.assertEqual("50.0", attributes["range"])
        self.assertEqual("100000", attributes["points_per_second"])
        self.assertEqual("0.45", attributes["dropoff_general_rate"])
        self.assertTrue(started)
        self.assertIsNone(error)
        sensor.listen.assert_called_once_with(buffer.on_sensor_data)
        other.listen.assert_not_called()

    def test_standard_lidar_uses_all_points_and_sensor_local_coordinates(self):
        source = np.zeros((12001, 4), dtype="<f4")
        source[:, 0] = np.arange(len(source))
        source[:, 1:] = [-2.0, 3.0, 0.125]
        buffer = SpatialSensorPreviewBuffer(LIDAR)
        buffer.on_sensor_data(measurement(source.tobytes()))

        revision, points, intensity, total, _, error = buffer.get_snapshot()
        self.assertEqual(1, revision)
        self.assertEqual(12001, total)
        self.assertIsNone(error)
        np.testing.assert_array_equal(points, source[:, :3])
        np.testing.assert_array_equal(intensity, source[:, 3])
        self.assertIs(points, buffer.get_snapshot()[1])
        self.assertFalse(points.flags.writeable)

    def test_semantic_lidar_reads_coordinates_and_unsigned_tags(self):
        raw = (
            struct.pack("<ffffII", 1.0, 2.0, -3.0, 0.75, 4_000_000_000, 10)
            + struct.pack("<ffffII", -2.0, 4.0, 0.0, 0.25, 2, 4_000_000_000)
        )
        buffer = SpatialSensorPreviewBuffer(SEMANTIC_LIDAR)
        buffer.on_sensor_data(measurement(raw))
        _, points, tags, total, _, error = buffer.get_snapshot()

        self.assertEqual(2, total)
        self.assertIsNone(error)
        np.testing.assert_array_equal(points, [[1.0, 2.0, -3.0], [-2.0, 4.0, 0.0]])
        np.testing.assert_array_equal(tags, [10, 4_000_000_000])

    def test_newest_measurement_wins_and_empty_frames_clear_points(self):
        for blueprint_id, raw in (
            (LIDAR, struct.pack("<ffff", 1.0, 2.0, 3.0, 0.125)),
            (SEMANTIC_LIDAR, struct.pack("<ffffII", 1.0, 2.0, 3.0, 0.25, 17, 7)),
        ):
            with self.subTest(blueprint_id=blueprint_id):
                buffer = SpatialSensorPreviewBuffer(blueprint_id)
                buffer.on_sensor_data(measurement(raw, frame=2))
                buffer.on_sensor_data(measurement(b"", frame=3))
                buffer.on_sensor_data(measurement(raw, frame=1))
                revision, points, colors, total, _, error = buffer.get_snapshot()
                self.assertEqual(2, revision)
                self.assertEqual((0, 3), points.shape)
                self.assertEqual(0, len(colors))
                self.assertEqual(0, total)
                self.assertIsNone(error)

    def test_radar_keeps_existing_sampling_and_velocity_colors(self):
        source = np.tile(np.array([2.0, 0.0, 0.0, 4.0], dtype=np.float32), (12000, 1))
        buffer = SpatialSensorPreviewBuffer("sensor.other.radar")
        buffer.on_sensor_data(measurement(source.tobytes()))

        _, points, velocities, total, _, error = buffer.get_snapshot()
        self.assertEqual(12000, total)
        self.assertEqual(6000, len(points))
        np.testing.assert_array_equal(points[0], [4.0, 0.0, 0.0])
        self.assertEqual(2.0, velocities[0])
        self.assertIsNone(error)

    def test_axes_use_range_and_fov_and_keep_user_camera(self):
        view = SpatialSensorPreviewTop.__new__(SpatialSensorPreviewTop)
        view.axes = Figure().add_subplot(projection="3d")
        view.lidar_axes_initialized = False
        view._set_lidar_limits({"range": "50", "lower_fov": "-30", "upper_fov": "10"})
        bounds = np.array([view.axes.get_xlim(), view.axes.get_ylim(), view.axes.get_zlim()])
        np.testing.assert_allclose(bounds, [[-52.5, 52.5], [-52.5, 52.5], [-27.5, 11.182409]], atol=1e-6)
        ratio = view.axes.get_box_aspect() / np.diff(bounds, axis=1).ravel()
        np.testing.assert_allclose(ratio, np.repeat(ratio[0], 3))
        view.axes.view_init(elev=15, azim=65)
        view._set_lidar_limits({"range": "30"})
        self.assertEqual((15, 65), (view.axes.elev, view.axes.azim))
        np.testing.assert_array_equal(view.axes.get_xlim(), bounds[0])

    def test_render_updates_existing_markers_and_fast_mode_is_reversible(self):
        for blueprint_id in (LIDAR, SEMANTIC_LIDAR):
            with self.subTest(blueprint_id=blueprint_id):
                view = SpatialSensorPreviewTop.__new__(SpatialSensorPreviewTop)
                view.is_lidar = True
                view.blueprint_id = blueprint_id
                view.figure = Figure()
                view.axes = view.figure.add_subplot(projection="3d")
                view.fast_preview = mock.Mock()
                view._style_lidar_axes()
                view._create_lidar_markers()
                canvas = FigureCanvasAgg(view.figure)
                points = np.arange(60, dtype=np.float32).reshape(-1, 3)
                colors = np.linspace(0, 1, num=len(points), dtype=np.float32)
                if blueprint_id == SEMANTIC_LIDAR:
                    colors = np.full(len(points), 10, dtype=np.uint32)
                    colors[-1] = 4_000_000_000
                view.fast_lidar_point_limit = 10

                for fast, count in ((False, 20), (True, 10), (False, 20)):
                    view.fast_preview.get.return_value = fast
                    rendered = view._update_points(points, colors, len(points))
                    canvas.draw()
                    self.assertEqual(count, sum(
                        len(markers.get_data_3d()[0]) for markers in view.lidar_markers
                    ))
                    self.assertEqual(count, rendered)

                if blueprint_id == SEMANTIC_LIDAR:
                    markers = view.lidar_markers[10]
                    np.testing.assert_array_equal(markers.get_color(), SEMANTIC_LIDAR_COLORS[10])
                    np.testing.assert_array_equal(np.array(markers.get_data_3d()).T, points[:-1])
                    fallback = view.lidar_markers[-1]
                    np.testing.assert_array_equal(np.array(fallback.get_data_3d()).T, points[-1:])

                view._update_points(points[:0], colors[:0], 0)
                canvas.draw()
                self.assertTrue(all(
                    len(markers.get_data_3d()[0]) == 0 for markers in view.lidar_markers
                ))

    def test_tk_modes_and_cleanup_on_remove_world_change_and_disconnect(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display is unavailable: {error}")
        self.addCleanup(root.destroy)
        root.withdraw()
        frame = CustomSensorFrame.__new__(CustomSensorFrame)
        tk.Frame.__init__(frame, root)
        frame.preview_windows = {}
        frame.event_check = None
        controller = SimpleNamespace(
            carla=mock.Mock(),
            refresh_actor_tables=mock.Mock(),
            database=SimpleNamespace(
                lock=threading.Lock(),
                simulation_snapshot={"frame": 11, "delta_seconds": 0.005},
            ),
        )
        frame.controller = controller
        frame.database = SimpleNamespace(sensor_event_queue=queue.Queue())

        sensor_id = 1
        for action in ("remove", "world change", "disconnect"):
            preview = SpatialSensorPreviewTop(
                frame, controller, sensor_id, "Test LiDAR", LIDAR,
                lambda sensor_id=sensor_id: frame.preview_windows.pop(sensor_id),
            )
            frame.preview_windows[sensor_id] = preview
            self.assertEqual("Full Sweep", preview.lidar_view.get())
            self.assertIsNone(preview.preview_buffer.get_snapshot(include_sweep=True)[-1])
            configure_sweep(preview.preview_buffer)
            preview.show_diagnostics.set(True)
            preview._toggle_diagnostics()
            for frame_id, timestamp in enumerate((0.0, 0.04, 0.10), start=1):
                preview.preview_buffer.on_sensor_data(measurement(
                    struct.pack("<ffff", 1.0, 2.0, 3.0, 0.125), frame_id, timestamp,
                ))
            preview.after_cancel(preview.refresh_job)
            preview._refresh_plot()
            self.assertIn("Accumulated Points: 2", preview.point_count_var.get())
            self.assertIn("Rendered Points: 2", preview.point_count_var.get())
            self.assertIn("Complete sweep", preview.point_count_var.get())
            text = preview.diagnostics_label.cget("text")
            for expected in ("Raw Points: 1 (16 bytes)", "Decoded Points: 1",
                             "Rendered Points: 2", "Sensor Frame: 3", "World delta: 0.0050 s"):
                self.assertIn(expected, text)
            preview.axes.view_init(elev=29, azim=21)
            for mode, count in (("Latest Frame", 1), ("Full Sweep", 2)):
                preview.lidar_view.set(mode)
                preview._invalidate_plot()
                preview.after_cancel(preview.refresh_job)
                preview._refresh_plot()
                self.assertIn(f"Rendered Points: {count}", preview.point_count_var.get())
                self.assertEqual(mode, preview.lidar_view.get())
                self.assertEqual((29, 21), (preview.axes.elev, preview.axes.azim))
            preview.canvas.draw_idle = mock.Mock(wraps=preview.canvas.draw_idle)
            preview.after_cancel(preview.refresh_job)
            preview._refresh_plot()
            preview.canvas.draw_idle.assert_not_called()
            if action == "remove":
                frame.database.sensor_event_queue.put(("sensor_removed", sensor_id))
                frame.check_sensor_events()
            elif action == "world change":
                frame.after_cancel(frame.event_check)
                frame.database.sensor_event_queue.put(("sensors_cleared", None))
                frame.check_sensor_events()
            else:
                frame.destroy()
            preview.preview_buffer.on_sensor_data(measurement(b"", frame=2))
            self.assertTrue(preview.preview_buffer.closed)
            self.assertEqual(0, len(preview.preview_buffer.get_snapshot()[1]))
            self.assertIsNone(preview.preview_buffer.get_snapshot(include_sweep=True)[-1])
            self.assertIsNone(preview.refresh_job)
            self.assertNotIn(sensor_id, frame.preview_windows)

        self.assertEqual(
            [mock.call(1), mock.call(1), mock.call(1)],
            controller.carla.stop_sensor_preview.call_args_list,
        )
        self.assertEqual(3, controller.carla.start_sensor_preview.call_count)
