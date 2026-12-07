import threading
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock
from tkinter import ttk

from gui.tabs.world import CustomWorldAndWeatherFrame, WeatherSpinbox


class WeatherControlTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display is unavailable: {error}")
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

    def test_spinbox_formats_display_but_keeps_loaded_value(self):
        field = WeatherSpinbox(self.root, 0, 100, 0.1)
        for value, expected in (
            (0.10000000149011612, "0.100"),
            (5.0, "5.000"),
            (45.0, "45.000"),
            (0.75, "0.750"),
        ):
            with self.subTest(value=value):
                field.set_value(value)
                self.assertEqual(expected, field.get())
                self.assertEqual(value, field.get_value())

    def test_manual_edit_and_native_arrows_keep_fine_steps_and_bounds(self):
        field = WeatherSpinbox(self.root, 0, 1, 0.00001)
        field.delete(0, tk.END)
        field.insert(0, "0.123456789")
        field._commit(None)
        self.assertEqual("0.123", field.get())
        self.assertEqual(0.123456789, field.get_value())

        field.invoke("buttonup")
        field.invoke("buttonup")
        self.assertAlmostEqual(0.123476789, field.get_value(), places=10)
        field.invoke("buttondown")
        self.assertAlmostEqual(0.123466789, field.get_value(), places=10)
        field.set_value(1.0)
        field.invoke("buttonup")
        self.assertEqual(1.0, field.get_value())
        field.set_value(0.0)
        field.invoke("buttondown")
        self.assertEqual(0.0, field.get_value())
        field.set_value(0.10000000149011612)
        field.delete(0, tk.END)
        field.insert(0, "0.100")
        self.assertEqual(0.1, field.get_value())

    def test_preset_refresh_and_apply_preserve_precision(self):
        frame = CustomWorldAndWeatherFrame.__new__(CustomWorldAndWeatherFrame)
        tk.Frame.__init__(frame, self.root)
        frame.map_preview_check = None
        frame.weather_control_frame = ttk.Frame(frame)
        frame.default_color = "#F7E7D3"
        frame.text_color = "#4A2E1D"
        frame.carla = mock.Mock()
        frame.weather_presets_data = {"ClearNoon": None}
        frame._weather_control_frame_setup()
        self.assertEqual(14, len(frame.weather_fields))
        group = frame.weather_control_frame.grid_slaves(row=1)[0]
        self.assertEqual(["Custom Presets", "ClearNoon"], [
            widget.get() if isinstance(widget, ttk.Combobox) else widget.cget("text")
            for widget in group.pack_slaves()
        ])

        preset = {name: 0.10000000149011612 for name in frame.weather_fields}
        frame.weather_presets_data["ClearNoon"] = SimpleNamespace(**preset)
        frame.update_weather_variables(None)
        self.assertTrue(all(field.get() == "0.100" for field in frame.weather_fields.values()))
        frame.carla.change_weather.assert_not_called()
        with mock.patch("gui.tabs.world.parse_weather_to_carla") as convert:
            frame._apply_weather_data()
        convert.assert_called_once_with(preset)

        refreshed = {name: 0.7500000001 for name in frame.weather_fields}
        frame.database = SimpleNamespace(lock=threading.Lock(), actual_weather_data=refreshed)
        frame.reset_weather()
        self.assertTrue(all(field.get() == "0.750" for field in frame.weather_fields.values()))
        self.assertEqual(refreshed, {
            name: field.get_value() for name, field in frame.weather_fields.items()
        })

        frame.carla.change_weather.reset_mock()
        field = frame.weather_fields["cloudiness"]
        field.delete(0, tk.END)
        field.insert(0, "invalid")
        with mock.patch("gui.tabs.world.messagebox.showerror") as showerror:
            frame._apply_weather_data()
        showerror.assert_called_once()
        frame.carla.change_weather.assert_not_called()
