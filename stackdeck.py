#!/usr/bin/env python3
"""StackDeck: local process dashboard for Debian under Termux/proot."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
CONFIG_DIR = Path.home() / ".config" / "stackdeck"
STATE_DIR = Path.home() / ".local" / "state" / "stackdeck"
PID_DIR = STATE_DIR / "pids"
LOG_DIR = STATE_DIR / "logs"
CONFIG_FILE = CONFIG_DIR / "config.json"
SERVICES = {
    "sonarr": {"name": "Sonarr", "port": 8989, "command": "/opt/Sonarr/Sonarr -nobrowser"},
    "prowlarr": {"name": "Prowlarr", "port": 9696, "command": "/opt/Prowlarr/Prowlarr -nobrowser"},
    "qbittorrent": {"name": "qBittorrent", "port": 8080, "command": "qbittorrent-nox --webui-port=8080"},
    "jellyfin": {"name": "Jellyfin", "port": 8096, "command": "jellyfin"},
}
CLK_TCK = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")
_previous_cpu: dict[str, tuple[int, float]] = {}

# Use the persistent tmux server owned by Termux, not a short-lived proot server.
TERMUX_TMUX = Path("/data/data/com.termux/files/usr/bin/tmux")
TERMUX_HOME = Path("/data/data/com.termux/files/home")
TMUX_SOCKET = str(TERMUX_HOME / ".stackdeck-tmux.sock")


def tmux_command(*args: str) -> list[str]:
    if TERMUX_TMUX.is_file() and os.access(TERMUX_TMUX, os.X_OK):
        return [str(TERMUX_TMUX), "-S", TMUX_SOCKET, *args]
    binary = shutil.which("tmux")
    return [binary or "tmux", *args]


def parse_content_length(value: str | None) -> int:
    """Validate a bounded HTTP request body length."""
    if value is None:
        return 0
    try:
        length = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid Content-Length") from exc
    if length < 0:
        raise ValueError("Invalid Content-Length")
    if length > 16384:
        raise ValueError("Request too large")
    return length


def local_origin_allowed(origin: str, host: str, port: int) -> bool:
    """Only accept browser origins served by this exact loopback endpoint."""
    try:
        parsed = urlparse(origin)
        return (
            parsed.scheme == "http"
            and parsed.hostname == host
            and parsed.port == port
            and parsed.username is None
            and parsed.password is None
            and parsed.path == ""
            and parsed.params == ""
            and parsed.query == ""
            and parsed.fragment == ""
        )
    except ValueError:
        return False


def ensure_dirs() -> None:
    for folder in (CONFIG_DIR, PID_DIR, LOG_DIR):
        folder.mkdir(parents=True, exist_ok=True)


def load_config() -> dict:
    ensure_dirs()
    defaults = {
        key: {
            "command": item["command"],
            "workdir": str(Path.home()),
            "port": item["port"],
        }
        for key, item in SERVICES.items()
    }
    try:
        stored = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(stored, dict):
            for key in SERVICES:
                if isinstance(stored.get(key), dict):
                    defaults[key].update(stored[key])
    except (OSError, ValueError):
        pass

    # Migrate the previous invalid GNU-style browser flag to Servarr's
    # documented Linux flag, including configs saved by older StackDeck versions.
    legacy_commands = {
        "sonarr": {"sonarr --no-browser", "sonarr -nobrowser"},
        "prowlarr": {"prowlarr --no-browser", "prowlarr -nobrowser"},
    }
    migrated = False
    for key, legacy_set in legacy_commands.items():
        if str(defaults[key].get("command", "")).strip() in legacy_set:
            defaults[key]["command"] = SERVICES[key]["command"]
            migrated = True
    if migrated:
        save_config(defaults)

    return defaults


def save_config(config: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(config, indent=2), encoding="utf-8")
    temp.replace(CONFIG_FILE)


def pid_path(key: str) -> Path:
    return PID_DIR / f"{key}.pid"


def tmux_session(key: str) -> str:
    return f"stackdeck-{key}"


def tmux_available() -> bool:
    return (TERMUX_TMUX.is_file() and os.access(TERMUX_TMUX, os.X_OK)) or shutil.which("tmux") is not None


def tmux_has_session(key: str) -> bool:
    if not tmux_available():
        return False
    result = subprocess.run(
        tmux_command("has-session", "-t", tmux_session(key)),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def read_pid(key: str) -> int | None:
    try:
        pid = int(pid_path(key).read_text().strip())
        os.kill(pid, 0)
        if not tmux_has_session(key):
            return None
        dead = subprocess.run(
            tmux_command("display-message", "-p", "-t", tmux_session(key), "#{pane_dead}"),
            capture_output=True, text=True,
        )
        if dead.returncode or dead.stdout.strip() == "1":
            return None
        return pid
    except (OSError, ValueError):
        return None


def process_info(pid: int) -> tuple[int, int, int] | None:
    """Return process group, CPU ticks, and resident bytes for a live process."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
        end = raw.rfind(")")
        fields = raw[end + 2 :].split()
        # fields begin at proc stat field 3 (state).
        pgrp = int(fields[2])
        utime = int(fields[11])
        stime = int(fields[12])
        rss_pages = int(fields[21])
        return pgrp, utime + stime, rss_pages * PAGE_SIZE
    except (OSError, ValueError, IndexError):
        return None


