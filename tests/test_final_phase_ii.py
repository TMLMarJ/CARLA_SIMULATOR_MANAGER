import math
import queue
import threading
import unittest
from types import SimpleNamespace as Record
from unittest.mock import Mock, patch

import carla

from core.command_bus import CommandDispatcher
from core.controller import CarlaController, ghost_camera_transform
from gui.tabs.pedestrians import CustomPedestrianFrame
from gui.tabs.static_objects import CustomStaticObjectFrame
from gui.tabs.vehicles import CustomVehicleFrame
from gui.tabs.world import CustomWorldAndWeatherFrame
from gui.windows.sensor_preview import obstacle_rows
from movement.runtime import MovementRuntime
from services.world import WorldService


class PresentationTests(unittest.TestCase):
    def test_transform_edit_order(self):
        transform = carla.Transform(rotation=carla.Rotation(pitch=12, yaw=34, roll=56))
        for frame_type in (CustomVehicleFrame, CustomPedestrianFrame, CustomStaticObjectFrame):
            with self.subTest(frame=frame_type):
                frame = Mock()
                tree = Mock()
                frame.actor_table.tree = frame.vehicle_table.tree = tree
                tree.item.return_value = {"values": ["name", 4, "type", "", "", "", "Managed"]}
                frame_type.set_new_transform(frame, transform)
                self.assertEqual(tree.item.call_args.kwargs["values"][4],
                                 "(12.000, 34.000, 56.000)")

    def test_ghost_camera_yaw(self):
        for yaw, dx, dy in [(0, 5, 3), (90, -3, 5), (180, -5, -3), (270, 3, -5)]:
            with self.subTest(yaw=yaw):
                t = carla.Transform(carla.Location(11, 12, 13), carla.Rotation(yaw=yaw))
                camera = ghost_camera_transform(t)
                self.assertAlmostEqual(camera.location.x, 11 + dx)
                self.assertAlmostEqual(camera.location.y, 12 + dy)
                self.assertEqual(camera.location.z, 15)
                self.assertEqual(camera.rotation.yaw, (220 + yaw) % 360)
                self.assertEqual(camera.rotation.pitch, -15)

    def test_obstacle_boundaries(self):
        events = [(frame, actor, "car", str(frame)) for frame, actor in
                  [(1, 7), (2, 7), (3, 8), (5, 8), (6, "-"), (7, "-"), (8, 8)]]
        rows = obstacle_rows(events)
        self.assertEqual(rows[0], ("1\u20132", 7, "car", 2, "2"))
        self.assertEqual([row[3] for row in rows], [2, 1, 1, 1, 1, 1])
        self.assertEqual(obstacle_rows([]), [])

    def test_full_snapshot_never_accumulates(self):
        events = [(i, 42, "vehicle", str(i)) for i in range(31)]
        for start in (0, 0, 1):
            snapshot = events[start:start + 30]
            self.assertEqual(obstacle_rows(snapshot), [
                (f"{start}\u2013{start + 29}", 42, "vehicle", 30, str(start + 29))
            ])
            self.assertEqual(len(snapshot), 30)


class ProfileTests(unittest.TestCase):
    def arc(self, radius, maximum=90):
        route = [Record(x=-radius, y=0), Record(x=0, y=radius), Record(x=radius, y=0)]
        return MovementRuntime._basic_agent_speed_profile(route, maximum)

    def test_continuity_at_old_threshold(self):
        for radius in (99, 99.999, 100, 100.001, 101):
            self.assertAlmostEqual(self.arc(radius)[1], 3.6 * math.sqrt(1.5 * radius))

    def test_limits_and_straight_line(self):
        route = [Record(x=i, y=0) for i in range(3)]
        self.assertEqual(MovementRuntime._basic_agent_speed_profile(route, 90), (90, 90, 90))
        self.assertEqual(self.arc(1e8)[1], 90)
        self.assertEqual(self.arc(1)[1], 15)
        self.assertEqual(self.arc(1, 10)[1], 10)

    def test_invalid_geometry(self):
        point = Record(x=1, y=0)
        for route in ([point] * 3, [point] * 2,
                      [point, Record(x=math.nan, y=1), Record(x=2, y=3)]):
            self.assertEqual(MovementRuntime._basic_agent_speed_profile(route, 90)[1], 20)

    def test_reverse_pass_before_curve(self):
        profile = self.arc(5)
        expected = 3.6 * math.sqrt((15 / 3.6) ** 2 + 2 * 1.8 * math.hypot(5, 5))
        self.assertAlmostEqual(profile[0], expected)
        self.assertEqual(profile[2], 90)


