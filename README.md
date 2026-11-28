# 🤖 TG Minecraft & Server Monitor

Многофункциональный Telegram-бот для комплексного мониторинга сервера Minecraft, FRP туннелей, VPN служб (X-UI, Hysteria 2, AmneziaWG) и системных ресурсов хоста.

---

## ✨ Основные возможности

- 🎮 **Мониторинг Minecraft**:
  - Dual-Stack пинг (раздельно IPv4 через FRP и прямой IPv6).
  - Задержка (latency в ms), версия ядра, MOTD, текущий онлайн игроков.
- 👥 **Досье игроков и лог действий**:
  - Мгновенные уведомления о входе и выходе игроков в реальном времени.
  - Перехват выполненных команд игроков с автоматическим скрытием паролей (`/login`, `/register`).
  - Личная карточка каждого игрока с хронологией действий.
  - Общая лента активности всех игроков.
- 🖥️ **Мониторинг удаленного хоста (Linux)**:
  - Нагрузка на процессор (CPU %), использование ОЗУ (RAM) и диска (SSD).
  - Контроль Java-процесса Minecraft и просмотр последних строк консоли прямо в Telegram.
- 🔗 **FRP туннели и порты**:
  - Контроль состояния службы `frps` и открытого порта 25565.
- 🛡️ **VPN службы и трафик**:
  - Статусы служб X-UI, Hysteria 2, AmneziaWG, Nginx.
  - Статистика переданного трафика пользователей.
- 📱 **Удобный интерфейс**:
  - Постоянная клавиатура (не сворачивается).
  - Официальное меню команд Telegram (`/menu`, `/status`, `/players`, `/mc`, `/host`, `/vpn`, `/restart`).

---

## 🚀 Быстрый старт на VPS (за 2 минуты)

### 1. Получите токен бота и свой ID
- Создайте бота в [@BotFather](https://t.me/BotFather) и скопируйте токен.
- Узнайте свой числовой ID в [@userinfobot](https://t.me/userinfobot).

### 2. Установка бота на VPS
Клонируйте репозиторий и запустите установщик:

```bash
git clone https://github.com/piston1pistols/tg-minecraft-monitor.git
cd tg-minecraft-monitor
sudo bash quick-setup.sh
```

Скрипт запросит токен и ID, создаст виртуальное окружение и настроит автозапуск через `systemd`.

---

## 🎮 Подключение сервера Minecraft

На машине, где запущен сервер Minecraft (Ubuntu/Debian), выполните одну команду:

```bash
curl -sSL http://IP_ВАШЕГО_VPS:8089/install.sh | sudo bash
```

Агент автоматически обнаружит `latest.log`, процесс Java и начнет передавать метрики и события в ваш Telegram-бот.

---

## ⚙️ Структура конфигурации (`config.json`)

```json
{
  "bot_token": "ТОКЕН_БОТА_ИЗ_BOTFATHER",
  "admin_id": 123456789,
  "agent_token": "секретный_токен_для_агента",
  "agent_port": 8089,
  "mc_v4_host": "mc.example.com",
  "mc_v6_host": "v6.mc.example.com",
  "mc_port": 25565,
  "check_interval_seconds": 30
}
```

---

## 🛠️ Управление службами

- **Статус бота**: `sudo systemctl status tg-monitor`
- **Логи бота**: `sudo journalctl -u tg-monitor -f`
- **Перезапуск**: `sudo systemctl restart tg-monitor`
- **Статус агента на MC сервере**: `sudo systemctl status mc-agent`
