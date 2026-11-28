#!/usr/bin/env bash
# ==============================================================================
# Quick Setup for Telegram Server Monitor Bot (VPS)
# ==============================================================================
set -e

INSTALL_DIR="/opt/tg_monitor_bot"

echo "=========================================================="
echo " 🤖 Установка Telegram Server Monitor Bot на VPS"
echo "=========================================================="

if [ "$(id -u)" -ne 0 ]; then
    echo "❌ Запустите скрипт с правами root: sudo bash quick-setup.sh"
    exit 1
fi

echo "[1/4] Установка пакетов Python..."
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip curl

mkdir -p "$INSTALL_DIR"
cp -r bot/* "$INSTALL_DIR/" 2>/dev/null || cp -r * "$INSTALL_DIR/" 2>/dev/null || true

echo "[2/4] Создание виртуального окружения..."
python3 -m venv "$INSTALL_DIR/venv"
"$INSTALL_DIR/venv/bin/pip" install --quiet --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install --quiet -r "$INSTALL_DIR/requirements.txt"

echo "[3/4] Настройка конфигурации..."
if [ ! -f "$INSTALL_DIR/config.json" ]; then
    read -p "Введите Telegram Bot Token (из @BotFather): " BOT_TOKEN
    read -p "Введите ваш Telegram User ID (из @userinfobot): " ADMIN_ID
    AGENT_TOKEN=$(openssl rand -hex 16 2>/dev/null || echo "secret_agent_token_$(date +%s)")

    cat <<EOF > "$INSTALL_DIR/config.json"
{
  "bot_token": "$BOT_TOKEN",
  "admin_id": $ADMIN_ID,
  "agent_token": "$AGENT_TOKEN",
  "agent_port": 8089,
  "mc_v4_host": "127.0.0.1",
  "mc_v6_host": "",
  "mc_port": 25565,
  "check_interval_seconds": 30
}
EOF
    echo "✅ Файл config.json создан!"
else
    echo "ℹ️ Существующий config.json сохранен."
fi

echo "[4/4] Настройка службы systemd..."
cp systemd/tg-monitor.service /etc/systemd/system/ 2>/dev/null || true
systemctl daemon-reload
systemctl enable --now tg-monitor

echo ""
echo "=========================================================="
echo " 🎉 Бот успешно установлен и запущен!"
echo " 📊 Проверить статус: sudo systemctl status tg-monitor"
echo " 📜 Просмотр логов: sudo journalctl -u tg-monitor -f"
echo "=========================================================="
