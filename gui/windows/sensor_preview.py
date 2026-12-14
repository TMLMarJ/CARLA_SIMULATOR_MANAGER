import csv
import math
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from matplotlib import colormaps
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PIL import Image, ImageTk

from preview.lidar_sweep import lidar_attribute
from preview.sensor_buffers import (
    EVENT_SENSOR_TYPES,
    IMAGE_SENSOR_TYPES,
    LIDAR_SENSOR_TYPES,
    SEMANTIC_LIDAR_COLORS,
    SPATIAL_SENSOR_TYPES,
    VALUE_SENSOR_TYPES,
    SensorEventsPreviewBuffer,
    SensorPreviewBuffer,
    SensorValuesPreviewBuffer,
    SpatialSensorPreviewBuffer,
)

class SensorPreviewTop(tk.Toplevel):
    refresh_interval_ms = 50

    def __init__(self, parent, controller, sensor_id, sensor_name,
                 blueprint_id, on_close):
        super().__init__(parent)
        self.controller = controller
        self.sensor_id = sensor_id
        self.on_close = on_close
        self.preview_buffer = SensorPreviewBuffer(blueprint_id)
        self.refresh_job = None
        self.last_image_revision = -1
        self.closed = False

        self.title(f"Sensor Preview - {sensor_name}")
        self.geometry("900x650")
        self.minsize(480, 360)
        self.configure(bg="#F7E7D3")

        info_frame = ttk.Frame(self, style="new.TFrame")
        info_frame.pack(fill="x", padx=14, pady=(12, 8))
        self.name_label = ttk.Label(info_frame, text=f"Name: {sensor_name}")
        self.name_label.pack(side="left", padx=(0, 20))
        ttk.Label(info_frame, text=f"ID: {sensor_id}").pack(side="left", padx=(0, 20))
        ttk.Label(info_frame, text=f"Type: {blueprint_id}").pack(side="left")

        self.image_label = tk.Label(
            self,
            text="Waiting for image...",
            background="#1E1E1E",
            foreground="#FFFFFF",
            anchor="center"
        )
        self.image_label.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.bind("<Configure>", self._on_resize, add="+")
        self.controller.carla.start_sensor_preview(
            sensor_id,
            self.preview_buffer.on_sensor_image,
            self.preview_buffer
        )
        self._schedule_refresh()

    def update_display_name(self, sensor_name):
        self.title(f"Sensor Preview - {sensor_name}")
        self.name_label.configure(text=f"Name: {sensor_name}")

    def _schedule_refresh(self):
        if not self.closed and self.winfo_exists():
            self.refresh_job = self.after(
                self.refresh_interval_ms,
                self._refresh_image
            )

    def _refresh_image(self):
        self.refresh_job = None
        revision, image, started, error = self.preview_buffer.get_snapshot()

        if error is not None:
            messagebox.showerror("Sensor preview error", error, parent=self)
            self.close()
            return

        if revision != self.last_image_revision and image is not None:
            self.last_image_revision = revision
            width = max(1, self.image_label.winfo_width() - 8)
            height = max(1, self.image_label.winfo_height() - 8)
            image.thumbnail((width, height), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(image)
            self.image_label.configure(image=photo, text="")
            self.image_label.image = photo
        elif not started:
            self.image_label.configure(text="Starting preview...")

        self._schedule_refresh()

    def _on_resize(self, event):
        if event.widget is self:
            self.last_image_revision = -1

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.refresh_job is not None:
            self.after_cancel(self.refresh_job)
            self.refresh_job = None
        self.preview_buffer.close()
        if self.controller.carla is not None:
            self.controller.carla.stop_sensor_preview(self.sensor_id)
        self.image_label.configure(image="", text="")
        self.image_label.image = None
        self.on_close()
        self.destroy()

    def _on_destroy(self, event):
        if event.widget is self and not self.closed:
            self.close()

class SensorValuesPreviewTop(tk.Toplevel):
    refresh_interval_ms = 100

    def __init__(self, parent, controller, sensor_id, sensor_name,
                 blueprint_id, on_close):
        super().__init__(parent)
        self.controller = controller
        self.sensor_id = sensor_id
        self.on_close = on_close
        self.preview_buffer = SensorValuesPreviewBuffer(blueprint_id)
        self.refresh_job = None
        self.last_revision = -1
        self.closed = False
        self.value_vars = {}

        self.title(f"Sensor Preview - {sensor_name}")
        self.geometry("620x430")
        self.minsize(520, 340)
        self.configure(bg="#F7E7D3")

        info_frame = ttk.Frame(self, style="new.TFrame")
        info_frame.pack(fill="x", padx=14, pady=(12, 8))
        self.name_label = ttk.Label(info_frame, text=f"Name: {sensor_name}")
        self.name_label.pack(side="left", padx=(0, 20))
        ttk.Label(info_frame, text=f"ID: {sensor_id}").pack(side="left", padx=(0, 20))
        ttk.Label(info_frame, text=f"Type: {blueprint_id}").pack(side="left")

        self.values_frame = ttk.LabelFrame(
            self,
            text="Current values",
            style="Section.TLabelframe",
            padding=(16, 12)
        )
        self.values_frame.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.status_var = tk.StringVar(value="Starting preview...")
        ttk.Label(self.values_frame, textvariable=self.status_var).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=6, pady=6
        )
        self.values_frame.grid_columnconfigure(1, weight=1)

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.controller.carla.start_sensor_preview(
            sensor_id,
            self.preview_buffer.on_sensor_data,
            self.preview_buffer
        )
        self._schedule_refresh()

    def update_display_name(self, sensor_name):
        self.title(f"Sensor Preview - {sensor_name}")
        self.name_label.configure(text=f"Name: {sensor_name}")

    def _schedule_refresh(self):
        if not self.closed and self.winfo_exists():
            self.refresh_job = self.after(self.refresh_interval_ms, self._refresh_values)

    def _refresh_values(self):
        self.refresh_job = None
        revision, values, started, error = self.preview_buffer.get_snapshot()

        if error is not None:
            messagebox.showerror("Sensor preview error", error, parent=self)
            self.close()
            return

        if revision != self.last_revision and values:
            self.last_revision = revision
            self.status_var.set("")
            for label, value in values:
                if label not in self.value_vars:
                    row = len(self.value_vars) + 1
                    ttk.Label(self.values_frame, text=label).grid(
                        row=row, column=0, sticky="w", padx=(6, 24), pady=5
                    )
                    self.value_vars[label] = tk.StringVar()
                    ttk.Label(
                        self.values_frame,
                        textvariable=self.value_vars[label]
                    ).grid(row=row, column=1, sticky="w", padx=6, pady=5)
                self.value_vars[label].set(value)
        elif not started:
            self.status_var.set("Starting preview...")
        elif not values:
            self.status_var.set("Waiting for data...")

        self._schedule_refresh()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.refresh_job is not None:
            self.after_cancel(self.refresh_job)
            self.refresh_job = None
        self.preview_buffer.close()
        if self.controller.carla is not None:
            self.controller.carla.stop_sensor_preview(self.sensor_id)
        self.on_close()
        self.destroy()

    def _on_destroy(self, event):
        if event.widget is self and not self.closed:
            self.close()

