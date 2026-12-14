import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from gui.formatting import FloatField, FloatText, PhysicsTable, attribute_label, coordinates, display_float, spawn_label
from gui.tabs.vehicles import CustomVehicleFrame
from movement.session import MovementControlSessionManager


class ReviewTests(unittest.TestCase):
    def test_coordinates(self):
        for value in [(258.26, 195.57, 0.04), "(258.26, 195.57, 0.04)"]:
            self.assertEqual(coordinates(value), "(258.260, 195.570, 0.040)")
        self.assertEqual(coordinates("Unknown"), "Unknown")

    def test_float_field(self):
        interpreter = tk.Tcl()
        field = FloatField(interpreter, 335.489990234375)
        self.assertEqual(interpreter.getvar(str(field)), "335.490")
        self.assertEqual(field.get(), 335.489990234375)
        field.set(0.10000000149011612)
        self.assertEqual(interpreter.getvar(str(field)), "0.100")
        self.assertEqual(field.get(), 0.10000000149011612)
        interpreter.setvar(str(field), "0.123456789")
        self.assertEqual(field.get(), 0.123456789)
        self.assertEqual(display_float(90.00004577636719), "90.000")
        self.assertGreater(float(display_float(1e-10)), 0)
        self.assertEqual(display_float(1 / 30, fine=True), "0.033333")

    def test_spawn_selection(self):
        point = SimpleNamespace(
            location=SimpleNamespace(x=335.489990234375, y=273.7, z=0.3),
            rotation=SimpleNamespace(yaw=90.00004577636719),
        )
        label = spawn_label(1, point)
        self.assertEqual(label, "1: (335.490, 273.700, 0.300) | Yaw: 90.000\N{DEGREE SIGN}")
        frame = Mock()
        frame.selected_spawn_point.get.return_value = label
        frame.database.available_spawn_points = [None, point]
        CustomVehicleFrame._update_location_from_spawn_point(frame)
        self.assertIs(frame.vehicle_preview.set_transform.call_args[0][0], point)

    def test_attributes(self):
        for key, label in [
            ("fov", "FOV"), ("ros_publish_tf", "ROS Publish TF"),
            ("noise_stddev", "Noise Std. Dev."), ("image_size_x", "Image Width"),
            ("image_size_y", "Image Height"), ("sensor_tick", "Sensor Tick"),
            ("lens_k", "Lens K"), ("future_field", "Future Field"),
        ]:
            self.assertEqual(attribute_label(key), label)

    def test_late_running_event(self):
        session = Mock(closing=False, camera_started=True)
        session.preview.poll_events.return_value = [("running", None)]
        MovementControlSessionManager.poll(session)
        session.window.set_preview_state.assert_not_called()
        session.camera_started = False
        MovementControlSessionManager.poll(session)
        session.window.set_preview_state.assert_called_once_with(
            "Pygame ready; starting RGB camera..."
        )

    def test_destination_text(self):
        text = FloatText(tk.Tcl(), "")
        self.assertEqual(text.get(), "")
        text.set(0.123456789)
        self.assertEqual(text.get(), "0.123456789")

    def test_physics_cells(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.withdraw()
        self.addCleanup(root.destroy)
        table = PhysicsTable(root, columns=("Gear", "Ratio"))
        item = table.insert("", "end", values=(1, 0.123456789))
        self.assertEqual(table.set(item, "#2"), "0.123")
        table.edit_number(item, "#2", 0.123)
        self.assertEqual(table.number(item, "Ratio"), 0.123456789)
        table.edit_number(item, "#2", 0.1234567)
        self.assertEqual(table.number(item, "#2"), 0.1234567)
        table.delete(item)
        self.assertNotIn(item, table.numbers)

    def test_preview_error(self):
        session = Mock(closing=False)
        session.preview.poll_events.return_value = [("error", "failed")]
        MovementControlSessionManager.poll(session)
        session.window.set_preview_state.assert_called_once_with("Error")
