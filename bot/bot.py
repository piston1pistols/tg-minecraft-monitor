import asyncio
import json
import logging
import os
import sys
from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
import aiohttp.web

from monitor import (
    get_minecraft_status,
    get_frp_status,
    get_vpn_services,
    get_vpn_clients_traffic,
    get_system_stats,
    restart_service,
    update_host_metrics,
    update_host_logs,
    get_host_metrics,
    get_host_logs,
    record_player_action,
    get_players_summary,
    get_player_dossier,
    get_global_timeline,
    clear_players_history,
    delete_player_history
)

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("tg_monitor_bot")

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CONFIG = json.load(f)

BOT_TOKEN = CONFIG["bot_token"]
ADMIN_ID = int(CONFIG["admin_id"])
AGENT_TOKEN = CONFIG.get("agent_token", "c7a8f192-b430-4e58-9611-mcagentsecret2026")
AGENT_PORT = int(CONFIG.get("agent_port", 8089))

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()

# State for tracking changes and alerts
STATE = {
    "mc_online": None,
    "mc_v4_online": None,
    "mc_v6_online": None,
    "frp_active": None,
    "vpn_services": {},
    "host_online": None,
    "host_java_running": None
}

# ----------------- Keyboard Builders -----------------
def get_main_reply_keyboard():
    kb = [
        [KeyboardButton(text="📊 Общий статус"), KeyboardButton(text="🎮 Minecraft")],
        [KeyboardButton(text="👥 Игроки и действия"), KeyboardButton(text="🖥️ Хост-сервер (Ubuntu)")],
        [KeyboardButton(text="🔗 FRP туннели"), KeyboardButton(text="🛡️ VPN & Трафик")],
        [KeyboardButton(text="💻 Oracle VPS"), KeyboardButton(text="🔄 Перезапуск")]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True, is_persistent=True)

def get_refresh_keyboard(callback_data: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Обновить", callback_data=callback_data)]
    ])

def get_restart_keyboard():
    services = [
        ("FRP Server", "restart_svc:frps"),
        ("X-UI Панель", "restart_svc:x-ui"),
        ("VPN Portal", "restart_svc:vpn-portal"),
        ("Hysteria 2", "restart_svc:hysteria-server")
    ]
    kb = [[InlineKeyboardButton(text=name, callback_data=cb)] for name, cb in services]
    return InlineKeyboardMarkup(inline_keyboard=kb)

# ----------------- Access Filter -----------------
def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID

async def setup_bot_commands(bot_instance: Bot):
    commands = [
        BotCommand(command="menu", description="📱 Главное меню с кнопками"),
        BotCommand(command="status", description="📊 Сводный дашборд"),
        BotCommand(command="players", description="👥 Игроки и действия"),
        BotCommand(command="mc", description="🎮 Minecraft сервер"),
        BotCommand(command="host", description="🖥️ Удаленный хост (Ubuntu)"),
        BotCommand(command="frp", description="🔗 FRP туннели"),
        BotCommand(command="vpn", description="🛡️ VPN службы и трафик"),
        BotCommand(command="system", description="💻 Oracle VPS"),
        BotCommand(command="restart", description="🔄 Перезапуск служб")
    ]
    try:
        await bot_instance.set_my_commands(commands)
        logger.info("Bot commands menu registered successfully")
    except Exception as e:
        logger.warning(f"Failed to set bot commands: {e}")

