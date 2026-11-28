import asyncio
import json
import os
import time
import psutil
import sqlite3
import subprocess
from mcstatus import JavaServer

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CONFIG = json.load(f)

HISTORY_FILE = os.path.join(os.path.dirname(__file__), "players_history.json")

# In-memory storage for remote Minecraft Host metrics
HOST_METRICS = {
    "online": False,
    "last_seen": 0,
    "hostname": "Unknown",
    "os_name": "Ubuntu 24.04",
    "cpu_pct": 0.0,
    "load_avg": [0.0, 0.0, 0.0],
    "ram_used_gb": 0.0,
    "ram_total_gb": 0.0,
    "ram_pct": 0.0,
    "disk_used_gb": 0.0,
    "disk_total_gb": 0.0,
    "disk_pct": 0.0,
    "uptime_str": "0м",
    "java_running": False,
    "java_pid": None,
    "java_ram_mb": 0.0,
    "java_cpu_pct": 0.0,
    "java_cmd": "",
    "log_path": "",
    "rcon_online": False,
    "tps_str": "N/A"
}

HOST_LOGS_BUFFER = []
PLAYERS_HISTORY = {}

def load_players_history():
    global PLAYERS_HISTORY
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                PLAYERS_HISTORY = json.load(f)
        except Exception:
            PLAYERS_HISTORY = {}
    else:
        PLAYERS_HISTORY = {}

