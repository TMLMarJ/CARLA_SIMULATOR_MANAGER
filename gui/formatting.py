"""Presentation helpers. Keep original numbers outside Tcl display strings."""
import tkinter as tk
from tkinter import ttk


def display_float(value, fine=False):
    value = float(value)
    if fine and round(value, 6) != round(value, 3):
        return f"{value:.6f}".rstrip("0")
    if 0 < abs(value) < 0.01:
        return f"{value:.6g}"
    return f"{value:.3f}"


class FloatText(tk.StringVar):
    def __init__(self, master=None, value=0, fine=False):
        self.fine = fine
        super().__init__(master, value="")
        self.set(value)

    def set(self, value):
        if value == "":
            self.original = self.display = ""
            super().set("")
            return
        self.original = float(value)
        self.display = display_float(value, self.fine)
        super().set(self.display)

    def get(self):
        text = super().get()
        return str(self.original) if text == self.display else text


class FloatField(FloatText):
    def get(self):
        return self._tk.getdouble(super().get())


def coordinates(value):
    if value is None:
        return "Unknown"
    if isinstance(value, str):
        value = value.strip("{}() ").split(",")
    if len(value) != 3:
        return "Unknown"
    return "(" + ", ".join(f"{float(component):.3f}" for component in value) + ")"


def rotation_text(rotation):
    return coordinates((rotation.pitch, rotation.yaw, rotation.roll))


def spawn_label(index, point):
    loc = point.location
    return (f"{index}: {coordinates((loc.x, loc.y, loc.z))} | "
            f"Yaw: {point.rotation.yaw:.3f}\N{DEGREE SIGN}")


def attribute_label(key):
    names = {"image_size_x": "Image Width", "image_size_y": "Image Height",
             "noise_stddev": "Noise Std. Dev."}
    acronyms = {"ros", "tf", "fov", "gnss", "imu", "rgb", "id"}
    return names.get(key, " ".join(
        word.upper() if word in acronyms else word.title()
        for word in str(key).split("_")
    ))


class PhysicsTable(ttk.Treeview):
    """Retain numeric cells by item ID across row moves and renumbering."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.numbers = {}

    def insert(self, parent, index, **kwargs):
        values = kwargs["values"]
        kwargs["values"] = [
            display_float(v) if isinstance(v, float) else v for v in values
        ]
        item = super().insert(parent, index, **kwargs)
        self.numbers[item] = {i: v for i, v in enumerate(values, 1)
                              if isinstance(v, float)}
        return item

    def delete(self, *items):
        super().delete(*items)
        for item in items:
            self.numbers.pop(item, None)

    def number(self, item, column):
        index = (int(column[1:]) if column.startswith("#")
                 else self["columns"].index(column) + 1)
        if index in self.numbers[item]:
            return self.numbers[item][index]
        return float(self.set(item, column))

    def edit_number(self, item, column, value):
        if value == float(self.set(item, column)):
            return
        self.numbers[item][int(column[1:])] = value
        self.set(item, column, display_float(value))
