import tkinter as tk
import time
import queue
from tkinter import messagebox, ttk
from PIL import Image, ImageDraw, ImageOps, ImageTk

from preview.map import MapPreviewCache
from utilities.functions import parse_weather_to_dict, parse_weather_to_carla
from utilities.map_names import visible_map_names


class WeatherSpinbox(tk.Spinbox):
    def __init__(self, parent, minimum, maximum, increment):
        self.minimum = minimum
        self.maximum = maximum
        self.step = increment
        self._value = minimum
        self._display_value = None
        super().__init__(
            parent, from_=minimum, to=maximum, increment=0,
            font=("Arial", 10), width=20,
        )
        # Tk still handles arrow bindings and repeat. Step the unrounded
        # value in the command, including increments smaller than 0.001.
        self.configure(
            command=(self.register(self._step), "%d"),
            validate="key",
            validatecommand=self.register(self._mark_edited),
        )
        self.bind("<FocusOut>", self._commit)

    def set_value(self, value):
        self._value = value
        display_value = f"{value:.3f}"
        self.tk.call(self._w, "set", display_value)
        self._display_value = display_value

    def _mark_edited(self):
        self._display_value = None
        return True

    def get_value(self):
        text = self.get()
        if text == self._display_value:
            return self._value
        return self.tk.getdouble(text)

    def _commit(self, _event):
        try:
            value = self.get_value()
        except tk.TclError:
            return
        self.set_value(value)

    def _step(self, direction):
        try:
            step = self.step if direction == "up" else -self.step
            value = self.get_value() + step
        except tk.TclError:
            value = self.minimum
        self.set_value(min(self.maximum, max(self.minimum, value)))


