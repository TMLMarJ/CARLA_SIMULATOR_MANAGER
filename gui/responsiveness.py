"""Optional WP-01 probe. All sampling and operation markers use one monotonic clock."""
import csv
import math
import statistics
import time
from datetime import datetime
from pathlib import Path

INTERVAL_MS = 10


def summarize(intervals):
    ordered = sorted(intervals)
    n = len(ordered)
    lines = [
        f"Intervals: {n}",
        f"Sample span: {sum(ordered) / 1000:.6f} s",
        f"Mean: {statistics.mean(ordered):.3f} ms",
        f"Median: {statistics.median(ordered):.3f} ms",
        f"P95: {ordered[math.ceil(0.95 * n) - 1]:.3f} ms",
        f"P99: {ordered[math.ceil(0.99 * n) - 1]:.3f} ms",
        f"Maximum: {ordered[-1]:.3f} ms",
    ]
    for threshold in (50, 100, 250):
        count = sum(value > threshold for value in ordered)
        lines.append(f"> {threshold} ms: {count} ({100 * count / n:.3f}%)")
    return "\n".join(lines)


def write_run(directory, scenario, stamps, start, end):
    directory.mkdir(parents=True, exist_ok=True)
    name = datetime.now().strftime(f"WP01_{scenario}_%Y%m%d_%H%M%S_%f")
    intervals = [(b - a) / 1e6 for a, b in zip(stamps, stamps[1:])]
    with (directory / (name + ".csv")).open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["event", "perf_counter_ns", "interval_ms", "excess_ms"])
        rows = [("start", start, "", ""), ("end", end, "", ""),
                ("callback", stamps[0], "", "")]
        rows.extend(("callback", t, f"{dt:.6f}", f"{max(0, dt - INTERVAL_MS):.6f}")
                    for t, dt in zip(stamps[1:], intervals))
        writer.writerows(sorted(rows, key=lambda row: row[1]))
    report = (f"WP-01 / {scenario}\nStart: {start} ns\nEnd: {end} ns\n"
              f"Operation duration: {(end - start) / 1e9:.6f} s\n"
              f"Requested interval: {INTERVAL_MS} ms\n{summarize(intervals)}\n")
    path = directory / (name + ".txt")
    path.write_text(report, encoding="utf-8")
    print(report, path.resolve(), flush=True)


class TkProbe:
    def __init__(self, root, scenario):
        if scenario not in ("A", "B", "C", "D", "E"):
            raise ValueError("CARLA_WP01 must be A, B, C, D or E")
        self.root = root
        self.scenario = scenario
        self.previous = self.start = self.end = None
        self.stamps = []
        if scenario == "B":
            # Remember the callback just before the map operation for the first gap.
            root.after(INTERVAL_MS, self.tick)
            print("WP-01 B: waiting for a confirmed map change.", flush=True)
        else:
            root.bind_all("<F8>", self.begin, add="+")
            print(f"WP-01 {scenario}: press F8 in Tk to sample for 30 s.", flush=True)

    def begin(self, event=None):
        if self.start is None:
            self.start = time.perf_counter_ns()
            print(f"WP-01 {self.scenario} started", flush=True)
            self.root.after(INTERVAL_MS, self.tick)

    def map_start(self):
        if self.scenario == "B" and self.start is None:
            self.start = time.perf_counter_ns()
            if self.previous is not None:
                self.stamps.append(self.previous)

    def map_end(self):
        if self.scenario == "B" and self.start is not None and self.end is None:
            self.end = time.perf_counter_ns()

    def tick(self):
        now = time.perf_counter_ns()
        self.previous = now
        if self.start is not None:
            self.stamps.append(now)
            if self.scenario != "B" and now - self.start >= 30_000_000_000:
                self.end = now
            if self.end is not None and len(self.stamps) >= 2:
                stamps, start, end = self.stamps, self.start, self.end
                self.stamps, self.start, self.end = [], None, None
                self.root.after_idle(write_run, Path("wp01_results"), self.scenario,
                                     stamps, start, end)
                if self.scenario != "B":
                    return
        self.root.after(INTERVAL_MS, self.tick)