def obstacle_rows(events, sensor_tick=0.0, diagnostics=None):
    """Group adjacent samples, allowing a frame gap only for one known sensor period."""
    rows = []
    previous_id = previous_frame = previous_time = None
    for event in events:
        frame, actor_id, actor_type, distance = event[:4]
        timestamp = event[4] if len(event) > 4 else None
        gap = frame - previous_frame if previous_frame is not None else None
        elapsed = (timestamp - previous_time
                   if timestamp is not None and previous_time is not None else None)
        if previous_frame is None:
            reason = "snapshot_start"
        elif actor_id in (None, "-", "", 0):
            reason = "unknown_actor"
        elif actor_id != previous_id:
            reason = "different_actor"
        elif elapsed is not None and not 0 < elapsed <= 0.5:
            reason = "time_outside_(0,0.5]"
        elif gap == 1:
            reason = "adjacent_frame"
        elif gap <= 0:
            reason = "repeated_or_older_frame"
        elif elapsed is None:
            reason = "gap_missing_timestamp"
        elif not 0 < sensor_tick <= 0.5:
            reason = "gap_no_usable_tick"
        elif math.isclose(elapsed, sensor_tick, rel_tol=0.001, abs_tol=1e-6):
            reason = "one_sensor_period"
        else:
            reason = "gap_period_mismatch"

        joined = reason in ("adjacent_frame", "one_sensor_period")
        if joined:
            count += 1
            rows[-1] = (f"{first}\u2013{frame}", actor_id, actor_type, count, distance)
        else:
            first, count = frame, 1
            rows.append((str(frame), actor_id, actor_type, count, distance))
        if diagnostics is not None:
            diagnostics.append((frame, type(frame).__name__, actor_id, type(actor_id).__name__,
                                actor_type, distance, timestamp, sensor_tick, gap, elapsed,
                                len(rows), count, "join" if joined else "start", reason))
        previous_id, previous_frame, previous_time = actor_id, frame, timestamp
    return rows


