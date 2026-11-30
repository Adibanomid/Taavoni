"""Windows local test launcher. Run using the Start/Stop VBS shortcuts."""
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
import urllib.request
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent
PYTHON = Path(sys.executable).with_name("python.exe")
URL = "http://127.0.0.1:8000/"
PORT = 18761
flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
root = tk.Tk()
root.title("Taavoni")
root.geometry("440x140")
root.resizable(False, False)
label = ttk.Label(root, text="Starting application...", anchor="center")
label.pack(fill="x", padx=20, pady=20)
spinner = ttk.Progressbar(root, mode="indeterminate")
spinner.pack(fill="x", padx=25)
spinner.start()
root.protocol("WM_DELETE_WINDOW", lambda: None)
events = queue.Queue()
process = None
listener = None
stop_client = None
busy = False

def command(*args):
    return subprocess.run([str(PYTHON), str(BASE / "manage.py"), *args], cwd=BASE, creationflags=flags, capture_output=True, text=True, encoding="utf-8", errors="replace")

def start_worker():
    global process
    try:
        # Refuse to claim an unrelated server already using our HTTP port.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 8000))
        process = subprocess.Popen([str(PYTHON), str(BASE / "manage.py"), "runserver", "127.0.0.1:8000", "--noreload", "--nothreading"], cwd=BASE, creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if process.poll() is not None: raise RuntimeError("Server could not start. Run manage.py check from the setup guide.")
            try:
                with urllib.request.urlopen(URL, timeout=1) as response:
                    if response.status == 200:
                        events.put(("ready", "")); return
            except Exception: time.sleep(.3)
        raise RuntimeError("Server startup timed out")
    except Exception as error:
        if process and process.poll() is None: process.terminate()
        events.put(("error", str(error)))

def backup_stop():
    try:
        result = command("local_backup")
        if result.returncode: raise RuntimeError("Backup failed. The application is still running. Check disk space and folder permissions, then try Stop again.")
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=15)
        events.put(("stopped", "Backup saved. Application stopped."))
    except Exception as error: events.put(("stop_error", str(error)))

def stop_worker():
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=3) as client:
            client.settimeout(None)
            client.sendall(b"STOP")
            result = client.recv(4096).decode("utf-8")
            if not result.startswith("OK"): raise RuntimeError(result)
        events.put(("finished", ""))
    except Exception as error: events.put(("error", "Unable to stop through the launcher: " + str(error)))

def poll():
    global stop_client, busy
    if listener and not busy:
        try:
            client, _ = listener.accept()
            client.settimeout(1)
            if client.recv(16) == b"STOP":
                stop_client = client; busy = True
                root.deiconify(); label.config(text="Saving backup, then stopping... Please wait.")
                threading.Thread(target=backup_stop, daemon=True).start()
            else: client.close()
        except (BlockingIOError, socket.timeout): pass
    try:
        kind, detail = events.get_nowait()
        if kind == "ready":
            webbrowser.open(URL); root.withdraw()
        elif kind in ("stopped", "stop_error"):
            if stop_client:
                stop_client.sendall((("OK " if kind == "stopped" else "ERROR ") + detail).encode("utf-8")); stop_client.close(); stop_client = None
            busy = False
            if kind == "stopped": root.destroy(); return
            messagebox.showerror("Backup failed", detail); root.withdraw()
        elif kind == "finished":
            messagebox.showinfo("Taavoni", "Backup saved. Application stopped."); root.destroy(); return
        elif kind == "error":
            messagebox.showerror("Taavoni", detail); root.destroy(); return
    except queue.Empty: pass
    root.after(200, poll)

if len(sys.argv) > 1 and sys.argv[1] == "stop":
    label.config(text="Saving backup, then stopping... Please wait.")
    threading.Thread(target=stop_worker, daemon=True).start()
else:
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", PORT)); listener.listen(2); listener.setblocking(False)
    except OSError:
        listener.close(); webbrowser.open(URL); root.destroy(); sys.exit(0)
    threading.Thread(target=start_worker, daemon=True).start()
root.after(200, poll)
root.mainloop()
