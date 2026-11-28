#!/usr/bin/env python3
"""
Autonomous Minecraft Host Monitor Agent (Ubuntu Server 24.04)
Multithreaded, real-time log watcher with zero-latency player join/leave alerts,
command tracking, and chat logging.
ANSI-cleaned, canonical event triggers without artificial delays.
"""
import os
import sys
import time
import json
import re
import socket
import threading
import psutil
import requests
from glob import glob

CONFIG_FILE = "/opt/mc-agent/agent_config.json"

DEFAULT_CONFIG = {
    "server_url": "http://YOUR_SERVER_IP:8089",
    "agent_token": "c7a8f192-b430-4e58-9611-mcagentsecret2026",
    "log_path": "",
    "heartbeat_interval": 15
}

RECENT_LOGS = []
LOGS_LOCK = threading.Lock()
ACTIVE_LOG_PATH = ""

def load_config() -> dict:
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                merged = dict(DEFAULT_CONFIG)
                merged.update(cfg)
                return merged
        except Exception as e:
            print(f"[!] Error loading {CONFIG_FILE}: {e}")
    return dict(DEFAULT_CONFIG)

def find_minecraft_log() -> str:
    # 1. Try finding log via active Java Minecraft process
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (p.info.get("name") or "").lower()
            cmdline = p.info.get("cmdline") or []
            cmd_str = " ".join(cmdline).lower()
            if "java" in name or "java" in cmd_str:
                try:
                    for f in p.open_files():
                        if f.path.endswith(".log") and "logs" in f.path:
                            print(f"[+] Found log via Java process open_files: {f.path}")
                            return f.path
                except Exception:
                    pass

                try:
                    cwd = p.cwd()
                    candidate = os.path.join(cwd, "logs", "latest.log")
                    if os.path.exists(candidate):
                        print(f"[+] Found log via Java process cwd: {candidate}")
                        return candidate
                except Exception:
                    pass
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    # 2. Search common locations
    common_patterns = [
        "/opt/minecraft/logs/latest.log",
        "/opt/mc/logs/latest.log",
        "/home/*/minecraft/logs/latest.log",
        "/home/*/*/logs/latest.log",
        "/srv/minecraft/logs/latest.log",
        "/var/minecraft/logs/latest.log",
        "/root/minecraft/logs/latest.log",
        "/root/*/logs/latest.log"
    ]
    for p in common_patterns:
        matches = glob(p)
        if matches:
            return matches[0]

    for search_root in ["/home", "/opt", "/srv"]:
        try:
            for root, dirs, files in os.walk(search_root):
                if "latest.log" in files and "logs" in root:
                    return os.path.join(root, "latest.log")
        except Exception:
            pass

    return ""