# ----------------- Handlers -----------------
@router.message(CommandStart())
@router.message(Command("menu"))
@router.message(F.text == "📱 Меню")
async def cmd_start(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ Доступ запрещен. Бот только для администратора.")
        return
    text = (
        "👋 <b>Главное меню панели управления</b>\n\n"
        "Система мониторинга сервера запущена и работает штатно.\n"
        "Я отслеживаю:\n"
        "• <b>Minecraft Server</b> (Dual-Stack IPv4 / IPv6, пинг, MOTD, онлайн)\n"
        "• <b>👥 Игроки и действия</b> (персональные досье, входы/выходы, выполненные команды)\n"
        "• <b>🖥️ Удаленный Хост Ubuntu 24</b> (CPU, RAM, Java-процесс, логи)\n"
        "• <b>🔗 FRP туннели</b> (статус обратного прокси порта 25565)\n"
        "• <b>🛡️ VPN службы</b> (X-UI, Nginx, Hysteria 2, AmneziaWG)\n"
        "• <b>📊 Трафик пользователей</b>\n"
        "• <b>💻 Oracle Cloud VPS</b> (CPU, RAM, SSD, аптайм)\n\n"
        "Кнопки панели управления закреплены внизу экрана 👇"
    )
    await message.answer(text, parse_mode=ParseMode.HTML, reply_markup=get_main_reply_keyboard())

@router.message(Command("status"))
@router.message(F.text == "📊 Общий статус")
@router.callback_query(F.data == "view_status")
async def cmd_status(event: Message | CallbackQuery):
    user_id = event.from_user.id
    if not is_admin(user_id):
        return

    mc = get_minecraft_status()
    frp = get_frp_status()
    vpn = get_vpn_services()
    sys_stats = get_system_stats()
    host = get_host_metrics()

    mc_icon = "🟢" if mc["online"] else "🔴"
    frp_icon = "🟢" if (frp["service_active"] and frp["port_listening"]) else "🔴"
    host_icon = "🟢" if host["online"] else "🔴"

    vpn_active_cnt = sum(1 for v in vpn.values() if v)
    vpn_icon = "🟢" if vpn_active_cnt == len(vpn) else ("🟡" if vpn_active_cnt > 0 else "🔴")

    text = (
        "<b>📊 СВОДНЫЙ ДАШБОРД СЕРВЕРА</b>\n"
        "────────────────────────\n\n"
        f"<b>🎮 Minecraft:</b> {mc_icon} {'Онлайн' if mc['online'] else 'Оффлайн'}\n"
        f"  • IPv4 (FRP): {'🟢 ' + str(mc['v4_latency']) + ' ms' if mc['v4_online'] else '🔴 Оффлайн'}\n"
        f"  • IPv6 (Direct): {'🟢 ' + str(mc['v6_latency']) + ' ms' if mc['v6_online'] else '🔴 Оффлайн'}\n"
        f"  • Игроки: <b>{mc['players_online']} / {mc['players_max']}</b>\n"
        f"  • Версия: <code>{mc['version'] or 'N/A'}</code>\n\n"
        f"<b>🖥️ Удаленный Хост (Ubuntu 24):</b> {host_icon} {'На связи' if host['online'] else 'Не подключен'}\n"
        f"  • CPU: <code>{host['cpu_pct']}%</code> | RAM: <code>{host['ram_pct']}%</code>\n"
        f"  • Java Майн: {'🟢 Работает' if host['java_running'] else '🔴 Остановлен'}\n\n"
        f"<b>🔗 FRP туннель:</b> {frp_icon} {'Активен' if frp['service_active'] else 'Не активен'}\n"
        f"  • Порт 25565: {'Слушается' if frp['port_listening'] else 'Закрыт'}\n\n"
        f"<b>🛡️ VPN службы:</b> {vpn_icon} {vpn_active_cnt}/{len(vpn)} активны\n\n"
        f"<b>💻 Oracle VPS:</b>\n"
        f"  • CPU: <code>{sys_stats['cpu_percent']}%</code> | RAM: <code>{sys_stats['ram_percent']}%</code>\n"
        f"  • Диск: <code>{sys_stats['disk_free_gb']} GB</code> свободно\n"
        f"  • Аптайм: <code>{sys_stats['uptime']}</code>\n"
    )

    kb = get_refresh_keyboard("view_status")
    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except TelegramBadRequest:
            pass
        await event.answer("Данные обновлены")
    else:
        await event.answer(text, parse_mode=ParseMode.HTML, reply_markup=kb)

# ----------------- Players Dossier & Timeline Handlers -----------------
@router.message(Command("players"))
@router.message(F.text == "👥 Игроки и действия")
@router.callback_query(F.data == "view_players")
async def cmd_players_list(event: Message | CallbackQuery):
    user_id = event.from_user.id
    if not is_admin(user_id):
        return

    players = get_players_summary()
    if not players:
        text = (
            "<b>👥 ИГРОКИ И ДЕЙСТВИЯ</b>\n"
            "────────────────────────\n\n"
            "<i>Пока нет зафиксированных игроков. Как только игрок зайдет на сервер или выполнит команду, он появится здесь автоматически.</i>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Обновить", callback_data="view_players")]
        ])
    else:
        text = (
            "<b>👥 СПИСОК ЗАМЕЧЕННЫХ ИГРОКОВ</b>\n"
            "────────────────────────\n"
            "Нажми на игрока, чтобы открыть его личное досье и хронологию действий:\n"
        )
        buttons = []
        for p in players:
            dot = "🟢" if p["online"] else "⚪"
            btn_text = f"{dot} {p['name']} ({p['actions_count']} действ.)"
            buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"player:{p['name']}")])

        buttons.append([
            InlineKeyboardButton(text="📜 Общая лента", callback_data="view_timeline"),
            InlineKeyboardButton(text="🔄 Обновить", callback_data="view_players")
        ])
        buttons.append([
            InlineKeyboardButton(text="🗑️ Очистить список игроков", callback_data="confirm_clear_players")
        ])
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)

    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except TelegramBadRequest:
            pass
        await event.answer("Список игроков обновлен")
    else:
        await event.answer(text, parse_mode=ParseMode.HTML, reply_markup=kb)