class CustomWorldAndWeatherFrame(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.database = controller.database
        self.carla = controller.carla
        self.default_color = "#F7E7D3"
        self.panel_color = "#F1D0A3"
        self.accent_color = "#C96D3C"
        self.text_color = "#4A2E1D"
        self.subtle_color = "#E7B36C"

        # World & Weather Tab
        # World Config
        self.world_control_frame = ttk.LabelFrame(
            self,
            text="World & Map",
            style="Section.TLabelframe",
            padding=(12, 8)
        )
        self.world_control_frame.pack(fill="x", padx=18, pady=(10, 6))
        self.world_control_frame_selection = ttk.Frame(self.world_control_frame, style="new.TFrame")
        self.world_control_frame_image = ttk.Frame(self.world_control_frame, style="new.TFrame")
        self.world_control_frame_selection.grid(row=0, column=0, sticky="nsw", padx=(8, 20), pady=(2, 4))
        self.world_control_frame_image.grid(row=0, column=1, sticky="nsew", padx=8, pady=(2, 4))
        self.world_control_frame.grid_columnconfigure(0, weight=0)
        self.world_control_frame.grid_columnconfigure(1, weight=1)
        self.world_control_frame.grid_rowconfigure(0, weight=1)
        self.map_display = None
        self.display = None
        self.disp_label = None
        self.world_change_pending = False
        self.world_change_check = None
        self.map_preview_cache = MapPreviewCache()
        self.map_preview_check = None
        self._world_control_frame_setup()

        # Weather Config
        self.weather_control_frame = ttk.LabelFrame(
            self,
            text="Weather Parameters",
            style="Section.TLabelframe",
            padding=(12, 8)
        )
        self.weather_control_frame.pack(expand=1, fill="both", padx=18, pady=(6, 12))
        self.weather_presets_data = self.database.weather_presets
        self._weather_control_frame_setup()
        self.reset_weather()
        self._poll_map_preview_events()

    def _world_control_frame_setup(self):
        heading = tk.Label(self.world_control_frame_selection, text="World Control", bg=self.default_color,
                           fg=self.text_color, font=("Arial", 18, "bold"))
        heading.grid(row=0, column=0, sticky="NW", pady=(0, 6))

        heading2 = tk.Label(self.world_control_frame_selection, text="Map select:", bg=self.default_color,
                            fg=self.text_color, font=("Arial", 12, "bold"))
        heading2.grid(row=1, column=0, sticky="W")
        self.selected_map = tk.StringVar()
        select_map_combobox = ttk.Combobox(self.world_control_frame_selection, width=27,
                                           textvariable=self.selected_map)
        visible_maps = visible_map_names(self.database.world_lib)
        select_map_combobox["values"] = visible_maps
        if visible_maps:
            select_map_combobox.current(0)
        select_map_combobox.grid(row=2, column=0, sticky="ew")
        select_map_combobox.bind("<<ComboboxSelected>>", self.update_image)

        self.apply_world_button = ttk.Button(
            self.world_control_frame_selection,
            text="Apply",
            command=self._apply_world,
            width=10
        )
        self.apply_world_button.grid(row=3, column=0, sticky="w", pady=(12, 0))

        self.map_display = self._load_map_image()
        self.display = ImageTk.PhotoImage(self.map_display)
        self.disp_label = tk.Label(self.world_control_frame_image, image=self.display, bg=self.panel_color,
                                   highlightthickness=0)
        self.disp_label.grid(row=0, column=0, sticky="nsew")
        self.world_control_frame_image.grid_columnconfigure(0, weight=1)
        self.world_control_frame_image.grid_rowconfigure(0, weight=1)

    def _refresh_weather(self):
        if not self.carla.refresh_weather():
            messagebox.showerror("Weather Control", "Weather request rejected.", parent=self)

    def _poll_weather_events(self):
        while True:
            try:
                world_id, generation, error = self.database.weather_event_queue.get_nowait()
            except queue.Empty:
                return
            with self.database.lock:
                if (world_id, generation) != (self.database.world_id, self.database.world_generation):
                    continue
                weather = dict(self.database.actual_weather_data or {})
            if error:
                messagebox.showerror("Weather Control", error, parent=self)
            elif weather:
                self._show_weather(weather)

    def reset_weather(self):
        """Populate from the worker snapshot during setup and world changes."""
        with self.database.lock:
            weather = dict(self.database.actual_weather_data or {})
        if weather:
            self._show_weather(weather)

    def _show_weather(self, weather):
        for name, spinbox in self.weather_fields.items():
            spinbox.set_value(weather[name])

    def _weather_control_frame_setup(self):
        heading = tk.Label(
            self.weather_control_frame,
            text="Weather Control",
            bg=self.default_color,
            fg=self.text_color,
            font=("Arial", 18, "bold")
        )
        heading.grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=(2, 6))

        preset_frame = ttk.Frame(self.weather_control_frame, style="new.TFrame")
        preset_frame.grid(row=1, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 6))
        preset_label = tk.Label(
            preset_frame,
            text="Custom Presets",
            bg=self.default_color,
            fg=self.text_color,
            font=("Arial", 10, "bold")
        )
        preset_label.pack(side="left", padx=(0, 6))
        self.selected_weather_preset = tk.StringVar()
        select_weather_preset_combobox = ttk.Combobox(
            preset_frame,
            width=27,
            textvariable=self.selected_weather_preset
        )
        weather_preset_names = list(self.weather_presets_data.keys())
        select_weather_preset_combobox["values"] = weather_preset_names
        if weather_preset_names:
            select_weather_preset_combobox.current(0)
        select_weather_preset_combobox.pack(side="left")
        select_weather_preset_combobox.bind("<<ComboboxSelected>>", self.update_weather_variables)

        weather_columns = (
            (
                ("Cloudiness", "cloudiness", 0, 100, 0.1),
                ("Precipitation Deposits", "precipitation_deposits", 0, 100, 0.1),
                ("Sun Azimuth Angle (°)", "sun_azimuth_angle", 0, 360, 0.1),
                ("Fog Density", "fog_density", 0, 100, 0.1),
                ("Fog Falloff", "fog_falloff", 0, 1e12, 0.00001),
            ),
            (
                ("Precipitation", "precipitation", 0, 100, 0.1),
                ("Wind Intensity", "wind_intensity", 0, 100, 0.1),
                ("Sun Altitude Angle (°)", "sun_altitude_angle", -90, 90, 0.1),
                ("Fog Distance (m)", "fog_distance", 0, 1e12, 0.0001),
                ("Wetness (%)", "wetness", 0, 100, 0.1),
            ),
            (
                ("Scattering Intensity", "scattering_intensity", 0, 1e9, 0.000001),
                ("Mie Scattering Scale", "mie_scattering_scale", 0, 1e9, 0.0001),
                ("Rayleigh Scattering Scale", "rayleigh_scattering_scale", 0, 1e9, 0.001),
                ("Dust Storm", "dust_storm", 0, 100, 0.1),
            ),
            (),
        )

        self.weather_fields = {}
        for column, weather_items in enumerate(weather_columns):
            column_frame = ttk.Frame(self.weather_control_frame, style="new.TFrame")
            column_frame.grid(row=2, column=column, sticky="new", padx=8, pady=(0, 4))
            column_frame.grid_columnconfigure(0, weight=1)

            for item_index, (label_text, name, minimum, maximum, increment) in enumerate(weather_items):
                row = item_index * 2
                label = tk.Label(
                    column_frame,
                    text=label_text,
                    bg=self.default_color,
                    fg=self.text_color,
                    font=("Arial", 10)
                )
                label.grid(row=row, column=0, sticky="w", pady=(4, 0))
                spinbox = WeatherSpinbox(column_frame, minimum, maximum, increment)
                spinbox.grid(row=row + 1, column=0, sticky="ew", pady=(0, 2))
                self.weather_fields[name] = spinbox

        button_frame = ttk.Frame(self.weather_control_frame, style="new.TFrame")
        button_frame.grid(row=3, column=0, columnspan=3, sticky="e", padx=8, pady=(4, 2))
        apply_button = ttk.Button(
            button_frame,
            text="Apply",
            command=self._apply_weather_data,
            width=10
        )
        apply_button.pack(side="left", padx=(0, 8))
        refresh_button = ttk.Button(
            button_frame,
            text="Refresh",
            command=self._refresh_weather,
            width=10
        )
        refresh_button.pack(side="left")

        for column in range(3):
            self.weather_control_frame.grid_columnconfigure(column, weight=1, uniform="weather")

    def update_weather_variables(self, event):
        new_weather_preset = self.weather_presets_data[self.selected_weather_preset.get()]
        self._show_weather(parse_weather_to_dict(new_weather_preset))

    def _apply_weather_data(self):
        try:
            weather_dict = {
                name: spinbox.get_value()
                for name, spinbox in self.weather_fields.items()
            }
        except tk.TclError:
            messagebox.showerror("Weather Control", "Enter a number in every weather field.", parent=self)
            return
        self._show_weather(weather_dict)
        if not self.carla.change_weather(parse_weather_to_carla(weather_dict)):
            messagebox.showerror("Weather Control", "Weather request rejected.", parent=self)

    def update_image(self, event):
        self.map_display = self._load_map_image()
        self.display = ImageTk.PhotoImage(self.map_display)

        self.disp_label.config(image=self.display)
        self.disp_label.image = self.display

    def _load_map_image(self):
        map_image = self.map_preview_cache.load(self.selected_map.get())
        if map_image is None:
            map_image = self._map_preview_placeholder()
        fitted = ImageOps.contain(
            map_image,
            (450, 270),
            Image.Resampling.LANCZOS,
        )
        display_image = Image.new("RGB", (450, 270), (20, 24, 30))
        display_image.paste(
            fitted,
            ((450 - fitted.width) // 2, (270 - fitted.height) // 2),
        )
        return display_image

    @staticmethod
    def _map_preview_placeholder():
        image = Image.new("RGB", (450, 270), (20, 24, 30))
        draw = ImageDraw.Draw(image)
        lines = (
            "Preview not generated",
            "It will be created after this map is loaded.",
        )
        y = 112
        for line in lines:
            bounds = draw.textbbox((0, 0), line)
            width = bounds[2] - bounds[0]
            draw.text(((450 - width) / 2, y), line, fill=(190, 196, 202))
            y += 22
        return image

    def _poll_map_preview_events(self):
        self.map_preview_check = None
        self._poll_weather_events()
        try:
            while True:
                event_name, data = self.database.map_preview_event_queue.get_nowait()
                if (
                    event_name == "map_preview_ready"
                    and self.map_preview_cache.map_names_match(
                        self.selected_map.get(), data.get("map_name")
                    )
                ):
                    self.update_image(None)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.map_preview_check = self.after(100, self._poll_map_preview_events)

    def destroy(self):
        if self.map_preview_check is not None:
            try:
                self.after_cancel(self.map_preview_check)
            except tk.TclError:
                pass
            self.map_preview_check = None
        super().destroy()

    def _apply_world(self):
        if self.world_change_pending:
            return

        manager = self.controller.manager
        if not manager.begin_world_change():
            return

        self.world_change_pending = True
        self.apply_world_button.configure(state="disabled")
        self._wait_for_spectator_close()

    def _wait_for_spectator_close(self):
        self.world_change_check = None
        manager = self.controller.manager

        if (
            not self.winfo_exists() or
            not manager.connected or
            manager.disconnecting or
            manager.closing
        ):
            self._finish_world_change()
            return

        if (
            manager.spectator_preview.is_active()
            or manager.movement_control.is_preview_process_active()
        ):
            self.world_change_check = self.after(
                100,
                self._wait_for_spectator_close
            )
            return

        self._apply_world_after_spectator_close()

    def _apply_world_after_spectator_close(self):
        self.carla.change_world(self.selected_map.get())
        self.world_change_started_at = time.monotonic()
        self._wait_for_world_change()

    def _wait_for_world_change(self):
        self.world_change_check = None
        manager = self.controller.manager
        if (
            not self.winfo_exists()
            or not manager.connected
            or manager.disconnecting
            or manager.closing
        ):
            self._finish_world_change()
            return

        is_finished = self.carla.world_changed_event.is_set()
        if not is_finished and time.monotonic() - self.world_change_started_at < 45.0:
            self.world_change_check = self.after(
                100,
                self._wait_for_world_change,
            )
            return

        try:
            if is_finished:
                self.controller.vehicle_frame.vehicle_table.refresh_table()
                self.controller.actor_frame.actor_table.refresh_table()
                self.controller.static_object_frame.actor_table.refresh_table()
                self.controller.sensor_frame.refresh_table()

            if is_finished and self.database.world_changed:
                self.reset_weather()
                self.controller.vehicle_frame.update_spawn_point()
                self.controller.actor_frame.update_spawn_point()
                self.controller.static_object_frame.update_spawn_point()

                active_preview_frame = self.controller.active_preview_frame
                if active_preview_frame is not None:
                    self.controller._set_active_preview(None)
                    self.controller._set_active_preview(active_preview_frame)
            else:
                error = self.database.world_change_error
                if error is None:
                    error = "Timeout changing map, variables could not be changed."
                messagebox.showerror("Error changing map", error)
        finally:
            self._finish_world_change()

    def _finish_world_change(self):
        self.world_change_pending = False
        if self.winfo_exists() and self.controller.manager.connected:
            self.apply_world_button.configure(state="normal")
        self.controller.manager.finish_world_change()