def group_stats(leader: int) -> tuple[float, int, int]:
    info = process_info(leader)
    if not info:
        return 0.0, 0, 0
    pgrp = info[0]
    ticks = 0
    memory = 0
    members = 0
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        entries = []
    for entry in entries:
        if not entry.name.isdigit():
            continue
        item = process_info(int(entry.name))
        if item and item[0] == pgrp:
            ticks += item[1]
            memory += item[2]
            members += 1
    now = time.monotonic()
    previous = _previous_cpu.get(str(leader))
    _previous_cpu[str(leader)] = (ticks, now)
    cpu = 0.0
    if previous and now > previous[1]:
        cpu = max(0.0, (ticks - previous[0]) / CLK_TCK / (now - previous[1]) * 100.0)
    return min(cpu, 100.0 * (os.cpu_count() or 1)), memory, members


def service_state(key: str, config: dict) -> dict:
    pid = read_pid(key)
    command = str(config[key].get("command", "")).strip()
    if pid is None:
        pid_path(key).unlink(missing_ok=True)
        return {
            "id": key, "name": SERVICES[key]["name"], "status": "stopped",
            "pid": None, "cpu": 0, "memory": 0, "processes": 0,
            "port": config[key].get("port", SERVICES[key]["port"]),
            "command": command, "workdir": str(config[key].get("workdir") or Path.home()), "configured": bool(command),
            "log": f"{key}.log",
        }
    cpu, memory, count = group_stats(pid)
    return {
        "id": key, "name": SERVICES[key]["name"], "status": "running",
        "pid": pid, "cpu": round(cpu, 1), "memory": memory,
        "processes": count, "port": config[key].get("port", SERVICES[key]["port"]),
        "command": command, "workdir": str(config[key].get("workdir") or Path.home()), "configured": bool(command),
        "log": f"{key}.log",
    }


def all_states() -> list[dict]:
    config = load_config()
    return [service_state(key, config) for key in SERVICES]