@router.callback_query(F.data == "confirm_clear_players")
async def handle_confirm_clear(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    text = (
        "<b>⚠️ ПОДТВЕРЖДЕНИЕ ОЧИСТКИ</b>\n"
        "────────────────────────\n\n"
        "Вы действительно хотите <b>полностью удалить</b> всех игроков из базы и очистить всю историю действий?\n\n"
        "Это действие необратимо."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Да, очистить всё", callback_data="do_clear_players")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="view_players")]
    ])
    try:
        await call.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except TelegramBadRequest:
        pass
    await call.answer()

@router.callback_query(F.data == "do_clear_players")
async def handle_do_clear(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    clear_players_history()
    await call.answer("✅ Вся история игроков успешно очищена!", show_alert=True)
    await cmd_players_list(call)

@router.callback_query(F.data.startswith("player:"))
async def handle_player_dossier(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return

    player_name = call.data.split(":", 1)[1]
    dossier = get_player_dossier(player_name)
    if not dossier:
        await call.answer("Игрок не найден в базе данных", show_alert=True)
        return

    status_str = "🟢 В сети (Онлайн)" if dossier.get("online") else "⚪ Оффлайн"
    actions = dossier.get("actions", [])

    lines = []
    for a in actions[-25:]:  # show up to last 25 actions
        t = a.get("time", "")
        atype = a.get("type", "")
        txt = a.get("text", "")
        if atype == "join":
            lines.append(f"<code>[{t}]</code> 🔔 {txt}")
        elif atype == "leave":
            lines.append(f"<code>[{t}]</code> 👋 {txt}")
        elif atype == "cmd":
            lines.append(f"<code>[{t}]</code> ⚡ <code>{txt}</code>")
        elif atype == "chat":
            lines.append(f"<code>[{t}]</code> 💬 \"{txt}\"")
        else:
            lines.append(f"<code>[{t}]</code> • {txt}")

    history_text = "\n".join(lines) if lines else "<i>Действий пока не зафиксировано</i>"

    text = (
        f"<b>👤 ДОСЬЕ ИГРОКА: <code>{player_name}</code></b>\n"
        f"────────────────────────\n"
        f"<b>Текущий статус:</b> {status_str}\n"
        f"<b>Первый визит:</b> <code>{dossier.get('first_seen', 'N/A')}</code>\n"
        f"<b>Последняя активность:</b> <code>{dossier.get('last_seen', 'N/A')}</code>\n\n"
        f"<b>📋 Хронология действий (последние 25):</b>\n"
        f"{history_text}"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Обновить", callback_data=f"player:{player_name}")],
        [InlineKeyboardButton(text="🗑️ Удалить игрока из базы", callback_data=f"del_player:{player_name}")],
        [InlineKeyboardButton(text="🔙 Назад к списку игроков", callback_data="view_players")]
    ])

    try:
        await call.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except TelegramBadRequest:
        pass
    await call.answer()

@router.callback_query(F.data.startswith("del_player:"))
async def handle_del_single_player(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    player_name = call.data.split(":", 1)[1]
    ok = delete_player_history(player_name)
    if ok:
        await call.answer(f"Игрок {player_name} удален из базы!", show_alert=True)
    else:
        await call.answer("Игрок не найден", show_alert=True)
    await cmd_players_list(call)

@router.callback_query(F.data == "view_timeline")
async def handle_timeline(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return

    timeline = get_global_timeline(limit=30)
    if not timeline:
        text = (
            "<b>📜 ОБЩАЯ ЛЕНТА ДЕЙСТВИЙ</b>\n"
            "────────────────────────\n\n"
            "<i>Лента событий пока пуста.</i>"
        )
    else:
        lines = []
        for ev in timeline:
            t = ev.get("time", "")
            p = ev.get("player", "")
            atype = ev.get("type", "")
            txt = ev.get("text", "")
            if atype == "join":
                lines.append(f"<code>[{t}]</code> 🔔 <b>{p}</b> зашел на сервер")
            elif atype == "leave":
                lines.append(f"<code>[{t}]</code> 👋 <b>{p}</b> вышел с сервера")
            elif atype == "cmd":
                lines.append(f"<code>[{t}]</code> ⚡ <b>{p}</b>: <code>{txt}</code>")
            elif atype == "chat":
                lines.append(f"<code>[{t}]</code> 💬 <b>{p}</b>: \"{txt}\"")
            else:
                lines.append(f"<code>[{t}]</code> • <b>{p}</b>: {txt}")

        text = (
            "<b>📜 ОБЩАЯ ЛЕНТА ДЕЙСТВИЙ ИГРОКОВ (последние 30)</b>\n"
            "────────────────────────\n" +
            "\n".join(lines)
        )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Обновить ленту", callback_data="view_timeline")],
        [InlineKeyboardButton(text="🔙 Назад к списку игроков", callback_data="view_players")]
    ])

    try:
        await call.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except TelegramBadRequest:
        pass
    await call.answer()

# ----------------- Host / Minecraft / FRP / VPN Handlers -----------------
@router.message(Command("host"))
@router.message(F.text == "🖥️ Хост-сервер (Ubuntu)")
@router.callback_query(F.data == "view_host")
async def cmd_host(event: Message | CallbackQuery):
    user_id = event.from_user.id
    if not is_admin(user_id):
        return

    host = get_host_metrics()

    if not host["online"]:
        text = (
            "<b>🖥️ УДАЛЕННЫЙ ХОСТ-СЕРВЕР MINECRAFT</b>\n"
            "────────────────────────\n\n"
            "🔴 <b>Статус агента: Оффлайн (нет связи)</b>\n\n"
            "Агент мониторинга на твоем Ubuntu Server 24 еще не подключился или выключен.\n\n"
            "<b>🚀 Как установить агент на Ubuntu Server в 1 команду:</b>\n"
            "Зайди в терминал своего сервера с Майнкрафтом и выполни:\n"
            "<code>curl -sSL http://130.162.249.86:8089/install.sh | sudo bash</code>\n\n"
            "После этого данные о процессоре, ОЗУ и логах появятся здесь автоматически!"
        )
        kb = get_refresh_keyboard("view_host")
    else:
        java_status = f"🟢 Работает (PID: <code>{host['java_pid']}</code>, ОЗУ: <b>{host['java_ram_mb']} MB</b>)" if host["java_running"] else "🔴 Не найден (сервер выключен)"
        load_str = ", ".join(str(x) for x in host["load_avg"])
        log_file_note = host.get("log_path") or "Определяется..."

        text = (
            "<b>🖥️ ХОСТ-СЕРВЕР MINECRAFT (Ubuntu 24.04)</b>\n"
            "────────────────────────\n\n"
            f"<b>Статус связи:</b> 🟢 Онлайн (агент активен)\n"
            f"<b>Хостнейм:</b> <code>{host['hostname']}</code>\n"
            f"<b>Аптайм машины:</b> <code>{host['uptime_str']}</code>\n\n"
            f"<b>⚙️ Процессор (CPU):</b>\n"
            f"  • Нагрузка: <b>{host['cpu_pct']}%</b>\n"
            f"  • Load Average: <code>{load_str}</code>\n\n"
            f"<b>🧠 Оперативная память (RAM):</b>\n"
            f"  • Использовано: <b>{host['ram_used_gb']} / {host['ram_total_gb']} GB ({host['ram_pct']}%)</b>\n\n"
            f"<b>💾 Накопитель (SSD):</b>\n"
            f"  • Занято: <b>{host['disk_used_gb']} / {host['disk_total_gb']} GB ({host['disk_pct']}%)</b>\n\n"
            f"<b>☕ Процесс Minecraft:</b>\n"
            f"  • Состояние: {java_status}\n\n"
            f"<b>📄 Файл логов:</b>\n"
            f"  <code>{log_file_note}</code>\n"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Обновить", callback_data="view_host")],
            [InlineKeyboardButton(text="👥 Игроки и действия", callback_data="view_players")],
            [InlineKeyboardButton(text="📜 Консоль / Логи", callback_data="view_logs")]
        ])

    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except TelegramBadRequest:
            pass
        await event.answer("Данные хоста обновлены")
    else:
        await event.answer(text, parse_mode=ParseMode.HTML, reply_markup=kb)

