import math
from tkinter import ttk

import carla
import tkinter as tk
import threading
import uuid
from PIL import Image, ImageTk
import numpy as np


def preview_spinbox(parent, frame, preview, variable):
    """Commit valid edits only. Step the source number, not its rounded display."""
    box = ttk.Spinbox(parent, from_=-1e9, to=1e9, increment=0.01, textvariable=variable)

    def commit(event=None):
        if preview.enabled and frame.controller.active_preview_frame is frame:
            try:
                transform = frame._current_transform()
            except (ValueError, OverflowError):
                return
            preview.set_transform(transform)

    def step(direction):
        try:
            current = variable.get()
        except (tk.TclError, ValueError):
            return "break"
        if math.isfinite(current):
            value = current + direction * float(box["increment"])
            variable.set(min(float(box["to"]), max(float(box["from"]), value)))
            commit()
        return "break"

    box.bind("<<Increment>>", lambda event: step(1))
    box.bind("<<Decrement>>", lambda event: step(-1))
    box.bind("<Return>", commit)
    box.bind("<KP_Enter>", commit)
    box.bind("<FocusOut>", commit)
    return box


class GhostPreview:
    def __init__(self, database, controller):
        self.database = database
        self.controller = controller
        self.ghost = None
        self.camera = None
        self.image = None
        self.blueprint = None
        self.transform = None
        self._image_lock = threading.Lock()
        self._image_revision = 0
        self.enabled = True

    @property
    def world(self):
        return self.database.world

    def spawn(self, blueprint_id="vehicle.audi.a2", transform=None):
        if not self.enabled:
            return False
        if transform is None:
            if not self.database.available_spawn_points:
                return False
            transform = self.database.available_spawn_points[0]
        return self.controller.carla.spawn_preview_actor(
            blueprint_id,
            transform,
            self.on_camera_image,
            request_id=uuid.uuid4().hex,
        )

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)



    def on_camera_image(self, image):
        image.convert(carla.ColorConverter.Raw)
        array = np.frombuffer(image.raw_data, dtype=np.uint8)
        array = np.reshape(array, (image.height, image.width, 4))

        array = array[:, :, :3]
        array = array[:, :, ::-1]

        latest_image = Image.fromarray(array)
        with self._image_lock:
            self.image = latest_image
            self._image_revision += 1

    def get_image_snapshot(self):
        with self._image_lock:
            if self.image is None:
                return self._image_revision, None
            return self._image_revision, self.image.copy()

    def set_transform(self, transform):
        if self.enabled:
            self.controller.carla.set_ghost_transform(transform)

    def get_transform(self):
        self.ghost = self.database.ghost_data
        if self.ghost is not None:
            return self.ghost.get_transform()
        else:
            return None


    def destroy(self):
        self.controller.carla.destroy_preview_actor(
            request_id=uuid.uuid4().hex,
        )
        with self._image_lock:
            self.image = None
            self._image_revision += 1

    def update_model(self, blueprint_id):
        self.controller.carla.update_preview_actor_model(blueprint_id)

class ActorPreviewFrame(tk.Frame):
    refresh_interval_ms = 100
    preview_width = 280
    preview_height = 210

    def __init__(self, parent, preview):
        super().__init__(
            parent,
            width=self.preview_width,
            height=self.preview_height,
        )
        self.pack_propagate(False)

        self.preview = preview
        self._last_image_revision = -1
        self._refresh_job = None

        self.camera_label = tk.Label(
            self,
            text="No view",
            anchor="center",
        )

        self.camera_label.pack(fill="both", expand=True)

        self.bind("<Configure>", self.on_resize)
        self.bind("<Destroy>", self._on_destroy, add="+")

        self.update_image()
        self._schedule_refresh()

    def on_resize(self, event):
        self.update_image()

    def update_image(self, force=False):
        revision, image = self.preview.get_image_snapshot()
        if not force and revision == self._last_image_revision:
            return
        self._last_image_revision = revision

        if image is not None:
            image.thumbnail((280, 210))

            photo = ImageTk.PhotoImage(image)

            self.camera_label.configure(image=photo, text="")

            self.camera_label.image = photo
        else:
            self.camera_label.configure(image="", text="No view")
            self.camera_label.image = None

    def _schedule_refresh(self):
        if self.winfo_exists():
            self._refresh_job = self.after(self.refresh_interval_ms, self._refresh_preview)

    def _refresh_preview(self):
        self._refresh_job = None
        self.update_image()
        self._schedule_refresh()

    def _on_destroy(self, event):
        if event.widget is self and self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
            self._refresh_job = None


# Backwards-compatible alias for code which still imports the old widget name.
VehiclePreviewFrame = ActorPreviewFrame


