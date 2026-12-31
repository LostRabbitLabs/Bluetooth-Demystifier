#!/usr/bin/env python3
import os
import signal
import socket
import sqlite3
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_DB_PATH = os.path.join(SCRIPT_DIR, 'data', 'DBs', 'settings.db')
APP_HOST = '127.0.0.1'
APP_PORT = 5000
STOP_TIMEOUT_SECONDS = 20
FORCE_STOP_GRACE_SECONDS = 5
POLL_INTERVAL_SECONDS = 0.2

def _app_is_running():
    try:
        with socket.create_connection((APP_HOST, APP_PORT), timeout=1):
            return True
    except OSError:
        return False


def _read_monitor_pid():
    if not os.path.exists(SETTINGS_DB_PATH):
        return False, None
    try:
        conn = sqlite3.connect(f'file:{SETTINGS_DB_PATH}?mode=ro', uri=True, timeout=5)
    except sqlite3.OperationalError as error:
        print(f"Could not open settings.db read-only: {error}", file=sys.stderr)
        return False, None
    try:
        row = conn.execute(
            'SELECT running, pid FROM monitor_status WHERE id = 1'
        ).fetchone()
    except sqlite3.OperationalError:
        return False, None
    finally:
        conn.close()
    if row is None:
        return False, None
    return bool(row[0]), row[1]


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _wait_until_gone(pid, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(POLL_INTERVAL_SECONDS)
    return not _pid_alive(pid)


def _kill_pid(pid):
    try:
        os.kill(pid, signal.SIGINT)
    except ProcessLookupError:
        return True
    except PermissionError:
        print(f"Permission denied signalling PID {pid}; re-run with sudo.", file=sys.stderr)
        return False
    if _wait_until_gone(pid, STOP_TIMEOUT_SECONDS):
        return True

    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            return True
        if _wait_until_gone(pid, FORCE_STOP_GRACE_SECONDS):
            return True
    return not _pid_alive(pid)


def _clear_status_row():
    try:
        conn = sqlite3.connect(SETTINGS_DB_PATH, timeout=5)
    except sqlite3.OperationalError as error:
        print(f"Killed the monitor but could not update settings.db: {error}", file=sys.stderr)
        return
    try:
        conn.execute('UPDATE monitor_status SET running = 0, pid = NULL WHERE id = 1')
        conn.commit()
    except sqlite3.OperationalError as error:
        print(f"Killed the monitor but could not update settings.db: {error}", file=sys.stderr)
    finally:
        conn.close()


def main():
    if _app_is_running():
        print(
            f"app.py appears to be running (port {APP_PORT} is open).\n"
            "It manages bluez_monitor.py itself -- use the UI's Stop button instead "
            "of this script.",
            file=sys.stderr,
        )
        return 1

    running, pid = _read_monitor_pid()
    if not running or pid is None:
        print("No running bluez_monitor.py recorded in settings.db; nothing to kill.")
        return 0

    if not _pid_alive(pid):
        print(f"Recorded PID {pid} is not alive; clearing stale status.")
        _clear_status_row()
        return 0

    if os.geteuid() != 0:
        print(f"Monitor PID {pid} is running as root; re-running this script under sudo...")
        try:
            os.execvp('sudo', ['sudo', sys.executable, os.path.abspath(__file__), *sys.argv[1:]])
        except OSError as error:
            print(f"Could not escalate with sudo: {error}", file=sys.stderr)
            return 1

    print(f"Stopping bluez_monitor.py (PID {pid})...")
    if _kill_pid(pid):
        print(f"Monitor (PID {pid}) stopped.")
        _clear_status_row()
        return 0

    print(f"Failed to stop monitor PID {pid} even after SIGKILL.", file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