class EpisodeTests(unittest.TestCase):
    def world(self, episode, name="Town01"):
        return Record(id=episode, get_map=lambda: Record(name=name))

    def test_timeout_same_episode_is_not_success(self):
        for episode in (1, None):
            client = Mock()
            client.get_world.return_value = self.world(episode)
            client.load_world.side_effect = RuntimeError("timeout")
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                WorldService.load_with_retry(client, "Town01", threading.Event(), attempts=1)
            client.load_world.assert_called_once_with("Town01")

    def test_delayed_episode_switch(self):
        for target in ("Town01", "Town02"):
            client = Mock()
            old, new = self.world(1), self.world(2, target)
            client.get_world.side_effect = [old, old, new]
            client.load_world.side_effect = RuntimeError("timeout")
            stop = Mock()
            stop.wait.return_value = False
            self.assertIs(WorldService.load_with_retry(client, target, stop, attempts=2), new)
            client.load_world.assert_called_once_with(target)

    def test_unrelated_external_switch(self):
        client = Mock()
        client.get_world.side_effect = [self.world(1), self.world(2, "Town03")]
        client.load_world.side_effect = RuntimeError("timeout")
        with self.assertRaisesRegex(RuntimeError, "Town03"):
            WorldService.load_with_retry(client, "Town02", threading.Event(), attempts=1)


class WeatherTests(unittest.TestCase):
    def setUp(self):
        self.database = Record(lock=threading.Lock(), weather_event_queue=queue.Queue(),
                               world_id=17, world_generation=2, actual_weather_data={"old": 1})
        self.controller = object.__new__(CarlaController)
        self.controller.database = self.database
        self.controller.command_queue = queue.Queue()
        self.controller.command_dispatcher = CommandDispatcher()
        self.controller._register_service_handlers()
        self.controller._configuration_mutation_blocked = Mock(return_value=False)
        self.context = Mock()
        self.world = self.context.client.get_world.return_value
        self.world.id = 17
        self.world.get_weather.return_value = carla.WeatherParameters(sun_azimuth_angle=-1)
        self.frame = Mock(database=self.database, carla=self.controller)

    def process(self):
        command, data = self.controller.command_queue.get_nowait()
        self.assertTrue(self.controller.command_dispatcher.dispatch(command, self.context, data))
        CustomWorldAndWeatherFrame._poll_weather_events(self.frame)
        return command

    def test_refresh_reads_external_change_on_worker(self):
        CustomWorldAndWeatherFrame._refresh_weather(self.frame)
        self.context.client.get_world.assert_not_called()
        self.assertEqual(self.process(), "refresh_weather")
        self.world.set_weather.assert_not_called()
        self.assertEqual(self.database.actual_weather_data["sun_azimuth_angle"], -1)
        self.frame._show_weather.assert_called_once_with(self.database.actual_weather_data)

    def test_apply_reads_back_server_value(self):
        requested = carla.WeatherParameters(sun_azimuth_angle=720)
        self.controller.change_weather(requested)
        self.assertEqual(self.process(), "change_weather")
        self.world.set_weather.assert_called_once_with(requested)
        self.assertEqual(self.database.actual_weather_data["sun_azimuth_angle"], -1)

    @patch("gui.tabs.world.messagebox.showerror")
    def test_rpc_failure_keeps_previous_data(self, show):
        self.world.get_weather.side_effect = RuntimeError("timeout")
        self.controller.refresh_weather()
        self.process()
        show.assert_called_once()
        self.assertEqual(self.database.actual_weather_data, {"old": 1})
        self.frame._show_weather.assert_not_called()

    @patch("gui.tabs.world.messagebox.showerror")
    def test_external_episode_blocks_apply(self, show):
        self.controller.change_weather(carla.WeatherParameters())
        self.world.id = 18
        self.process()
        self.world.set_weather.assert_not_called()
        show.assert_called_once()

    def test_stale_command_and_stale_result(self):
        self.controller.refresh_weather()
        self.database.world_generation += 1
        self.process()
        self.context.client.get_world.assert_not_called()
        self.database.weather_event_queue.put((17, 2, None))
        CustomWorldAndWeatherFrame._poll_weather_events(self.frame)
        self.frame._show_weather.assert_not_called()

    @patch("gui.tabs.world.messagebox.showerror")
    def test_apply_read_failure_does_not_confirm_requested_value(self, show):
        self.world.get_weather.side_effect = RuntimeError("timeout")
        self.controller.change_weather(carla.WeatherParameters())
        self.process()
        self.world.set_weather.assert_called_once()
        self.assertIn("Read after Apply", show.call_args.args[1])
        self.assertEqual(self.database.actual_weather_data, {"old": 1})
        self.frame._show_weather.assert_not_called()

    @patch("gui.tabs.world.messagebox.showerror")
    def test_episode_switch_during_read(self, show):
        self.context.client.get_world.side_effect = [self.world, Record(id=18)]
        self.controller.refresh_weather()
        self.process()
        show.assert_called_once()
        self.assertEqual(self.database.actual_weather_data, {"old": 1})
        self.frame._show_weather.assert_not_called()

    @patch("gui.tabs.world.messagebox.showerror")
    def test_apply_failure_does_not_publish_success(self, show):
        self.world.set_weather.side_effect = RuntimeError("rejected")
        self.controller.change_weather(carla.WeatherParameters())
        self.process()
        self.world.get_weather.assert_not_called()
        self.frame._show_weather.assert_not_called()
        show.assert_called_once()