def write_obstacle_snapshot(file, events, sensor_tick):
    diagnostics = []
    obstacle_rows(events[-30:], sensor_tick, diagnostics)
    writer = csv.writer(file)
    writer.writerow(("frame", "frame_type", "actor_id", "id_type", "actor_type",
                     "distance_display", "timestamp_s", "sensor_tick_s", "frame_gap",
                     "elapsed_s", "group", "count", "decision", "reason"))
    writer.writerows(diagnostics)


class SensorEventsPreviewTop(tk.Toplevel):
    refresh_interval_ms = 100

    def __init__(self, parent, controller, sensor_id, sensor_name,
                 blueprint_id, on_close):
        super().__init__(parent)
        self.controller = controller
        self.sensor_id = sensor_id
        self.on_close = on_close
        self.preview_buffer = SensorEventsPreviewBuffer(blueprint_id)
        self.obstacle_tick = 0.0
        if blueprint_id == "sensor.other.obstacle":
            self.bind("<Control-Shift-O>", self._save_obstacle_snapshot)
            with controller.database.lock:
                info = controller.database.sensors_db.sensors_db.get(sensor_id)
                if info is not None:
                    try:
                        self.obstacle_tick = float(info.attributes.get("sensor_tick", 0))
                    except (TypeError, ValueError):
                        pass
        self.refresh_job = None
        self.last_revision = -1
        self.closed = False

        self.title(f"Sensor Preview - {sensor_name}")
        self.geometry("900x520")
        self.minsize(620, 360)
        self.configure(bg="#F7E7D3")

        info_frame = ttk.Frame(self, style="new.TFrame")
        info_frame.pack(fill="x", padx=14, pady=(12, 8))
        self.name_label = ttk.Label(info_frame, text=f"Name: {sensor_name}")
        self.name_label.pack(side="left", padx=(0, 20))
        ttk.Label(info_frame, text=f"ID: {sensor_id}").pack(side="left", padx=(0, 20))
        ttk.Label(info_frame, text=f"Type: {blueprint_id}").pack(side="left")

        table_frame = ttk.LabelFrame(
            self,
            text="Recent events",
            style="Section.TLabelframe",
            padding=(10, 8)
        )
        table_frame.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)

        columns = self._get_columns(blueprint_id)
        self.tree = ttk.Treeview(
            table_frame,
            columns=tuple(column[0] for column in columns),
            show="headings",
            style="Treeview"
        )
        for column_id, heading, width in columns:
            self.tree.heading(column_id, text=heading)
            self.tree.column(column_id, width=width, minwidth=80, anchor="center")

        vertical_scrollbar = ttk.Scrollbar(
            table_frame,
            orient="vertical",
            command=self.tree.yview
        )
        horizontal_scrollbar = ttk.Scrollbar(
            table_frame,
            orient="horizontal",
            command=self.tree.xview
        )
        self.tree.configure(
            yscrollcommand=vertical_scrollbar.set,
            xscrollcommand=horizontal_scrollbar.set
        )
        self.tree.grid(row=0, column=0, sticky="nsew")
        vertical_scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal_scrollbar.grid(row=1, column=0, sticky="ew")

        self.status_var = tk.StringVar(value="Starting preview...")
        ttk.Label(table_frame, textvariable=self.status_var).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.controller.carla.start_sensor_preview(
            sensor_id,
            self.preview_buffer.on_sensor_data,
            self.preview_buffer
        )
        self._schedule_refresh()

    def _save_obstacle_snapshot(self, event=None):
        _, events, _, _ = self.preview_buffer.get_snapshot()
        if not events:
            messagebox.showinfo("Obstacle diagnostics", "No detections yet.", parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="Save Obstacle diagnostics", defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
        )
        if path:
            try:
                with open(path, "w", encoding="utf-8-sig", newline="") as file:
                    write_obstacle_snapshot(file, events, self.obstacle_tick)
            except OSError as error:
                messagebox.showerror("Obstacle diagnostics", str(error), parent=self)

    def _get_columns(self, blueprint_id):
        if blueprint_id == "sensor.other.collision":
            return (
                ("Frame", "Frame", 90),
                ("Actor ID", "Actor ID", 90),
                ("Actor Type", "Actor Type", 250),
                ("Impulse", "Normal Impulse", 330)
            )
        if blueprint_id == "sensor.other.lane_invasion":
            return (
                ("Frame", "Frame", 100),
                ("Markings", "Crossed Markings", 600)
            )
        if blueprint_id == "sensor.other.obstacle":
            return (
                ("Frame", "Frames", 130),
                ("Actor ID", "Actor ID", 90),
                ("Actor Type", "Actor Type", 260),
                ("Count", "Count", 80),
                ("Distance", "Last distance", 130)
            )
        return (
            ("Frame", "Frame", 90),
            ("Power", "Power", 120),
            ("Message", "Message", 600)
        )

    def update_display_name(self, sensor_name):
        self.title(f"Sensor Preview - {sensor_name}")
        self.name_label.configure(text=f"Name: {sensor_name}")

    def _schedule_refresh(self):
        if not self.closed and self.winfo_exists():
            self.refresh_job = self.after(self.refresh_interval_ms, self._refresh_events)

    def _refresh_events(self):
        self.refresh_job = None
        revision, events, started, error = self.preview_buffer.get_snapshot()

        if error is not None:
            messagebox.showerror("Sensor preview error", error, parent=self)
            self.close()
            return

        if revision != self.last_revision:
            self.last_revision = revision
            for item in self.tree.get_children():
                self.tree.delete(item)
            rows = (obstacle_rows(events, self.obstacle_tick)
                    if self.preview_buffer.blueprint_id == "sensor.other.obstacle"
                    else events)
            for event in rows:
                self.tree.insert("", "end", values=event)
            if events:
                self.tree.yview_moveto(1.0)
                if self.preview_buffer.blueprint_id == "sensor.other.obstacle":
                    self.status_var.set(f"{len(events)} detections in {len(rows)} groups.")
                else:
                    self.status_var.set(f"Showing the last {len(events)} event(s).")
        elif not started:
            self.status_var.set("Starting preview...")
        elif not events:
            self.status_var.set("Waiting for events...")

        self._schedule_refresh()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.refresh_job is not None:
            self.after_cancel(self.refresh_job)
            self.refresh_job = None
        self.preview_buffer.close()
        if self.controller.carla is not None:
            self.controller.carla.stop_sensor_preview(self.sensor_id)
        self.on_close()
        self.destroy()

    def _on_destroy(self, event):
        if event.widget is self and not self.closed:
            self.close()

