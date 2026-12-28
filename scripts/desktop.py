"""Disposable desktop front door for the Phase 14 local gateway."""
import math
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

import httpx

from scripts.local_app import dashboard_assets, running


class Runtime:
    """Own the entire service lifetime off the Tk event thread."""

    def __init__(self):
        self.cancel = threading.Event()
        self.finished = threading.Event()
        self.session = None
        self.result = "Stopped"
        self.thread = threading.Thread(target=self.run, name="Actvern local", daemon=False)

    def run(self):
        try:
            with running(assets=dashboard_assets()) as session:
                self.session = session
                end = time.monotonic() + 86400
                while not self.cancel.wait(.1) and not session.stop.is_set():
                    now = time.monotonic()
                    if not session.paired.is_set() and (now >= session.deadline or not session.attempts):
                        self.result = "Pairing ended"
                        break
                    if now >= end:
                        self.result = "Session expired"
                        break
                session.stop.set()
        except Exception:
            self.result = "Startup or cleanup failed"
        finally:
            self.session = None
            self.finished.set()

    def close(self):
        self.cancel.set()
        self.thread.join()


class Window(tk.Tk):
    def readprofile(self, *args):
        # Do not source user Tcl/Python startup scripts.
        pass

    def __init__(self, runtime):
        super().__init__(className="Actvern")
        self.withdraw()
        self.title("Actvern Local")
        self.runtime = runtime
        self.revealed = False
        self.closing = False
        self.protocol("WM_DELETE_WINDOW", self.confirm)
        self.configure(bg="#12273a")
        panel = tk.Frame(self, bg="#ffffff", padx=28, pady=24)
        panel.pack(fill="both", expand=True, padx=2, pady=(6, 2))

        def label(value="", size=11, color="#193047", weight="normal"):
            item = tk.Label(panel, text=value, bg="white", fg=color, anchor="w",
                            font=("TkDefaultFont", size, weight), justify="left")
            item.pack(anchor="w", fill="x", pady=4)
            return item

        label("ACTVERN    /    LOCAL PREVIEW", 10, "#086851", "bold")
        self.status = label("Starting local gateway…", 19, weight="bold")
        self.info = label("Preparing a temporary SQLite workspace.")
        self.address = label(size=13, weight="bold")
        self.code = label(size=17, color="#086851", weight="bold")
        controls = tk.Frame(panel, bg="white")
        controls.pack(fill="x", pady=12)
        self.reveal = tk.Button(controls, text="Show code", command=self.toggle)
        self.reveal.pack(side="left")
        self.copy = tk.Button(controls, text="Copy address", command=self.copy_address)
        self.copy.pack(side="left", padx=8)
        self.stop = tk.Button(controls, text="Stop Actvern", command=self.confirm)
        self.stop.pack(side="right")
        label("Synthetic tools only   ·   Stopping discards this workspace.", 10, "#485d71")
        self.refresh()

    def toggle(self):
        self.revealed = not self.revealed
        self.refresh()

    def copy_address(self):
        address = self.address.cget("text")
        if address:
            self.clipboard_clear()
            self.clipboard_append(address)
            self.copy.configure(text="Address copied")

    def confirm(self):
        if self.runtime.finished.is_set():
            self.quit()
        elif not self.closing and messagebox.askyesno(
                "Stop Actvern?", "Discard the temporary workspace and its audit history?",
                parent=self, default="no"):
            self.closing = True
            self.runtime.cancel.set()
            self.refresh()

    def refresh(self):
        session = self.runtime.session
        done = self.runtime.finished.is_set()
        pairing = False
        if done:
            self.status.configure(text=self.runtime.result)
            self.info.configure(text="Check the dashboard build and temporary storage."
                                if self.runtime.result.endswith("failed") else "Close this window to finish.")
            self.stop.configure(text="Close", state="normal")
        elif self.closing or (session and session.stop.is_set()):
            self.status.configure(text="Stopping…")
            self.info.configure(text="Waiting for the gateway to close.")
            self.stop.configure(state="disabled")
        elif session:
            if session.paired.is_set():
                self.status.configure(text="Browser paired")
                self.info.configure(text="Keep the dashboard tab open. Review decisions there.")
            else:
                remaining = math.ceil(session.deadline - time.monotonic())
                pairing = remaining > 0 and session.attempts > 0
                self.status.configure(text="Pair your browser" if pairing else "Pairing ended")
                self.info.configure(text=f"Open this address and enter the code within {max(0, remaining)}s.")
        self.address.configure(text=session.origin + "/local" if pairing else "")
        self.code.configure(text=(session.code if self.revealed else "•••• •••• •••• ••••") if pairing else "")
        self.reveal.configure(state="normal" if pairing else "disabled",
                              text="Hide code" if self.revealed and pairing else "Show code")
        self.copy.configure(state="normal" if pairing else "disabled")
        return done

    def poll(self):
        if self.refresh():
            if self.closing:
                self.quit()
            return
        self.after(150, self.poll)


def smoke(window, runtime):
    """Exercise a hidden native window and a fresh gateway without approving anything."""
    limit = time.monotonic() + 35
    while not runtime.session and not runtime.finished.wait(.05):
        if time.monotonic() > limit:
            return 1
    session = runtime.session
    if not session:
        return 1
    window.refresh()
    window.reveal.invoke()
    window.update_idletasks()
    if window.code.cget("text") != session.code:
        return 1
    with httpx.Client(base_url=session.origin, trust_env=False, headers={"Origin": session.origin}) as client:
        client.get("/local").raise_for_status()
        for asset in session.assets:
            client.get(asset).raise_for_status()
        if client.get("/health").json()["mode"] != "synthetic-demo":
            return 1
        reply = client.post("/api/local/pair", headers={"Authorization": "Bearer " + session.code})
        admin = {"Authorization": "Bearer " + reply.raise_for_status().json()["admin"]}
        window.refresh()
        if window.code.cget("text") or window.status.cget("text") != "Browser paired":
            return 1
        client.get("/api/workspace", headers=admin).raise_for_status()
        client.post("/api/local/stop", headers=admin).raise_for_status()
    return 0 if runtime.finished.wait(25) and runtime.result == "Stopped" else 1


def main():
    if sys.argv[1:] not in ([], ["--self-test"]):
        return 2
    runtime = Runtime()
    window = Window(runtime)
    runtime.thread.start()
    try:
        if sys.argv[1:]:
            return smoke(window, runtime)
        window.deiconify()
        window.poll()
        window.mainloop()
        return 0
    finally:
        runtime.close()
        window.destroy()


if __name__ == "__main__":
    raise SystemExit(main())