def save_players_history():
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(PLAYERS_HISTORY, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Error saving players history: {e}")

# Initial load
load_players_history()

def record_player_action(player: str, action_type: str, text: str):
    global PLAYERS_HISTORY
    now_str = time.strftime("%d.%m.%Y %H:%M:%S")
    time_short = time.strftime("%H:%M:%S")

    if player not in PLAYERS_HISTORY:
        PLAYERS_HISTORY[player] = {
            "first_seen": now_str,
            "last_seen": now_str,
            "online": False,
            "actions": []
        }

    p = PLAYERS_HISTORY[player]
    p["last_seen"] = now_str
    if action_type == "join":
        p["online"] = True
    elif action_type == "leave":
        p["online"] = False

    p["actions"].append({
        "time": time_short,
        "date": time.strftime("%d.%m"),
        "type": action_type,
        "text": text
    })

    # Limit to last 60 actions per player
    if len(p["actions"]) > 60:
        p["actions"] = p["actions"][-60:]

    save_players_history()

def get_players_summary() -> list:
    res = []
    for name, data in PLAYERS_HISTORY.items():
        res.append({
            "name": name,
            "online": data.get("online", False),
            "actions_count": len(data.get("actions", [])),
            "last_seen": data.get("last_seen", "")
        })
    # Sort: online first, then by actions count
    res.sort(key=lambda x: (not x["online"], -x["actions_count"]))
    return res

def get_player_dossier(player: str) -> dict:
    if player in PLAYERS_HISTORY:
        return PLAYERS_HISTORY[player]
    return None

def get_global_timeline(limit=30) -> list:
    all_events = []
    for name, data in PLAYERS_HISTORY.items():
        for act in data.get("actions", []):
            all_events.append({
                "player": name,
                "time": act.get("time", ""),
                "date": act.get("date", ""),
                "type": act.get("type", ""),
                "text": act.get("text", "")
            })
    # Return last 'limit' events
    return all_events[-limit:]

def clear_players_history():
    global PLAYERS_HISTORY
    PLAYERS_HISTORY = {}
    save_players_history()

def delete_player_history(player_name: str) -> bool:
    global PLAYERS_HISTORY
    if player_name in PLAYERS_HISTORY:
        del PLAYERS_HISTORY[player_name]
        save_players_history()
        return True
    return False

def update_host_metrics(payload: dict):
    global HOST_METRICS
    now = time.time()
    HOST_METRICS["online"] = True
    HOST_METRICS["last_seen"] = now
    HOST_METRICS["hostname"] = payload.get("hostname", HOST_METRICS["hostname"])
    HOST_METRICS["os_name"] = payload.get("os_name", HOST_METRICS["os_name"])
    HOST_METRICS["cpu_pct"] = payload.get("cpu_pct", 0.0)
    HOST_METRICS["load_avg"] = payload.get("load_avg", [0.0, 0.0, 0.0])
    HOST_METRICS["ram_used_gb"] = payload.get("ram_used_gb", 0.0)
    HOST_METRICS["ram_total_gb"] = payload.get("ram_total_gb", 0.0)
    HOST_METRICS["ram_pct"] = payload.get("ram_pct", 0.0)
    HOST_METRICS["disk_used_gb"] = payload.get("disk_used_gb", 0.0)
    HOST_METRICS["disk_total_gb"] = payload.get("disk_total_gb", 0.0)
    HOST_METRICS["disk_pct"] = payload.get("disk_pct", 0.0)
    HOST_METRICS["uptime_str"] = payload.get("uptime_str", "")
    HOST_METRICS["java_running"] = payload.get("java_running", False)
    HOST_METRICS["java_pid"] = payload.get("java_pid")
    HOST_METRICS["java_ram_mb"] = payload.get("java_ram_mb", 0.0)
    HOST_METRICS["java_cpu_pct"] = payload.get("java_cpu_pct", 0.0)
    HOST_METRICS["java_cmd"] = payload.get("java_cmd", "")
    HOST_METRICS["log_path"] = payload.get("log_path", HOST_METRICS["log_path"])
    HOST_METRICS["rcon_online"] = payload.get("rcon_online", False)
    HOST_METRICS["tps_str"] = payload.get("tps_str", "N/A")

def update_host_logs(logs_list: list):
    global HOST_LOGS_BUFFER
    if isinstance(logs_list, list):
        HOST_LOGS_BUFFER = logs_list[-40:]

def get_host_metrics() -> dict:
    now = time.time()
    is_live = (now - HOST_METRICS["last_seen"]) < 50 if HOST_METRICS["last_seen"] > 0 else False
    metrics = dict(HOST_METRICS)
    metrics["online"] = is_live
    return metrics

def get_host_logs() -> list:
    return list(HOST_LOGS_BUFFER)

def get_minecraft_status() -> dict:
    v4_host = CONFIG.get("mc_v4_host", "mc.example.com")
    v6_host = CONFIG.get("mc_v6_host", "v6.mc.example.com")
    port = CONFIG.get("mc_port", 25565)

    res = {
        "online": False,
        "v4_online": False,
        "v4_latency": None,
        "v4_error": None,
        "v4_addr": f"{v4_host}:{port}",
        "v6_online": False,
        "v6_latency": None,
        "v6_error": None,
        "v6_addr": f"{v6_host}:{port}",
        "version": None,
        "players_online": 0,
        "players_max": 0,
        "players_sample": [],
        "motd": ""
    }

    try:
        s_v4 = JavaServer(v4_host, port, timeout=3.0)
        status_v4 = s_v4.status()
        res["v4_online"] = True
        res["v4_latency"] = round(status_v4.latency, 1)
        res["version"] = status_v4.version.name
        res["players_online"] = status_v4.players.online
        res["players_max"] = status_v4.players.max
        if status_v4.players.sample:
            res["players_sample"] = [p.name for p in status_v4.players.sample]
        res["motd"] = status_v4.description if isinstance(status_v4.description, str) else getattr(status_v4.description, "text", str(status_v4.description))
    except Exception as e:
        res["v4_error"] = str(e)

    try:
        s_v6 = JavaServer(v6_host, port, timeout=3.0)
        status_v6 = s_v6.status()
        res["v6_online"] = True
        res["v6_latency"] = round(status_v6.latency, 1)
        if not res["version"]:
            res["version"] = status_v6.version.name
            res["players_online"] = status_v6.players.online
            res["players_max"] = status_v6.players.max
            if status_v6.players.sample:
                res["players_sample"] = [p.name for p in status_v6.players.sample]
            res["motd"] = status_v6.description if isinstance(status_v6.description, str) else getattr(status_v6.description, "text", str(status_v6.description))
    except Exception as e:
        res["v6_error"] = str(e)

    res["online"] = res["v4_online"] or res["v6_online"]
    return res

def get_frp_status() -> dict:
    frp_info = {
        "service_active": False,
        "port_listening": False,
        "client_connected": False,
        "client_ip": None,
        "last_log": ""
    }

    try:
        out = subprocess.check_output(["systemctl", "is-active", "frps"], stderr=subprocess.STDOUT, text=True).strip()
        frp_info["service_active"] = (out == "active")
    except Exception:
        frp_info["service_active"] = False

    try:
        out = subprocess.check_output(["ss", "-tulpn"], text=True)
        for line in out.splitlines():
            if ":25565" in line:
                frp_info["port_listening"] = True
                break
    except Exception:
        pass

    try:
        logs = subprocess.check_output(["journalctl", "-u", "frps", "-n", "30", "--no-pager"], text=True)
        lines = logs.strip().splitlines()
        for l in reversed(lines):
            if "client login" in l or "proxy [minecraft]" in l or "run new proxy" in l:
                frp_info["client_connected"] = True
                frp_info["last_log"] = l
                break
    except Exception:
        pass

    return frp_info

def get_vpn_services() -> dict:
    services = ["x-ui", "nginx", "vpn-portal", "hysteria-server", "awg-quick@awg0"]
    res = {}
    for svc in services:
        try:
            out = subprocess.check_output(["systemctl", "is-active", svc], stderr=subprocess.STDOUT, text=True).strip()
            res[svc] = (out == "active")
        except Exception:
            res[svc] = False
    return res

def get_vpn_clients_traffic() -> list:
    db_path = "/etc/x-ui/x-ui.db"
    if not os.path.exists(db_path):
        return []

    clients = []
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT id, email, up, down, total, expiry_time, enable FROM client_traffics")
        rows = cursor.fetchall()

        for r in rows:
            cid, email, up, down, total, exp, enable = r
            used_bytes = (up or 0) + (down or 0)
            used_gb = round(used_bytes / (1024**3), 2)
            total_gb = round(total / (1024**3), 2) if total and total > 0 else 0

            clients.append({
                "email": email or f"client_{cid}",
                "used_gb": used_gb,
                "total_gb": total_gb,
                "enabled": bool(enable),
                "is_online": False
            })
        conn.close()
    except Exception:
        pass

    return clients

def get_system_stats() -> dict:
    cpu_percent = psutil.cpu_percent(interval=0.5)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    boot_time = psutil.boot_time()
    uptime_seconds = int(time.time() - boot_time)

    days, rem = divmod(uptime_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)

    uptime_str = f"{days}д {hours}ч {minutes}м" if days else f"{hours}ч {minutes}м"

    return {
        "cpu_percent": cpu_percent,
        "ram_total_gb": round(mem.total / (1024**3), 2),
        "ram_used_gb": round(mem.used / (1024**3), 2),
        "ram_percent": mem.percent,
        "disk_total_gb": round(disk.total / (1024**3), 1),
        "disk_free_gb": round(disk.free / (1024**3), 1),
        "disk_percent": disk.percent,
        "uptime": uptime_str
    }

def restart_service(service_name: str) -> tuple[bool, str]:
    allowed = ["frps", "x-ui", "vpn-portal", "hysteria-server", "tg-monitor"]
    if service_name not in allowed:
        return False, "Недопустимая служба"
    try:
        subprocess.check_call(["systemctl", "restart", service_name])
        return True, f"Служба {service_name} успешно перезапущена."
    except Exception as e:
        return False, f"Ошибка перезапуска {service_name}: {e}"
