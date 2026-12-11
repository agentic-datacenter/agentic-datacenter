"""Local, simulation-only manual stop button. Requires Tkinter.

Run with: uv run python examples/circa-safety-console/console.py
No real equipment is connected. No agent-facing API.
"""
import tkinter as tk

from agentic_datacenter.scenarios.circa import Condition, ReferenceSupervisor


def main() -> None:
    supervisor = ReferenceSupervisor()
    root = tk.Tk()
    root.title("ADC CIRCA — simulation only")
    root.minsize(440, 340)
    state = tk.StringVar()
    tk.Label(root, text="Independent local safety console", font=("TkDefaultFont", 15)).pack(pady=12)
    tk.Label(root, textvariable=state, wraplength=400).pack(pady=8)

    def refresh() -> None:
        label = "INHIBITED" if supervisor.inhibited else "ARMED"
        state.set(label + " | " + ", ".join(sorted(c.value for c in supervisor.active)))

    def stop() -> None:
        supervisor.press_stop()
        refresh()

    def clear() -> None:
        supervisor.clear(Condition.MANUAL_STOP)
        refresh()

    def reset() -> None:
        supervisor.reset()
        refresh()

    def arm() -> None:
        supervisor.arm()
        refresh()

    tk.Button(
        root, text="EMERGENCY STOP — AGENT CONTROL", command=stop,
        bg="#b91c1c", fg="white", activebackground="#991b1b",
        font=("TkDefaultFont", 13, "bold"), padx=12, pady=16,
    ).pack(fill="x", padx=16, pady=10)
    tk.Button(root, text="Release simulated stop input", command=clear).pack(pady=3)
    tk.Button(root, text="Local reset (does not arm)", command=reset).pack(pady=3)
    tk.Button(root, text="Separate local arm", command=arm).pack(pady=3)
    tk.Label(root, text="Reference model only. Not connected to ADC plant or hardware.").pack(pady=10)
    refresh()
    root.mainloop()


if __name__ == "__main__":
    main()
