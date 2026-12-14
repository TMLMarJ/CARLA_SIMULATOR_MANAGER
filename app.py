import multiprocessing
import os

from gui.application import Manager


def main():
    multiprocessing.freeze_support()
    app = Manager()
    scenario = os.getenv("CARLA_WP01", "").strip().upper()
    if scenario:
        from gui.responsiveness import TkProbe
        app.wp01 = TkProbe(app, scenario)
    app.mainloop()


if __name__ == "__main__":
    main()