@router.callback_query(F.data == "view_logs")
async def cmd_logs(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return

    logs = get_host_logs()
    if not logs:
        text = (
            "<b>📜 КОНСОЛЬ / ЛОГИ MINECRAFT</b>\n"
            "────────────────────────\n\n"
            "<i>Логи пока не поступили с агента. Убедись, что агент запущен и файл latest.log существует.</i>"
        )
    else:
        recent_lines = logs[-20:]
        formatted_logs = "\n".join(recent_lines)
        if len(formatted_logs) > 3500:
            formatted_logs = formatted_logs[-3500:]
        text = (
            "<b>📜 ПОСЛЕДНИЕ СТРОКИ КОНСОЛИ MINECRAFT</b>\n"
            "────────────────────────\n"
            f"<pre>{formatted_logs}</pre>"
        )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Обновить логи", callback_data="view_logs")],
        [InlineKeyboardButton(text="🔙 Назад к Хост-серверу", callback_data="view_host")]
    ])
    try:
        await call.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except TelegramBadRequest:
        pass
    await call.answer("Логи обновлены")

@router.message(Command("mc"))
@router.message(F.text == "🎮 Minecraft")
@router.callback_query(F.data == "view_mc")
async def cmd_mc(event: Message | CallbackQuery):
    user_id = event.from_user.id
    if not is_admin(user_id):
        return

    mc = get_minecraft_status()
    host = get_host_metrics()

    icon = "🟢" if mc["online"] else "🔴"
    status_str = "В сети (Онлайн)" if mc["online"] else "Недоступен (Оффлайн)"

    players_text = "Нет игроков онлайн"
    if mc["players_sample"]:
        players_text = ", ".join(f"<code>{p}</code>" for p in mc["players_sample"])
    elif mc["players_online"] > 0:
        players_text = f"Игроков: {mc['players_online']}"

    v4_status = f"🟢 Онлайн ({mc['v4_latency']} ms)" if mc["v4_online"] else f"🔴 Оффлайн ({mc['v4_error'] or 'Не отвечает'})"
    v6_status = f"🟢 Онлайн ({mc['v6_latency']} ms)" if mc["v6_online"] else f"🔴 Оффлайн ({mc['v6_error'] or 'Не отвечает'})"

    host_status_note = "🟢 Агент хоста на связи" if host["online"] else "⚪ Агент хоста не подключен"

    text = (
        f"<b>🎮 СТАТУС MINECRAFT СЕРВЕРА</b>\n"
        f"────────────────────────\n"
        f"<b>Общее состояние:</b> {icon} {status_str}\n\n"
        f"<b>🌐 Маршруты подключения:</b>\n"
        f"• <b>IPv4 (через FRP):</b>\n"
        f"  └ <code>{mc['v4_addr']}</code>\n"
        f"  └ Статус: {v4_status}\n"
        f"• <b>IPv6 (напрямую на сервер):</b>\n"
        f"  └ <code>{mc['v6_addr']}</code>\n"
        f"  └ Статус: {v6_status}\n\n"
        f"<b>ℹ️ Информация о сервере:</b>\n"
        f"• Версия: <code>{mc['version'] or 'Не определена'}</code>\n"
        f"• Игроки: <b>{mc['players_online']} / {mc['players_max']}</b>\n"
        f"• Список: {players_text}\n"
        f"• Описание (MOTD):\n"
        f"  <i>{mc['motd'] or 'Пусто'}</i>\n\n"
        f"<b>🖥️ Удаленный хост:</b> {host_status_note}"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Обновить", callback_data="view_mc")],
        [InlineKeyboardButton(text="👥 Игроки и действия", callback_data="view_players")],
        [InlineKeyboardButton(text="🖥️ Метрики железа (Хост)", callback_data="view_host")],
        [InlineKeyboardButton(text="📜 Консоль / Логи", callback_data="view_logs")]
    ])

    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except TelegramBadRequest:
            pass
        await event.answer("Данные обновлены")
    else:
        await event.answer(text, parse_mode=ParseMode.HTML, reply_markup=kb)

