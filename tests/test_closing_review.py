import csv
import io
import unittest
from unittest.mock import Mock, patch

from gui.application import Manager
from gui.tabs.vehicles import CustomVehicleFrame
from gui.tabs.pedestrians import CustomPedestrianFrame
from gui.tabs.static_objects import CustomStaticObjectFrame
from gui.windows.actor_editor import EntityEditWindow
from gui.windows.model_picker import ChangeModelTop
from gui.windows.sensor_preview import obstacle_rows, write_obstacle_snapshot


class CancelModelTests(unittest.TestCase):
    @patch("tkinter.messagebox.askyesno", return_value=False)
    def test_vehicle_cancel_completes_target_editor(self, confirm):
        frame = Mock()
        editor = Mock()
        editor.get_data.return_value = {"blueprint": {"color": "1,2,3"}}
        editor.on_apply = lambda data: CustomVehicleFrame._confirm_model_replacement(
            frame, 17, "vehicle.test", data
        )
        EntityEditWindow.apply(editor)
        confirm.assert_called_once()
        editor.destroy.assert_called_once_with()
        frame._request_vehicle_replacement.assert_not_called()
        frame.controller.carla.change_actor_model.assert_not_called()
        frame.controller.close_movement_control_for_actor.assert_not_called()

    def test_rejected_attribute_submission_still_keeps_editor(self):
        editor = Mock()
        editor.on_apply.return_value = False
        EntityEditWindow.apply(editor)
        editor.destroy.assert_not_called()

    @patch("tkinter.messagebox.askyesno", return_value=False)
    def test_cancel_closes_pedestrian_and_static_picker(self, confirm):
        for kind, module in [(CustomPedestrianFrame, "pedestrians"),
                             (CustomStaticObjectFrame, "static_objects")]:
            with self.subTest(kind=kind):
                frame = Mock()
                picker = Mock()
                picker.choose_class.get.return_value = "test"
                picker.choose_model.get.return_value = "model"
                picker.on_model_change_callback = lambda category, model: (
                    kind.change_spawned_actor_model(frame, category, model)
                )
                with patch(f"gui.tabs.{module}.filter_carla_id_by_type",
                           return_value={"model": "test.model"}):
                    ChangeModelTop.change_model(picker)
                picker.destroy.assert_called_once_with()
                frame.controller.carla.change_actor_model.assert_not_called()
                frame.controller.close_movement_control_for_actor.assert_not_called()
        self.assertEqual(confirm.call_count, 2)


class ObstacleDiagnosticTests(unittest.TestCase):
    def test_export_is_bounded_and_matches_grouping(self):
        events = [(i, 7, "vehicle.test", "1.200 m", i * .05) for i in range(34)]
        events.extend([(37, 7, "vehicle.test", "1.100 m", 1.85),
                       (39, 7, "vehicle.test", "1.000 m", 1.95),
                       (40, 8, "vehicle.test", "0.900 m", 2.0),
                       (41, "-", "Unknown", "0.800 m", 2.05)])
        output = io.StringIO()
        write_obstacle_snapshot(output, events, .2)
        records = list(csv.DictReader(io.StringIO(output.getvalue())))
        self.assertEqual(len(records), 30)
        self.assertEqual(records[0]["reason"], "snapshot_start")
        self.assertEqual(records[0]["frame"], "8")
        self.assertEqual([row["reason"] for row in records[-4:]], [
            "one_sensor_period", "gap_period_mismatch", "different_actor", "unknown_actor"
        ])
        self.assertEqual(int(records[-1]["group"]), len(obstacle_rows(events[-30:], .2)))
        self.assertEqual(records[-4]["actor_id"], "7")
        self.assertEqual(records[-4]["frame_gap"], "4")
        self.assertEqual(records[-4]["timestamp_s"], "1.85")

    def test_ambiguous_gap_and_long_pause_remain_separate(self):
        events = [(1, 3, "car", "1 m", 1), (3, 3, "car", "2 m", None),
                  (5, 3, "car", "2 m", 2), (6, 3, "car", "1 m", 3)]
        details = []
        self.assertEqual(len(obstacle_rows(events, .2, details)), 4)
        self.assertEqual(details[1][-1], "gap_missing_timestamp")
        self.assertEqual(details[-1][-1], "time_outside_(0,0.5]")


class ClearDiagnosticTests(unittest.TestCase):
    def test_clear_warning_visible_in_load_report(self):
        message = Manager._load_report_message({
            "clear_report": {"warnings": ["Actor 17 disappeared despite destroy error"]}
        })
        self.assertIn("Actor 17 disappeared despite destroy error", message)