def get_system_metrics() -> dict:
    cpu_pct = psutil.cpu_percent(interval=0.5)
    load = list(os.getloadavg()) if hasattr(os, "getloadavg") else [0.0, 0.0, 0.0]
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    boot_time = psutil.boot_time()
    uptime_sec = int(time.time() - boot_time)
    days, rem = divmod(uptime_sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    uptime_str = f"{days}д {hours}ч {mins}м" if days else f"{hours}ч {mins}м"

    return {
        "hostname": socket.gethostname(),
        "os_name": "Ubuntu 24.04",
        "cpu_pct": cpu_pct,
        "load_avg": [round(x, 2) for x in load],
        "ram_used_gb": round(mem.used / (1024**3), 2),
        "ram_total_gb": round(mem.total / (1024**3), 2),
        "ram_pct": mem.percent,
        "disk_used_gb": round(disk.used / (1024**3), 1),
        "disk_total_gb": round(disk.total / (1024**3), 1),
        "disk_pct": disk.percent,
        "uptime_str": uptime_str
    }

def find_minecraft_process() -> dict:
    res = {
        "java_running": False,
        "java_pid": None,
        "java_ram_mb": 0.0,
        "java_cpu_pct": 0.0,
        "java_cmd": ""
    }

    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (p.info.get("name") or "").lower()
            cmdline = p.info.get("cmdline") or []
            cmd_str = " ".join(cmdline).lower()

            if "java" in name or "java" in cmd_str:
                is_mc = any(term in cmd_str for term in [
                    "minecraft", "server.jar", "paper.jar", "fabric", "forge", "purpur", "spigot", "nogui"
                ])
                if not is_mc:
                    try:
                        for conn in p.net_connections(kind="inet"):
                            if conn.laddr.port == 25565:
                                is_mc = True
                                break
                    except Exception:
                        pass

                if is_mc:
                    res["java_running"] = True
                    res["java_pid"] = p.pid
                    res["java_cmd"] = " ".join(cmdline[:5])
                    mem_info = p.memory_info()
                    res["java_ram_mb"] = round(mem_info.rss / (1024**2), 1)
                    res["java_cpu_pct"] = p.cpu_percent(interval=0.1)
                    break
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    return res

def send_event(server_url: str, token: str, event_type: str, data: dict):
    headers = {"X-Agent-Token": token, "Content-Type": "application/json"}
    payload = {"event_type": event_type, "timestamp": time.time(), "data": data}
    try:
        r = requests.post(f"{server_url}/api/event", headers=headers, json=payload, timeout=5)
        print(f"[+] Event '{event_type}' sent to bot, response: {r.status_code}")
    except Exception as e:
        print(f"[!] Failed to send event {event_type}: {e}")

def clean_console_line(raw_line: str) -> str:
    """Removes ANSI terminal color escapes and Minecraft section sign codes."""
    line = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", raw_line)
    line = re.sub(r"\033\[[0-9;]*[a-zA-Z]", "", line)
    line = re.sub(r"§[0-9a-fk-or]", "", line)
    return line.strip()

def log_tailer_thread(server_url: str, token: str, configured_path: str):
    global ACTIVE_LOG_PATH, RECENT_LOGS
    print("[*] Log Tailer thread started")

    # Canonical Single Triggers
    JOIN_REGEX = re.compile(r"([A-Za-z0-9_]{2,16})\s+(?:joined the game|присоединился к игре|зашел в игру|зашел на сервер)", re.IGNORECASE)
    LEAVE_REGEX = re.compile(r"([A-Za-z0-9_]{2,16})\s+(?:left the game|покинул игру|вышел из игры)", re.IGNORECASE)
    CMD_REGEX = re.compile(r"([A-Za-z0-9_]{2,16})\s+issued server command:\s*(/\S.*)", re.IGNORECASE)
    CHAT_REGEX = re.compile(r"<([A-Za-z0-9_]{2,16})>\s+(.+)")

    while True:
        log_path = configured_path or find_minecraft_log()
        if not log_path or not os.path.exists(log_path):
            time.sleep(3)
            continue

        ACTIVE_LOG_PATH = log_path
        print(f"[+] Tailer opened log file: {log_path}")

        try:
            with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
                f.seek(0, os.SEEK_END)
                last_size = os.stat(log_path).st_size

                while True:
                    line = f.readline()
                    if not line:
                        f.seek(f.tell())
                        time.sleep(0.2)

                        try:
                            cur_stat = os.stat(log_path)
                            if cur_stat.st_size < last_size:
                                print("[*] Log file rotated or truncated. Reopening...")
                                break
                            last_size = cur_stat.st_size
                        except Exception:
                            pass
                        continue

                    clean_line = clean_console_line(line)
                    if not clean_line:
                        continue

                    with LOGS_LOCK:
                        RECENT_LOGS.append(clean_line)
                        if len(RECENT_LOGS) > 50:
                            RECENT_LOGS.pop(0)

                    # 1. Canonical Join Check (Only triggered once per actual join)
                    m_join = JOIN_REGEX.search(clean_line)
                    if m_join:
                        player = m_join.group(1)
                        print(f"[🔔] PLAYER JOIN: {player}")
                        send_event(server_url, token, "player_join", {"player": player, "line": clean_line})
                        continue

                    # 2. Canonical Leave Check (Only triggered once per actual leave)
                    m_leave = LEAVE_REGEX.search(clean_line)
                    if m_leave:
                        player = m_leave.group(1)
                        print(f"[👋] PLAYER LEAVE: {player}")
                        send_event(server_url, token, "player_leave", {"player": player, "line": clean_line})
                        continue

                    # 3. Command Execution Check
                    m_cmd = CMD_REGEX.search(clean_line)
                    if m_cmd:
                        player = m_cmd.group(1)
                        raw_cmd = m_cmd.group(2).strip()
                        cmd_clean = raw_cmd
                        # Mask sensitive auth passwords
                        if any(raw_cmd.lower().startswith(p) for p in ["/login", "/register", "/l ", "/reg ", "/changepassword", "/cp "]):
                            parts = raw_cmd.split(" ", 1)
                            cmd_clean = f"{parts[0]} ***"

                        print(f"[⚡] PLAYER CMD: {player} -> {cmd_clean}")
                        send_event(server_url, token, "player_command", {"player": player, "command": cmd_clean})
                        continue

                    # 4. Public Chat Check
                    m_chat = CHAT_REGEX.search(clean_line)
                    if m_chat:
                        player = m_chat.group(1)
                        chat_msg = m_chat.group(2).strip()
                        print(f"[💬] PLAYER CHAT: {player} -> {chat_msg}")
                        send_event(server_url, token, "player_chat", {"player": player, "message": chat_msg})
                        continue

                    # 5. Server Stop & Crash
                    if "stopping server" in clean_line.lower() or "stopping singleplayer" in clean_line.lower():
                        print(f"[🛑] SERVER STOP: {clean_line}")
                        send_event(server_url, token, "server_stop", {"line": clean_line})

                    if "crash report" in clean_line.lower() or "this crash report has been saved to" in clean_line.lower():
                        print(f"[💥] SERVER CRASH: {clean_line}")
                        send_event(server_url, token, "server_crash", {"line": clean_line})

        except Exception as e:
            print(f"[!] Log tailer error: {e}. Retrying in 2 seconds...")
            time.sleep(2)

def main():
    print("[*] Starting Minecraft Host Agent on Ubuntu Server 24.04...")
    config = load_config()
    server_url = config.get("server_url", "http://YOUR_SERVER_IP:8089").rstrip("/")
    token = config.get("agent_token", "")
    headers = {"X-Agent-Token": token, "Content-Type": "application/json"}

    configured_log = config.get("log_path", "")

    # Start Log Tailer in a dedicated daemon thread
    t = threading.Thread(target=log_tailer_thread, args=(server_url, token, configured_log), daemon=True)
    t.start()

    last_heartbeat = 0
    last_log_push = 0

    while True:
        now = time.time()

        # Heartbeat (every 15s)
        if now - last_heartbeat >= config.get("heartbeat_interval", 15):
            last_heartbeat = now
            sys_metrics = get_system_metrics()
            mc_proc = find_minecraft_process()

            payload = dict(sys_metrics)
            payload.update(mc_proc)
            payload["log_path"] = ACTIVE_LOG_PATH

            try:
                r = requests.post(f"{server_url}/api/heartbeat", headers=headers, json=payload, timeout=6)
                if r.status_code == 200:
                    print(f"[+] Heartbeat OK (MC: {'ON' if payload['java_running'] else 'OFF'}, Log: {ACTIVE_LOG_PATH})")
            except Exception as e:
                print(f"[-] Heartbeat send failed: {e}")

        # Push recent logs buffer (every 15s)
        if now - last_log_push >= 15:
            last_log_push = now
            with LOGS_LOCK:
                to_send = list(RECENT_LOGS)
            if to_send:
                try:
                    requests.post(f"{server_url}/api/logs", headers=headers, json={"logs": to_send[-30:]}, timeout=5)
                except Exception:
                    pass

        time.sleep(1)

if __name__ == "__main__":
    main()
