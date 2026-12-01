"""Start VM Wholesale in the background and open it like an app (no black window).

    pythonw launcher.py            start the app if needed, then open its window
    pythonw launcher.py --server   only start it in the background (used when Windows starts)
    pythonw launcher.py --stop     stop it
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("PORT", 5000))
URL = f"http://localhost:{PORT}"


def data_dir():
    cfg = os.path.join(APP_DIR, "install.json")
    if os.path.exists(cfg):
        with open(cfg, encoding="utf-8-sig") as f:
            return json.load(f)["data_dir"]
    return os.path.join(APP_DIR, "data")


def running():
    try:
        with urllib.request.urlopen(URL + "/sw.js", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def start_server():
    if running():
        return True
    d = data_dir()
    os.makedirs(d, exist_ok=True)
    env = dict(os.environ, VM_DATA_DIR=d, VM_NO_BROWSER="1")
    log = open(os.path.join(d, "server.log"), "a")
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x08000000  # DETACHED_PROCESS | CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen([sys.executable, os.path.join(APP_DIR, "app.py")], cwd=APP_DIR, env=env,
                            stdout=log, stderr=log, stdin=subprocess.DEVNULL, **kw)
    with open(os.path.join(d, "server.pid"), "w") as f:
        f.write(str(proc.pid))
    for _ in range(60):
        if running():
            return True
        if proc.poll() is not None:
            return False
        time.sleep(0.5)
    return running()


def stop_server():
    pid_file = os.path.join(data_dir(), "server.pid")
    if not os.path.exists(pid_file):
        return
    with open(pid_file) as f:
        pid = int(f.read().strip() or 0)
    if pid:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"], capture_output=True,
                               creationflags=0x08000000)
            else:
                os.kill(pid, 15)
        except Exception:
            pass
    os.remove(pid_file)


def open_window():
    """Open in Edge or Chrome 'app mode' (own window, own icon, no address bar); else the normal browser."""
    if os.name == "nt":
        pf = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
        candidates = [os.path.join(p, *rel) for p in pf if p for rel in (
            ("Microsoft", "Edge", "Application", "msedge.exe"),
            ("Google", "Chrome", "Application", "chrome.exe"))]
    else:
        candidates = [shutil.which(n) or "" for n in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser")]
    for exe in candidates:
        if exe and os.path.exists(exe):
            subprocess.Popen([exe, f"--app={URL}", "--window-size=1360,860"])
            return
    webbrowser.open(URL)


def message(text):
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "VM Wholesale", 0x10)
    else:
        print(text)


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--stop":
        stop_server()
    elif not start_server():
        message("VM Wholesale could not start.\n\nDetails are in:\n" + os.path.join(data_dir(), "server.log"))
    elif arg != "--server":
        open_window()
