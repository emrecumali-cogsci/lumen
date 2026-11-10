"""tkinter control panel for the simulator. Must run in the main thread."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from lumen_bridge.backends.simulator import SimulatorBackend

BG = "#14161c"
PANEL = "#1d2029"
FG = "#e6e8ee"
MUTED = "#8a90a2"
ACCENT = "#7c9cff"
BUTTON = "#2a2f3c"
BUTTON_ACTIVE = "#3a4152"
FONT = ("Segoe UI", 10)
FONT_BOLD = ("Segoe UI Semibold", 11)


class ControlPanel:
    """Sliders and buttons that drive a SimulatorBackend from the GUI thread."""

    POLL_MS = 250

    def __init__(self, sim: SimulatorBackend, status: Callable[[], str] | None = None) -> None:
        self.sim = sim
        self.status = status
        self.root = tk.Tk()  # raises TclError without a display
        self.root.title("Lumen Simulator")
        self.root.configure(bg=BG, padx=16, pady=14)
        self.root.resizable(False, False)
        self._known_targets: list[str] = []
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Lumen.Horizontal.TScale", background=ACCENT, troughcolor=BG,
                        bordercolor=PANEL, lightcolor=ACCENT, darkcolor=ACCENT, sliderthickness=14)

        tk.Label(self.root, text="LUMEN  ·  EEG Simulator", bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 13)).pack(anchor="w")
        self._status_var = tk.StringVar(value="starting…")
        tk.Label(self.root, textvariable=self._status_var, bg=BG, fg=MUTED,
                 font=FONT).pack(anchor="w", pady=(0, 10))

        sliders = self._section("State")
        self._slider(sliders, "Calm", sim.calm, lambda v: setattr(sim, "calm", v))
        self._slider(sliders, "Focus", sim.focus, lambda v: setattr(sim, "focus", v))
        self._slider(sliders, "Signal quality", sim.quality, lambda v: setattr(sim, "quality", v))

        events = self._section("Events")
        row = tk.Frame(events, bg=PANEL)
        row.pack(fill="x")
        for text, action in (
            ("Blink", lambda: sim.trigger("blink")),
            ("Jaw", lambda: sim.trigger("jaw")),
            ("◀ Left", lambda: sim.move("left")),
            ("Right ▶", lambda: sim.move("right")),
        ):
            self._button(row, text, action).pack(side="left", expand=True, fill="x", padx=3)

        targets = self._section("Select target")
        self._targets_frame = tk.Frame(targets, bg=PANEL)
        self._targets_frame.pack(fill="x")
        self._render_targets()

    def run(self, should_close: Callable[[], bool], on_close: Callable[[], None]) -> None:
        """Enter the Tk main loop; polls `should_close` so the window follows the bridge."""

        def close() -> None:
            on_close()
            self.root.destroy()

        def poll() -> None:
            if should_close():
                close()
                return
            self._refresh()
            self.root.after(self.POLL_MS, poll)

        self.root.protocol("WM_DELETE_WINDOW", close)
        self.root.after(self.POLL_MS, poll)
        self.root.mainloop()

    # -- widgets ------------------------------------------------------------
    def _section(self, title: str) -> tk.Frame:
        tk.Label(self.root, text=title.upper(), bg=BG, fg=ACCENT,
                 font=("Segoe UI Semibold", 9)).pack(anchor="w", pady=(8, 2))
        frame = tk.Frame(self.root, bg=PANEL, padx=10, pady=8)
        frame.pack(fill="x")
        return frame

    def _slider(self, parent: tk.Frame, label: str, value: float,
                setter: Callable[[float], None]) -> None:
        header = tk.Frame(parent, bg=PANEL)
        header.pack(fill="x")
        tk.Label(header, text=label, bg=PANEL, fg=FG, font=FONT).pack(side="left")
        readout = tk.Label(header, text=f"{value:.2f}", bg=PANEL, fg=MUTED, font=FONT)
        readout.pack(side="right")

        def changed(raw: str) -> None:
            v = round(float(raw), 2)
            readout.configure(text=f"{v:.2f}")
            setter(v)

        scale = ttk.Scale(parent, from_=0.0, to=1.0, orient="horizontal", length=320,
                          style="Lumen.Horizontal.TScale", command=changed)
        scale.set(value)
        scale.pack(fill="x", pady=(2, 8))

    def _button(self, parent: tk.Widget, text: str, command: Callable[[], None]) -> tk.Button:
        return tk.Button(
            parent, text=text, command=command, bg=BUTTON, fg=FG, activebackground=BUTTON_ACTIVE,
            activeforeground=FG, relief="flat", bd=0, highlightthickness=0, padx=10, pady=6, font=FONT_BOLD,
            cursor="hand2",
        )

    # -- periodic refresh ---------------------------------------------------
    def _refresh(self) -> None:
        if self.status is not None:
            self._status_var.set(self.status())
        ids = [str(t["id"]) for t in self.sim.targets]
        if ids != self._known_targets:
            self._known_targets = ids
            self._render_targets()

    def _render_targets(self) -> None:
        for child in self._targets_frame.winfo_children():
            child.destroy()
        if not self._known_targets:
            tk.Label(self._targets_frame, text="No targets yet — waiting for the game.",
                     bg=PANEL, fg=MUTED, font=FONT).pack(anchor="w")
            return
        for i, target_id in enumerate(self._known_targets):
            btn = self._button(self._targets_frame, target_id,
                               lambda tid=target_id: self.sim.select(tid))
            btn.grid(row=i // 4, column=i % 4, padx=3, pady=3, sticky="ew")
        for col in range(min(4, len(self._known_targets))):
            self._targets_frame.columnconfigure(col, weight=1)
