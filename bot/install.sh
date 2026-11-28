#!/usr/bin/env bash
# ==============================================================================
# Installer for Minecraft Host Agent (Ubuntu Server 24.04)
# ==============================================================================
set -e

SERVER_URL="http://YOUR_SERVER_IP:8089"
AGENT_TOKEN="YOUR_AGENT_TOKEN"
INSTALL_DIR="/opt/mc-agent"

echo "=========================================================="
echo " 🚀 Установка / Обновление Minecraft Host Agent (Ubuntu 24)"
echo "=========================================================="

if [ "$(id -u)" -ne 0 ]; then
    echo "❌ Ошибка: Запусти скрипт с правами root (sudo bash install.sh)"
    exit 1
fi

echo "[1/5] Остановка старой службы (если работает)..."
systemctl stop mc-agent 2>/dev/null || true

echo "[2/5] Подготовка каталога $INSTALL_DIR..."
mkdir -p "$INSTALL_DIR"
cd "$INSTALL_DIR"

echo "[3/5] Загрузка свежей версии агента..."
curl -sSL "$SERVER_URL/agent.py" -o "$INSTALL_DIR/mc_agent.py"
chmod +x "$INSTALL_DIR/mc_agent.py"

echo "[4/5] Проверка виртуального окружения Python..."
if [ ! -d "$INSTALL_DIR/venv" ]; then
    apt-get update -qq
    apt-get install -y -qq python3 python3-venv python3-pip curl
    python3 -m venv "$INSTALL_DIR/venv"
fi
"$INSTALL_DIR/venv/bin/pip" install --quiet --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install --quiet psutil requests

# Preserve existing config if present, or create default
if [ ! -f "$INSTALL_DIR/agent_config.json" ]; then
cat <<EOF > "$INSTALL_DIR/agent_config.json"
{
  "server_url": "$SERVER_URL",
  "agent_token": "$AGENT_TOKEN",
  "log_path": "",
  "heartbeat_interval": 15
}
EOF
fi

echo "[5/5] Запуск системной службы mc-agent..."
cat <<EOF > /etc/systemd/system/mc-agent.service
[Unit]
Description=Minecraft Host Monitor Agent
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$INSTALL_DIR
ExecStart=$INSTALL_DIR/venv/bin/python3 $INSTALL_DIR/mc_agent.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now mc-agent

echo ""
echo "=========================================================="
echo " ✅ Агент успешно обновлен и запущен!"
echo " 📊 Статус: sudo systemctl status mc-agent"
echo " 📜 Логи: sudo journalctl -u mc-agent -f"
echo "=========================================================="