@router.message(Command("frp"))
@router.message(F.text == "🔗 FRP туннели")
@router.callback_query(F.data == "view_frp")
async def cmd_frp(event: Message | CallbackQuery):
    user_id = event.from_user.id
    if not is_admin(user_id):
        return

    frp = get_frp_status()
    svc_icon = "🟢" if frp["service_active"] else "🔴"
    port_icon = "🟢" if frp["port_listening"] else "🔴"

    text = (
        "<b>🔗 СТАТУС FRP SERVER (frps)</b>\n"
        "────────────────────────\n"
        f"<b>Служба frps:</b> {svc_icon} {'Работает (active)' if frp['service_active'] else 'Остановлена'}\n"
        f"<b>Порт Minecraft (25565):</b> {port_icon} {'Открыт и слушается' if frp['port_listening'] else 'Закрыт'}\n"
        f"<b>Подключение клиента:</b> {'🟢 Туннель активен' if frp['client_connected'] else '⚪ Ожидание подключения'}\n\n"
        f"<b>Последнее событие:</b>\n"
        f"<code>{frp['last_log'] or 'Нет недавних записей'}</code>\n"
    )

    kb = get_refresh_keyboard("view_frp")
    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except TelegramBadRequest:
            pass
        await event.answer("Данные обновлены")
    else:
        await event.answer(text, parse_mode=ParseMode.HTML, reply_markup=kb)