class SpatialSensorPreviewTop(tk.Toplevel):
    refresh_interval_ms = 200
    fast_lidar_point_limit = 25000
    lidar_intensity_bands = 24
    full_sweep_view = "Full Sweep"
    latest_frame_view = "Latest Frame"

    def __init__(self, parent, controller, sensor_id, sensor_name,
                 blueprint_id, on_close):
        super().__init__(parent)
        self.controller = controller
        self.sensor_id = sensor_id
        self.blueprint_id = blueprint_id
        self.is_lidar = blueprint_id in LIDAR_SENSOR_TYPES
        self.on_close = on_close
        self.preview_buffer = SpatialSensorPreviewBuffer(blueprint_id)
        self.refresh_job = None
        self.last_revision = 0 if self.is_lidar else -1
        self.closed = False
        self.lidar_axes_initialized = False
        self.rendered_sweep = None
        self.rendered_points = 0

        self.title(f"Sensor Preview - {sensor_name}")
        self.geometry("980x720")
        self.minsize(620, 460)
        self.configure(bg="#F7E7D3")

        info_frame = ttk.Frame(self, style="new.TFrame")
        info_frame.pack(fill="x", padx=14, pady=(12, 8))
        self.name_label = ttk.Label(info_frame, text=f"Name: {sensor_name}")
        self.name_label.pack(side="left", padx=(0, 20))
        ttk.Label(info_frame, text=f"ID: {sensor_id}").pack(side="left", padx=(0, 20))
        ttk.Label(info_frame, text=f"Type: {blueprint_id}").pack(side="left")
        self.point_count_var = tk.StringVar(value="Starting preview...")
        status_frame = info_frame
        if self.is_lidar:
            status_frame = ttk.Frame(self, style="new.TFrame")
            status_frame.pack(fill="x", padx=14, pady=(0, 8))
            ttk.Label(status_frame, text="View:").pack(side="left", padx=(0, 5))
            self.lidar_view = tk.StringVar(self, value=self.full_sweep_view)
            view_choice = ttk.Combobox(
                status_frame, width=13, state="readonly",
                textvariable=self.lidar_view,
                values=(self.full_sweep_view, self.latest_frame_view),
            )
            view_choice.pack(side="left", padx=(0, 12))
            view_choice.bind("<<ComboboxSelected>>", self._invalidate_plot)
            self.fast_preview = tk.BooleanVar(self, value=False)
            ttk.Checkbutton(
                status_frame,
                text=f"Fast preview ({self.fast_lidar_point_limit:,} points max)",
                variable=self.fast_preview,
                command=self._invalidate_plot,
            ).pack(side="left")
            self.show_diagnostics = tk.BooleanVar(self, value=False)
            ttk.Checkbutton(
                status_frame,
                text="Diagnostics",
                variable=self.show_diagnostics,
                command=self._toggle_diagnostics,
            ).pack(side="left", padx=(12, 0))
            self.lidar_count_label = ttk.Label(self, textvariable=self.point_count_var, justify="left")
            self.lidar_count_label.pack(fill="x", padx=14, pady=(0, 8))
            self.diagnostics_label = ttk.Label(self, justify="left")
            self.bind("<Configure>", self._size_diagnostics, add="+")
        else:
            ttk.Label(status_frame, textvariable=self.point_count_var).pack(side="right")

        plot_frame = ttk.Frame(self, style="new.TFrame")
        plot_frame.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        self.figure = Figure(figsize=(8, 6), dpi=100, facecolor="#F7E7D3")
        self.axes = self.figure.add_subplot(111, projection="3d")
        self.axes.set_facecolor("#FFF8EF")
        self.axes.set_xlabel("X - forward [m]")
        self.axes.set_ylabel("Y - right [m]")
        self.axes.set_zlabel("Z - up [m]")
        self.axes.view_init(elev=22, azim=-60)
        self.axes.grid(True)
        if self.is_lidar:
            self._style_lidar_axes()
            self._create_lidar_markers()
        else:
            self._set_radar_limits()
            self.scatter = self.axes.scatter(
                [], [], [],
                c=np.empty(0),
                cmap="coolwarm",
                vmin=-20.0,
                vmax=20.0,
                s=12,
                depthshade=False
            )

        self.figure.tight_layout()
        self.canvas = FigureCanvasTkAgg(self.figure, master=plot_frame)
        self.canvas.draw()
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.controller.carla.start_sensor_preview(
            sensor_id,
            self.preview_buffer.on_sensor_data,
            self.preview_buffer
        )
        self._schedule_refresh()

    def _set_radar_limits(self):
        sensor_range = 100.0
        with self.controller.database.lock:
            sensor_info = self.controller.database.sensors_db.sensors_db.get(self.sensor_id)
            if sensor_info is not None:
                try:
                    sensor_range = float(sensor_info.attributes.get("range", sensor_range))
                except (TypeError, ValueError):
                    pass

        self.axes.set_xlim(0.0, sensor_range)
        self.axes.set_ylim(-sensor_range / 2.0, sensor_range / 2.0)
        self.axes.set_zlim(-sensor_range / 2.0, sensor_range / 2.0)

    def _style_lidar_axes(self):
        background = "#141B24"
        foreground = "#E8EFF8"
        self.figure.set_facecolor(background)
        self.axes.set_facecolor(background)
        self.axes.set_proj_type("ortho")
        self.axes.view_init(elev=28, azim=-60)
        for axis in (self.axes.xaxis, self.axes.yaxis, self.axes.zaxis):
            axis.set_pane_color((0.13, 0.18, 0.24, 1))
            axis.label.set_color(foreground)
            axis.line.set_color(foreground)
            axis.set_tick_params(colors=foreground, labelsize=8, pad=2)
            axis.set_major_locator(MaxNLocator(4))

    def _create_lidar_markers(self):
        if self.blueprint_id == "sensor.lidar.ray_cast_semantic":
            palette = np.vstack((SEMANTIC_LIDAR_COLORS, [0.5, 0.5, 0.5]))
        else:
            palette = colormaps["viridis"](np.linspace(0, 1, self.lidar_intensity_bands))
        # A Line3D with markers only lets Agg draw each color in one batch.
        self.lidar_markers = [
            self.axes.plot(
                [], [], [], linestyle="None", marker=".", markersize=3,
                markeredgewidth=0, color=color,
            )[0]
            for color in palette
        ]

    def _set_lidar_limits(self, attributes):
        if self.lidar_axes_initialized:
            return
        sensor_range = lidar_attribute(attributes, "range", 100.0)
        if sensor_range <= 0:
            sensor_range = 100.0
        lower_fov = lidar_attribute(attributes, "lower_fov", -30.0)
        upper_fov = lidar_attribute(attributes, "upper_fov", 10.0)
        lower_fov, upper_fov = sorted(np.clip([lower_fov, upper_fov], -90, 90))
        margin = max(0.5, sensor_range * 0.05)
        horizontal = sensor_range + margin
        bottom = min(0.0, sensor_range * math.sin(math.radians(lower_fov))) - margin
        top = max(0.0, sensor_range * math.sin(math.radians(upper_fov))) + margin
        self.axes.set_xlim(-horizontal, horizontal)
        self.axes.set_ylim(-horizontal, horizontal)
        self.axes.set_zlim(bottom, top)
        self.axes.set_box_aspect((2 * horizontal, 2 * horizontal, top - bottom), zoom=1.1)
        self.lidar_axes_initialized = True

    def update_display_name(self, sensor_name):
        self.title(f"Sensor Preview - {sensor_name}")
        self.name_label.configure(text=f"Name: {sensor_name}")

    def _schedule_refresh(self):
        if not self.closed and self.winfo_exists():
            self.refresh_job = self.after(self.refresh_interval_ms, self._refresh_plot)

    def _invalidate_plot(self, _event=None):
        self.last_revision = -1
        self.rendered_sweep = None

    def _toggle_diagnostics(self):
        if self.show_diagnostics.get():
            self.diagnostics_label.configure(text="Waiting for a LiDAR measurement...")
            self.diagnostics_label.pack(after=self.lidar_count_label, anchor="w", padx=14, pady=(0, 8))
            self._invalidate_plot()
        else:
            self.diagnostics_label.pack_forget()

    def _size_diagnostics(self, event):
        if event.widget is self:
            wraplength = max(200, event.width - 28)
            self.diagnostics_label.configure(wraplength=wraplength)
            self.lidar_count_label.configure(wraplength=wraplength)

    def _show_lidar_diagnostics(self, measurement, attributes, decoded, rendered):
        if measurement is None:
            return

        def display(value, suffix=""):
            if value is None:
                return "—"
            if isinstance(value, float):
                return f"{value:.4f}{suffix}"
            return f"{value}{suffix}"

        with self.controller.database.lock:
            world = dict(self.controller.database.simulation_snapshot)
        angle = measurement.horizontal_angle
        degrees = math.degrees(angle) if angle is not None else None
        attribute_values = [
            f"{name}: {display(value)}" for name, value in attributes.items()
        ]
        lines = [
            f"Raw Points: {measurement.raw_points:,} ({measurement.raw_bytes:,} bytes)   "
            f"API len: {display(measurement.api_points)}   "
            f"Decoded Points: {decoded:,}   Rendered Points: {rendered:,}",
            f"Sensor Frame: {display(measurement.frame)}   "
            f"Sensor Timestamp: {display(measurement.timestamp, ' s')}   "
            f"Horizontal Angle: {display(degrees, '°')}   "
            f"Since previous packet: {display(measurement.frame_step, ' frames')} / "
            f"{display(measurement.time_step, ' s')}",
            f"Latest world frame: {display(world.get('frame'))}   "
            f"World delta: {display(world.get('delta_seconds'), ' s')}   "
            f"Fixed delta: {display(world.get('fixed_delta_seconds'), ' s')}",
        ]
        lines.extend("   ".join(attribute_values[start:start + 4])
                     for start in range(0, len(attribute_values), 4))
        self.diagnostics_label.configure(text="\n".join(lines))

    def _refresh_plot(self):
        self.refresh_job = None
        if self.closed:
            return
        revision, points, values, total_points, started, error, *lidar = (
            self.preview_buffer.get_snapshot(
                include_diagnostics=self.is_lidar,
                include_sweep=self.is_lidar,
            )
        )

        if error is not None:
            messagebox.showerror("Sensor preview error", error, parent=self)
            self.close()
            return

        if revision != self.last_revision:
            self.last_revision = revision
            if self.is_lidar:
                self._render_lidar(points, values, total_points, *lidar)
            else:
                self._update_points(points, values, total_points)
                self.canvas.draw_idle()
        elif self.is_lidar and revision == 0:
            self.point_count_var.set(
                "Waiting for a LiDAR measurement..." if started else "Starting preview..."
            )
        elif not started:
            self.point_count_var.set("Starting preview...")

        self._schedule_refresh()

    def _render_lidar(self, points, values, total_points, measurement, attributes, sweep):
        if measurement is None:
            return
        self._set_lidar_limits(attributes)
        full_sweep = self.lidar_view.get() == self.full_sweep_view
        displayed_sweep = sweep if full_sweep else None
        if displayed_sweep is None or displayed_sweep is not self.rendered_sweep:
            cloud = displayed_sweep.points if displayed_sweep is not None else points
            colors = displayed_sweep.values if displayed_sweep is not None else values
            self.rendered_points = self._update_points(cloud, colors, total_points)
            self.rendered_sweep = displayed_sweep
            self.canvas.draw_idle()

        accumulated_points = len(sweep.points) if sweep is not None else 0
        status = "Latest frame"
        if full_sweep and sweep is None:
            status = "Collecting first sweep"
            if lidar_attribute(attributes, "rotation_frequency", 0.0) <= 0:
                status = "Sweep timing unavailable"
        elif full_sweep:
            completion = (
                f"Incomplete sweep ({sweep.incomplete_reason})"
                if sweep.incomplete_reason else "Complete sweep"
            )
            status = f"{completion}, {sweep.duration:.3f} s, {sweep.packet_count} packets"
        self.point_count_var.set(
            f"Raw Points: {total_points:,}   |   Accumulated Points: {accumulated_points:,}   |   "
            f"Rendered Points: {self.rendered_points:,}   |   {status}"
        )
        if self.show_diagnostics.get():
            self._show_lidar_diagnostics(measurement, attributes, len(points), self.rendered_points)

    def _update_points(self, points, values, total_points):
        if self.is_lidar:
            limit = self.fast_lidar_point_limit
            if self.fast_preview.get() and len(points) > limit:
                indices = np.linspace(0, len(points) - 1, num=limit, dtype=np.intp)
                points, values = points[indices], values[indices]
            if self.blueprint_id == "sensor.lidar.ray_cast_semantic":
                groups = np.minimum(values, len(SEMANTIC_LIDAR_COLORS))
            else:
                intensity = np.where(np.isfinite(values), values, 0)
                groups = np.rint(
                    np.clip(intensity, 0, 1) * (self.lidar_intensity_bands - 1)
                ).astype(np.intp)
            rendered = 0
            for index, markers in enumerate(self.lidar_markers):
                group_points = points[groups == index]
                markers.set_data_3d(*group_points.T)
                rendered += len(group_points)
            return rendered
        else:
            self.scatter._offsets3d = (points[:, 0], points[:, 1], points[:, 2])
            self.scatter.set_array(values)
            count = f"{len(points)} of {total_points}" if len(points) < total_points else len(points)
            self.point_count_var.set(f"Points: {count}")

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.refresh_job is not None:
            self.after_cancel(self.refresh_job)
            self.refresh_job = None
        self.preview_buffer.close()
        if self.controller.carla is not None:
            self.controller.carla.stop_sensor_preview(self.sensor_id)
        canvas_widget = self.canvas.get_tk_widget()
        if self.is_lidar and self.canvas._idle_draw_id is not None:
            canvas_widget.after_cancel(self.canvas._idle_draw_id)
            self.canvas._idle_draw_id = None
        canvas_widget.destroy()
        self.figure.clear()
        if self.is_lidar:
            self.lidar_markers.clear()
            self.rendered_sweep = None
        self.on_close()
        self.destroy()

    def _on_destroy(self, event):
        if event.widget is self and not self.closed:
            self.close()