def start_service(key: str) -> tuple[bool, str]:
    if key not in SERVICES:
        return False, "Unknown service"
    config = load_config()
    if read_pid(key):
        return False, "Service is already running"
    raw_command = str(config[key].get("command", "")).strip()
    if not raw_command:
        return False, "Set a launch command in Configure first"
    try:
        args = shlex.split(raw_command)
    except ValueError as exc:
        return False, f"Invalid command: {exc}"
    if not args:
        return False, "Launch command is empty"
    executable = args[0]
    resolved = shutil.which(executable) if not os.path.isabs(executable) else executable
    if not resolved or not os.path.isfile(resolved) or not os.access(resolved, os.X_OK):
        return False, f"Executable not found or not executable: {executable}"
    workdir = str(config[key].get("workdir") or Path.home())
    if not Path(workdir).is_dir():
        return False, f"Working directory does not exist: {workdir}"
    if not tmux_available():
        return False, "tmux is missing. In Debian run: apt install -y tmux"
    session = tmux_session(key)
    if tmux_has_session(key):
        return False, "A tmux session already exists; inspect it or stop it first"
    debian_command = "cd " + shlex.quote(workdir) + " && exec " + shlex.join([resolved, *args[1:]])
    launch = "exec proot-distro login debian -- bash -lc " + shlex.quote(debian_command)
    result = subprocess.run(
        tmux_command("new-session", "-d", "-s", session, "-c", str(TERMUX_HOME), launch),
        capture_output=True, text=True,
    )
    if result.returncode:
        return False, result.stderr.strip() or "Could not create tmux session"
    subprocess.run(
        tmux_command("set-option", "-t", session, "remain-on-exit", "on"),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    time.sleep(0.35)
    pane = subprocess.run(
        tmux_command("display-message", "-p", "-t", session, "#{pane_pid}"),
        capture_output=True, text=True,
    )
    if pane.returncode or not pane.stdout.strip().isdigit():
        subprocess.run(tmux_command("kill-session", "-t", session), capture_output=True)
        return False, "Could not identify the service process"
    pid = int(pane.stdout.strip())
    pid_path(key).write_text(str(pid), encoding="utf-8")
    dead = subprocess.run(
        tmux_command("display-message", "-p", "-t", session, "#{pane_dead}"),
        capture_output=True, text=True,
    )
    if dead.stdout.strip() == "1":
        return False, f"Process exited during startup. Inspect the {session} tmux session."
    return True, f"{SERVICES[key]['name']} started in tmux session {session} (PID {pid})"


def stop_service(key: str) -> tuple[bool, str]:
    if key not in SERVICES:
        return False, "Unknown service"
    session = tmux_session(key)
    if not tmux_has_session(key):
        pid_path(key).unlink(missing_ok=True)
        return False, "Service is not running"
    pid = read_pid(key)
    subprocess.run(tmux_command("kill-session", "-t", session),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pid_path(key).unlink(missing_ok=True)
    if pid is not None:
        _previous_cpu.pop(str(pid), None)
    return True, f"{SERVICES[key]['name']} stopped"


def read_log(key: str) -> str:
    session = tmux_session(key)
    if tmux_has_session(key):
        result = subprocess.run(
            tmux_command("capture-pane", "-p", "-t", session, "-S", "-3000"),
            capture_output=True, text=True,
        )
        if result.returncode == 0:
            return result.stdout[-12000:] or "Session is running; no output yet."
    path = LOG_DIR / f"{key}.log"
    try:
        data = path.read_bytes()[-12000:]
        return data.decode("utf-8", errors="replace")
    except OSError:
        return "No log output yet."


class Handler(BaseHTTPRequestHandler):
    server_version = "StackDeck/0.1"

    def log_message(self, fmt: str, *args) -> None:
        print(f"[StackDeck] {self.client_address[0]} - {fmt % args}")

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_text(self, body: str, content_type: str, status: int = 200) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def body_json(self) -> dict:
        length = parse_content_length(self.headers.get("Content-Length"))
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw or b"{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Invalid JSON body") from exc
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object")
        return value

    def valid_local_request(self) -> bool:
        try:
            host_header = self.headers.get("Host", "")
            parsed_host = urlparse("//" + host_header)
            host = (parsed_host.hostname or "").lower()
            host_port = parsed_host.port
            if parsed_host.username is not None or parsed_host.password is not None or parsed_host.path:
                return False
        except ValueError:
            return False
        server_host, server_port = self.server.server_address[:2]
        if host not in ("127.0.0.1", "localhost") or host_port != server_port:
            return False
        if server_host not in ("127.0.0.1", "localhost", "::1"):
            return False
        origin = self.headers.get("Origin")
        if origin:
            return local_origin_allowed(origin, host, server_port)
        return True

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/status":
            self.send_json({"services": all_states()})
            return
        if path.startswith("/api/log/"):
            key = path.rsplit("/", 1)[-1]
            if key not in SERVICES:
                self.send_json({"error": "Unknown service"}, 404)
                return
            self.send_json({"log": read_log(key)})
            return
        if path in ("/", "/index.html"):
            try:
                self.send_text((WEB / "index.html").read_text(encoding="utf-8"), "text/html; charset=utf-8")
            except OSError:
                self.send_text("StackDeck web interface is missing.", "text/plain", 500)
            return
        self.send_json({"error": "Not found"}, 404)

    def do_POST(self) -> None:
        if not self.valid_local_request():
            self.send_json({"error": "Local requests only"}, 403)
            return
        path = urlparse(self.path).path
        try:
            payload = self.body_json()
        except ValueError as exc:
            self.send_json({"error": str(exc)}, 400)
            return
        parts = path.strip("/").split("/")
        if path == "/api/shutdown":
            self.send_json({"ok": True, "message": "StackDeck is shutting down."})
            def shutdown_server() -> None:
                time.sleep(0.25)
                self.server.shutdown()
            threading.Thread(target=shutdown_server, daemon=True).start()
            return
        if path == "/api/update":
            try:
                result = subprocess.run(
                    ["git", "-C", str(ROOT), "pull", "--ff-only"],
                    capture_output=True, text=True, timeout=60, check=False,
                )
            except subprocess.TimeoutExpired:
                self.send_json({"ok": False, "message": "Git pull timed out after 60 seconds"}, 504)
                return
            except OSError as exc:
                self.send_json({"ok": False, "message": f"Could not run git: {exc}"}, 500)
                return
            output = (result.stdout + result.stderr).strip()
            if result.returncode:
                self.send_json({"ok": False, "message": output or "Git pull failed"}, 409)
                return
            host, port = self.server.server_address[:2]
            self.send_json({"ok": True, "message": (output + "\\n" if output else "") + "Restarting StackDeck…"})
            def restart_dashboard() -> None:
                time.sleep(0.6)
                if tmux_has_session("dashboard"):
                    subprocess.Popen(
                        tmux_command("respawn-pane", "-k", "-t", "stackdeck-dashboard:0.0",
                         f"python3 {shlex.quote(str(ROOT / 'stackdeck.py'))} --host {shlex.quote(str(host))} --port {port}"),
                        cwd=str(ROOT), stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        start_new_session=True, close_fds=True,
                    )
                else:
                    self.server.shutdown()
                    self.server.server_close()
                    subprocess.Popen(
                        [sys.executable, str(ROOT / "stackdeck.py"), "--host", str(host), "--port", str(port)],
                        cwd=str(ROOT), stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        start_new_session=True, close_fds=True,
                    )
            threading.Thread(target=restart_dashboard, daemon=True).start()
            return
        if len(parts) == 3 and parts[:2] == ["api", "action"]:
            key, action = parts[2], str(payload.get("action", ""))
            if key not in SERVICES:
                self.send_json({"error": "Unknown service"}, 404)
                return
            if action == "start":
                ok, message = start_service(key)
            elif action == "stop":
                ok, message = stop_service(key)
            elif action == "restart":
                stop_service(key)
                time.sleep(0.5)
                ok, message = start_service(key)
            else:
                self.send_json({"error": "Unknown action"}, 400)
                return
            if not ok:
                print(f"[StackDeck] {key} {action} failed: {message}", file=sys.stderr, flush=True)
            self.send_json({"ok": ok, "message": message}, 200 if ok else 400)
            return
        if len(parts) == 3 and parts[:2] == ["api", "config"]:
            key = parts[2]
            if key not in SERVICES:
                self.send_json({"error": "Unknown service"}, 404)
                return
            command = str(payload.get("command", "")).strip()
            workdir = str(payload.get("workdir", str(Path.home()))).strip()
            try:
                shlex.split(command)
            except ValueError as exc:
                self.send_json({"error": f"Invalid command: {exc}"}, 400)
                return
            if not Path(workdir).is_dir():
                self.send_json({"error": "Working directory must be an existing directory"}, 400)
                return
            config = load_config()
            config[key]["command"] = command
            config[key]["workdir"] = workdir
            save_config(config)
            self.send_json({"ok": True, "message": "Configuration saved"})
            return
        self.send_json({"error": "Not found"}, 404)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Run the StackDeck local dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port (default: 8765)")
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        parser.error("StackDeck intentionally binds to loopback only")
    ensure_dirs()
    load_config()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"StackDeck running at http://127.0.0.1:{args.port}")
    print("Press Ctrl+C to stop the dashboard.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStackDeck dashboard stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