@router.message(Command("vpn"))
@router.message(F.text == "🛡️ VPN & Трафик")
@router.callback_query(F.data == "view_vpn")
async def cmd_vpn(event: Message | CallbackQuery):
    user_id = event.from_user.id
    if not is_admin(user_id):
        return

    services = get_vpn_services()
    clients = get_vpn_clients_traffic()

    svc_lines = []
    for s_name, active in services.items():
        icon = "🟢" if active else "🔴"
        svc_lines.append(f"{icon} <code>{s_name}</code>: {'В сети' if active else 'Остановлен'}")

    clients_lines = []
    for c in clients:
        status_dot = "🟢" if c["enabled"] else "⚪"
        total_str = f" / {c['total_gb']} GB" if c["total_gb"] > 0 else ""
        clients_lines.append(f"{status_dot} <b>{c['email']}</b>: <code>{c['used_gb']} GB{total_str}</code>")

    if not clients_lines:
        clients_lines.append("<i>Клиенты не найдены</i>")

    text = (
        "<b>🛡️ СТАТУС СЛУЖБ VPN И ТРАФИКА</b>\n"
        "────────────────────────\n"
        "<b>Службы сервера:</b>\n" + "\n".join(svc_lines) + "\n\n"
        "<b>Клиенты и потраченный трафик:</b>\n" + "\n".join(clients_lines)
    )

    kb = get_refresh_keyboard("view_vpn")
    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except TelegramBadRequest:
            pass
        await event.answer("Данные обновлены")
    else:
        await event.answer(text, parse_mode=ParseMode.HTML, reply_markup=kb)

@router.message(Command("system"))
@router.message(F.text == "💻 Oracle VPS")
@router.callback_query(F.data == "view_system")
async def cmd_system(event: Message | CallbackQuery):
    user_id = event.from_user.id
    if not is_admin(user_id):
        return

    stats = get_system_stats()
    text = (
        "<b>💻 РЕСУРСЫ ORACLE CLOUD VPS</b>\n"
        "────────────────────────\n"
        f"<b>Процессор (CPU):</b> <code>{stats['cpu_percent']}%</code>\n"
        f"<b>Оперативная память (RAM):</b>\n"
        f"  • Использовано: <code>{stats['ram_used_gb']} / {stats['ram_total_gb']} GB</code> ({stats['ram_percent']}%)\n"
        f"<b>Дисковое пространство (SSD):</b>\n"
        f"  • Свободно: <code>{stats['disk_free_gb']} / {stats['disk_total_gb']} GB</code>\n"
        f"<b>Аптайм сервера:</b> <code>{stats['uptime']}</code>\n"
    )

    kb = get_refresh_keyboard("view_system")
    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        except TelegramBadRequest:
            pass
        await event.answer("Данные обновлены")
    else:
        await event.answer(text, parse_mode=ParseMode.HTML, reply_markup=kb)

@router.message(Command("restart"))
@router.message(F.text == "🔄 Перезапуск")
async def cmd_restart(message: Message):
    if not is_admin(message.from_user.id):
        return
    text = "⚙️ <b>Выберите службу для перезапуска:</b>"
    await message.answer(text, parse_mode=ParseMode.HTML, reply_markup=get_restart_keyboard())

