import queue
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as Record
from unittest.mock import Mock, patch

from core.controller import CarlaController
from gui.formatting import FloatField
from gui.responsiveness import TkProbe, summarize
from gui.tabs.pedestrians import CustomPedestrianFrame
from gui.tabs.static_objects import CustomStaticObjectFrame
from gui.tabs.vehicles import CustomVehicleFrame
from gui.tabs.world import CustomWorldAndWeatherFrame
from gui.widgets.actor_preview import GhostPreview, preview_spinbox
from gui.windows.sensor_preview import obstacle_rows
from preview.sensor_buffers import SensorEventsPreviewBuffer
from services.blueprints import BlueprintService


class ObstacleTests(unittest.TestCase):
    def setUp(self):
        self.buffer = SensorEventsPreviewBuffer("sensor.other.obstacle")

    def add(self, frame, timestamp, actor_id, distance):
        actor = Record(id=actor_id, type_id="vehicle.test") if actor_id else None
        self.buffer.on_sensor_data(Record(frame=frame, timestamp=timestamp,
                                          other_actor=actor, distance=distance))

    def test_slow_sensor_and_changing_distance(self):
        self.add(100, 1.0, 7, 9.0)
        self.add(104, 1.2, 7, 3.15)
        events = self.buffer.get_snapshot()[1]
        self.assertIsInstance(events[0][0], int)
        self.assertIsInstance(events[0][1], int)
        self.assertEqual(obstacle_rows(events, 0.2),
                         [("100\u2013104", 7, "vehicle.test", 2, "3.150 m")])
        self.assertEqual(len(obstacle_rows(events)), 2)

    def test_missing_periods_unknown_actors_and_long_gap(self):
        for frame, timestamp, actor in [(1, 0, 5), (5, .2, 5), (7, .3, 6),
                                        (9, .4, None), (11, .5, None),
                                        (13, .6, 6), (14, 2, 6)]:
            self.add(frame, timestamp, actor, 1)
        self.assertEqual(len(obstacle_rows(self.buffer.get_snapshot()[1], .1)), 7)

    def test_snapshot_rollover(self):
        for i in range(35):
            self.add(i * 2, i * .1, 17, i)
        events = self.buffer.get_snapshot()[1]
        self.assertEqual(len(events), 30)
        for _ in range(2):
            self.assertEqual(obstacle_rows(events, .1),
                             [("10\u201368", 17, "vehicle.test", 30, "34.000 m")])

    def test_distinct_collision_impulses_and_lane_events(self):
        collision = SensorEventsPreviewBuffer("sensor.other.collision")
        lane = SensorEventsPreviewBuffer("sensor.other.lane_invasion")
        for i in (1, 2):
            collision.on_sensor_data(Record(frame=i, other_actor=Record(id=4, type_id="car"),
                                            normal_impulse=Record(x=i, y=0, z=0)))
            lane.on_sensor_data(Record(frame=i, crossed_lane_markings=[]))
        entries = collision.get_snapshot()[1]
        self.assertEqual(len(entries), 2)
        self.assertNotEqual(entries[0][3], entries[1][3])
        self.assertEqual(lane.get_snapshot()[1], [(1, "Unknown"), (2, "Unknown")])


class FormTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.geometry("350x180+5000+5000")
        self.addCleanup(self.root.destroy)

    def test_ghost_commits_and_precision(self):
        for kind in (CustomVehicleFrame, CustomPedestrianFrame, CustomStaticObjectFrame):
            with self.subTest(kind=kind):
                frame = kind.__new__(kind)
                api = object.__new__(CarlaController)
                api.command_queue = queue.Queue()
                frame.controller = Record(active_preview_frame=frame, carla=api)
                preview = GhostPreview(None, frame.controller)
                for key in ("x", "y", "z", "pitch", "yaw", "roll"):
                    setattr(frame, key + "_position_var", FloatField(self.root, 0.0))
                frame.x_position_var.set(335.489990234375)
                var = frame.yaw_position_var
                field = preview_spinbox(self.root, frame, preview, var)
                field.pack()
                self.root.update()
                field.focus_force()
                self.root.update()
                for text in ("-", ".", "NaN", "1e"):
                    field.set(text)
                    field.event_generate("<Return>")
                    field.event_generate("<FocusOut>")
                    self.assertTrue(api.command_queue.empty())
                field.set("12.345678")
                self.assertTrue(api.command_queue.empty())
                field.event_generate("<Return>")
                command, transform = api.command_queue.get_nowait()
                self.assertEqual(command, "set_ghost_transform")
                self.assertEqual(transform.location.x, 335.489990234375)
                self.assertAlmostEqual(transform.rotation.yaw, 12.345678, places=5)
                field.event_generate("<<Increment>>")
                self.assertAlmostEqual(var.get(), 12.355678)
                self.assertAlmostEqual(api.command_queue.get_nowait()[1].rotation.yaw,
                                       12.355678, places=5)
                field.event_generate("<<Decrement>>")
                self.assertAlmostEqual(api.command_queue.get_nowait()[1].rotation.yaw,
                                       12.345678, places=5)
                field.set("90")
                field.event_generate("<FocusOut>")
                self.assertEqual(api.command_queue.get_nowait()[1].rotation.yaw, 90)
                preview.set_enabled(False)
                field.event_generate("<<Increment>>")
                preview.set_enabled(True)
                frame.controller.active_preview_frame = None
                field.event_generate("<<Increment>>")
                self.assertTrue(api.command_queue.empty())
                field.destroy()

    def test_weather_labels_and_negative_values(self):
        frame = Record(weather_control_frame=ttk.Frame(self.root), default_color="white",
                       text_color="black", weather_presets_data={}, update_weather_variables=Mock(),
                       _apply_weather_data=Mock(), _refresh_weather=Mock())
        CustomWorldAndWeatherFrame._weather_control_frame_setup(frame)
        labels = [child.cget("text") for column in frame.weather_control_frame.grid_slaves(row=2)
                  for child in column.winfo_children() if isinstance(child, tk.Label)]
        self.assertEqual(len(labels), 14)
        self.assertIn("Sun Altitude Angle (\N{DEGREE SIGN})", labels)
        self.assertIn("Wetness (%)", labels)
        self.assertIn("Fog Distance (m)", labels)
        self.assertFalse(any("0-100" in label or ">0" in label for label in labels))
        for field in frame.weather_fields.values():
            field.set_value(-1.0)
            self.assertEqual(field.get(), "-1.000")
            self.assertEqual(field.get_value(), -1.0)


class ReplacementTests(unittest.TestCase):
    def test_unknown_and_read_only_fields_rejected(self):
        blueprint = Mock(id="vehicle.test")
        for exists in (False, True):
            blueprint.has_attribute.return_value = exists
            blueprint.get_attribute.return_value.is_modifiable = False
            with self.assertRaises(ValueError):
                BlueprintService.validate_replacement(blueprint, {"x": 1})
        blueprint.set_attribute.assert_not_called()
        blueprint.get_attribute.return_value.is_modifiable = True
        blueprint.set_attribute.side_effect = ValueError("invalid")
        with self.assertRaisesRegex(ValueError, "invalid"):
            BlueprintService.validate_replacement(blueprint, {"x": 1})

    @patch("tkinter.messagebox.askyesno", return_value=False)
    def test_cancel_before_changes(self, confirm):
        frame = Mock()
        frame.actor_model = {"model": "static.prop.test"}
        for cls, module in [(CustomPedestrianFrame, "pedestrians"),
                            (CustomStaticObjectFrame, "static_objects")]:
            with patch(f"gui.tabs.{module}.filter_carla_id_by_type", return_value=frame.actor_model):
                cls.change_spawned_actor_model(frame, "prop", "model")
        self.assertFalse(CustomVehicleFrame._confirm_model_replacement(frame, 1, "vehicle.test", {}))
        self.assertEqual(confirm.call_count, 3)
        for call in confirm.call_args_list:
            self.assertIn("may be lost", call.args[1])
        frame.controller.close_movement_control_for_actor.assert_not_called()
        frame.controller.carla.change_actor_model.assert_not_called()
        frame._request_vehicle_replacement.assert_not_called()


class ProbeTests(unittest.TestCase):
    def test_strict_thresholds_and_percentiles(self):
        report = summarize([10, 50, 100, 250, 300])
        for line in ("Median: 100.000 ms", "P95: 300.000 ms", "> 50 ms: 3 (60.000%)",
                     "> 100 ms: 2 (40.000%)", "> 250 ms: 1 (20.000%)"):
            self.assertIn(line, report)

    @patch("gui.responsiveness.time.perf_counter_ns", side_effect=[10, 12, 20, 32, 40])
    def test_map_boundaries_include_last_blocked_interval(self, clock):
        root = Mock()
        probe = TkProbe(root, "B")
        probe.tick()
        probe.map_start()
        probe.tick()
        probe.map_end()
        root.after_idle.assert_not_called()
        probe.tick()
        self.assertEqual(root.after_idle.call_args.args[3:], ([10, 20, 40], 12, 32))