@router.callback_query(F.data.startswith("restart_svc:"))
async def handle_restart_callback(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    svc = call.data.split(":")[1]
    await call.answer(f"Перезапускаю {svc}...", show_alert=False)
    ok, msg = restart_service(svc)
    icon = "✅" if ok else "❌"
    await call.message.answer(f"{icon} {msg}")

@router.message(F.text)
async def fallback_text_handler(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer(
        "👇 <b>Главное меню:</b>",
        parse_mode=ParseMode.HTML,
        reply_markup=get_main_reply_keyboard()
    )

# ----------------- Background Monitor Loop -----------------
async def background_monitoring():
    logger.info("Background monitoring task started")
    check_interval = CONFIG.get("check_interval_seconds", 30)

    while True:
        try:
            await asyncio.sleep(check_interval)

            # 1. Minecraft Check
            mc = get_minecraft_status()
            cur_online = mc["online"]
            cur_v4 = mc["v4_online"]
            cur_v6 = mc["v6_online"]

            if STATE["mc_online"] is not None:
                if STATE["mc_online"] and not cur_online:
                    await bot.send_message(
                        ADMIN_ID,
                        f"🚨 <b>ВНИМАНИЕ: Сервер Minecraft полностью недоступен!</b>\n"
                        f"• IPv4 ({mc['v4_addr']}): 🔴 Оффлайн\n"
                        f"• IPv6 ({mc['v6_addr']}): 🔴 Оффлайн\n"
                        f"Сервер остановлен или нет сетевого доступа.",
                        parse_mode=ParseMode.HTML
                    )
                elif not STATE["mc_online"] and cur_online:
                    await bot.send_message(
                        ADMIN_ID,
                        f"🎉 <b>СЕРВЕР MINECRAFT СНОВА В СЕТИ!</b>\n"
                        f"• IPv4: {'🟢 ' + str(mc['v4_latency']) + ' ms' if cur_v4 else '🔴 Оффлайн'}\n"
                        f"• IPv6: {'🟢 ' + str(mc['v6_latency']) + ' ms' if cur_v6 else '🔴 Оффлайн'}\n"
                        f"• Версия: <code>{mc['version']}</code>\n"
                        f"• Игроки: <b>{mc['players_online']} / {mc['players_max']}</b>",
                        parse_mode=ParseMode.HTML
                    )
                elif STATE["mc_v4_online"] and not cur_v4 and cur_v6:
                    await bot.send_message(
                        ADMIN_ID,
                        f"⚠️ <b>ВНИМАНИЕ: Оборвался туннель FRP (IPv4)!</b>\n"
                        f"Прямой IPv6 маршрут работает ({mc['v6_latency']} ms), но через Oracle VPS сервер недоступен.\n"
                        f"Проверь службу frpc на клиенте.",
                        parse_mode=ParseMode.HTML
                    )

            STATE["mc_online"] = cur_online
            STATE["mc_v4_online"] = cur_v4
            STATE["mc_v6_online"] = cur_v6

            # 2. FRP Service Check
            frp = get_frp_status()
            if STATE["frp_active"] is not None:
                if STATE["frp_active"] and not frp["service_active"]:
                    await bot.send_message(
                        ADMIN_ID,
                        "🚨 <b>ВНИМАНИЕ: Служба frps на VPS упала!</b>",
                        parse_mode=ParseMode.HTML
                    )
            STATE["frp_active"] = frp["service_active"]

            # 3. Host Server Check
            host = get_host_metrics()
            if STATE["host_online"] is not None:
                if STATE["host_online"] and not host["online"]:
                    await bot.send_message(
                        ADMIN_ID,
                        "⚠️ <b>[Хост-сервер Ubuntu] Агент перестал выходить на связь!</b>\n"
                        "Возможно сервер перезагружается или выключен.",
                        parse_mode=ParseMode.HTML
                    )
                elif not STATE["host_online"] and host["online"]:
                    await bot.send_message(
                        ADMIN_ID,
                        f"✅ <b>[Хост-сервер Ubuntu] Агент снова на связи!</b>\n"
                        f"Хост: <code>{host['hostname']}</code> | CPU: <code>{host['cpu_pct']}%</code>",
                        parse_mode=ParseMode.HTML
                    )
            STATE["host_online"] = host["online"]

        except Exception as e:
            logger.error(f"Error in background monitoring: {e}")

# ----------------- Embedded HTTP REST API for Ubuntu Agent -----------------
async def handle_install_sh(request: aiohttp.web.Request):
    install_file = os.path.join(os.path.dirname(__file__), "install.sh")
    if os.path.exists(install_file):
        with open(install_file, "r", encoding="utf-8") as f:
            return aiohttp.web.Response(text=f.read(), content_type="text/plain")
    return aiohttp.web.Response(text="#!/bin/bash\necho 'Not found'", status=404)

async def handle_agent_py(request: aiohttp.web.Request):
    agent_file = os.path.join(os.path.dirname(__file__), "mc_agent.py")
    if os.path.exists(agent_file):
        with open(agent_file, "r", encoding="utf-8") as f:
            return aiohttp.web.Response(text=f.read(), content_type="text/plain")
    return aiohttp.web.Response(text="# Agent not found", status=404)

async def handle_heartbeat(request: aiohttp.web.Request):
    token = request.headers.get("X-Agent-Token")
    if token != AGENT_TOKEN:
        return aiohttp.web.json_response({"error": "Unauthorized"}, status=401)
    try:
        data = await request.json()
        update_host_metrics(data)
        return aiohttp.web.json_response({"status": "ok"})
    except Exception as e:
        return aiohttp.web.json_response({"error": str(e)}, status=400)

async def handle_event(request: aiohttp.web.Request):
    token = request.headers.get("X-Agent-Token")
    if token != AGENT_TOKEN:
        return aiohttp.web.json_response({"error": "Unauthorized"}, status=401)
    try:
        payload = await request.json()
        event_type = payload.get("event_type")
        data = payload.get("data", {})
        logger.info(f"[!] EVENT RECEIVED: {event_type} | {data}")

        if event_type == "player_join":
            player = data.get("player", "Неизвестный")
            record_player_action(player, "join", "Зашел на сервер")
            msg = f"🔔 <b>[Minecraft] Игрок <code>{player}</code> зашел на сервер!</b>"
            await bot.send_message(ADMIN_ID, msg, parse_mode=ParseMode.HTML)

        elif event_type == "player_leave":
            player = data.get("player", "Неизвестный")
            record_player_action(player, "leave", "Вышел с сервера")
            msg = f"👋 <b>[Minecraft] Игрок <code>{player}</code> вышел с сервера!</b>"
            await bot.send_message(ADMIN_ID, msg, parse_mode=ParseMode.HTML)

        elif event_type == "player_command":
            player = data.get("player", "Неизвестный")
            cmd = data.get("command", "")
            record_player_action(player, "cmd", cmd)
            msg = f"⚡ <b>[Minecraft] Игрок <code>{player}</code> выполнил команду:</b>\n<code>{cmd}</code>"
            await bot.send_message(ADMIN_ID, msg, parse_mode=ParseMode.HTML)

        elif event_type == "player_chat":
            player = data.get("player", "Неизвестный")
            chat_msg = data.get("message", "")
            record_player_action(player, "chat", chat_msg)

        elif event_type == "server_stop":
            msg = "🛑 <b>[Minecraft] Сервер останавливается (shutdown)!</b>"
            await bot.send_message(ADMIN_ID, msg, parse_mode=ParseMode.HTML)

        elif event_type == "server_crash":
            msg = "💥 <b>[Minecraft] ВНИМАНИЕ: Обнаружен CRASH REPORT на сервере!</b>"
            await bot.send_message(ADMIN_ID, msg, parse_mode=ParseMode.HTML)

        return aiohttp.web.json_response({"status": "ok"})
    except Exception as e:
        logger.error(f"Error handling event: {e}")
        return aiohttp.web.json_response({"error": str(e)}, status=400)

async def handle_logs(request: aiohttp.web.Request):
    token = request.headers.get("X-Agent-Token")
    if token != AGENT_TOKEN:
        return aiohttp.web.json_response({"error": "Unauthorized"}, status=401)
    try:
        payload = await request.json()
        logs = payload.get("logs", [])
        update_host_logs(logs)
        return aiohttp.web.json_response({"status": "ok"})
    except Exception as e:
        return aiohttp.web.json_response({"error": str(e)}, status=400)

async def handle_debug(request: aiohttp.web.Request):
    return aiohttp.web.json_response({
        "metrics": get_host_metrics(),
        "logs_count": len(get_host_logs()),
        "recent_logs": get_host_logs()[-15:]
    })

async def main():
    logger.info("Telegram Server Monitor Bot is starting...")
    dp.include_router(router)

    # 1. Start aiohttp HTTP server for Agent communication
    app = aiohttp.web.Application()
    app.router.add_get("/install.sh", handle_install_sh)
    app.router.add_get("/agent.py", handle_agent_py)
    app.router.add_post("/api/heartbeat", handle_heartbeat)
    app.router.add_post("/api/event", handle_event)
    app.router.add_post("/api/logs", handle_logs)
    app.router.add_get("/api/debug", handle_debug)

    runner = aiohttp.web.AppRunner(app)
    await runner.setup()
    site = aiohttp.web.TCPSite(runner, "0.0.0.0", AGENT_PORT)
    await site.start()
    logger.info(f"Agent HTTP API server listening on 0.0.0.0:{AGENT_PORT}")

    # 2. Register bot commands in Telegram UI
    await setup_bot_commands(bot)

    # 3. Boot notification with persistent keyboard
    try:
        await bot.send_message(
            ADMIN_ID,
            "🚀 <b>Панель управления закреплена!</b>\n"
            "Все кнопки панели активны внизу экрана 👇\n"
            "Также доступна синяя кнопка <b>[Меню]</b> в левом нижнем углу.",
            parse_mode=ParseMode.HTML,
            reply_markup=get_main_reply_keyboard()
        )
    except Exception as e:
        logger.warning(f"Failed to send boot message to {ADMIN_ID}: {e}")

    # 4. Start background monitoring
    asyncio.create_task(background_monitoring())

    # 5. Start bot polling
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())
