import plugins.listener  # noqa: F401
import logging
import logging.config
from pyrogram import idle, __version__
from pyrogram.types import BotCommand, BotCommandScopeDefault, BotCommandScopeChat
from pyrogram.raw.all import layer
import time
from pyrogram.errors import FloodWait
import asyncio
from datetime import date, datetime
from pathlib import Path
from aiohttp import web
from database.ia_filterdb import Media, Media2
from database.users_chats_db import db
from info import MULTIPLE_DB, ON_HEROKU, LOG_STR, LOG_CHANNEL, PORT, TIMEZONE, TZ, ADMINS
from utils import temp
from Script import script
from plugins import web_server, check_expired_premium, keep_alive
from dreamxbotz.Bot import dreamxbotz
from dreamxbotz.util.keepalive import ping_server
from dreamxbotz.Bot.clients import initialize_clients
from PIL import Image

Image.MAX_IMAGE_PIXELS = 500_000_000

logger = logging.getLogger(__name__)
logging.config.fileConfig('logging.conf')
logging.getLogger().setLevel(logging.INFO)
logging.getLogger("pyrogram").setLevel(logging.ERROR)
logging.getLogger("imdbpy").setLevel(logging.ERROR)
logging.getLogger("aiohttp").setLevel(logging.ERROR)
logging.getLogger("aiohttp.web").setLevel(logging.ERROR)
logging.getLogger("pymongo").setLevel(logging.WARNING)

try:
    import uvloop
    uvloop.install()
    logger.info("uvloop installed as event-loop policy.")
except ImportError:
    pass

botStartTime = time.time()

def get_plugins_names(plugins_dir="plugins"):
    plugins_path = Path(plugins_dir)
    if not plugins_path.exists():
        logger.warning("Plugins directory not found: %s", plugins_path)
        return []

    return [
        ".".join(file.relative_to(plugins_path).with_suffix("").parts)
        for file in sorted(plugins_path.rglob("*.py"))
        if file.name != "__init__.py"
    ]

async def dreamxbotz_start():
    logger.info('\n\nInitializing DreamxBotz')
    dreamxbotz.loop = asyncio.get_running_loop()
    # Retry temporary Telegram DC/network timeouts during bot authorization.
    for attempt in range(1, 6):
        try:
            await dreamxbotz.start()
            break
        except (TimeoutError, OSError) as start_error:
            logger.warning(
                "Telegram connection/authorization attempt %s/5 failed: %s",
                attempt, start_error
            )
            if attempt >= 5:
                raise
            try:
                if dreamxbotz.is_connected:
                    await dreamxbotz.stop()
            except Exception:
                logger.debug("Could not reset partially started Telegram client.", exc_info=True)
            await asyncio.sleep(min(attempt * 10, 40))
    bot_info = await dreamxbotz.get_me()

    # Commands shown when users type "/" in the bot's private chat.
    user_commands = [
        BotCommand("start", "Start the bot"),
        BotCommand("help", "Show help"),
    ]
    admin_commands = user_commands + [
        BotCommand("stats", "Show bot statistics"),
        BotCommand("logs", "Get bot log file"),
        BotCommand("broadcast", "Broadcast a message"),
        BotCommand("send", "Send a message to a user"),
        BotCommand("save", "Save replied media to database"),
        BotCommand("delete", "Delete replied file from database"),
        BotCommand("deleteall", "Delete all indexed files"),
        BotCommand("deletefiles", "Delete matching indexed files"),
        BotCommand("del_msg", "Delete bot messages"),
        BotCommand("restart", "Restart the bot"),
        BotCommand("settings", "Show group settings"),
        BotCommand("reload", "Reconnect this group"),
        BotCommand("set_template", "Set IMDb template"),
        BotCommand("set_caption", "Set file caption"),
        BotCommand("set_tutorial", "Set verification tutorial"),
        BotCommand("set_tutorial_2", "Set second verification tutorial"),
        BotCommand("set_tutorial_3", "Set third verification tutorial"),
        BotCommand("set_shortner", "Set first verification shortener"),
        BotCommand("set_shortner_2", "Set second verification shortener"),
        BotCommand("set_shortner_3", "Set third verification shortener"),
        BotCommand("set_log_channel", "Set group log channel"),
        BotCommand("set_time", "Set second verification time"),
        BotCommand("set_time_2", "Set third verification time"),
        BotCommand("details", "View all group settings"),
        BotCommand("verify", "Enable or disable verification"),
        BotCommand("set_fsub", "Set force-subscribe channels"),
        BotCommand("remove_fsub", "Remove force-subscribe channels"),
        BotCommand("resetallgroup", "Reset all group settings"),
        BotCommand("trial_reset", "Reset free trial"),
        BotCommand("clean_groups", "Remove inactive groups"),
        BotCommand("pm_search", "Enable or disable PM search"),
        BotCommand("movie_update", "Manage movie update notifications"),
    ]
    try:
        await dreamxbotz.set_bot_commands(user_commands, scope=BotCommandScopeDefault())
        for admin_id in ADMINS:
            try:
                await dreamxbotz.set_bot_commands(
                    admin_commands,
                    scope=BotCommandScopeChat(chat_id=int(admin_id))
                )
            except Exception as admin_command_error:
                logger.warning("Could not set admin command menu for %s: %s", admin_id, admin_command_error)
        logger.info("Telegram command menu configured.")
    except Exception as command_error:
        logger.warning("Could not configure Telegram command menu: %s", command_error)
    dreamxbotz.username = bot_info.username
    await initialize_clients()
    plugins_names = get_plugins_names()
    if plugins_names:
        logger.info("Plugins Loaded: %d plugins found.", len(plugins_names))
    else:
        logger.warning("No plugins found.")

    if ON_HEROKU:
        asyncio.create_task(ping_server())
    b_users, b_chats = await db.get_banned()
    temp.BANNED_USERS = set(b_users)
    temp.BANNED_CHATS = set(b_chats)
    await Media.ensure_indexes()
    if MULTIPLE_DB:
        await Media2.ensure_indexes()
        logger.info("Multiple Database Mode On. Now Files Will Be Save In Second DB If First DB Is Full")
    else:
        logger.info("Single DB Mode On ! Files Will Be Save In First Database")
    
    me = bot_info
    temp.ME = me.id
    temp.U_NAME = me.username
    temp.B_NAME = me.first_name
    temp.B_LINK = me.mention
    dreamxbotz.username = '@' + me.username
    asyncio.create_task(check_expired_premium(dreamxbotz))
    
    logger.info(f"{me.first_name} with Pyrogram v{__version__} (Layer {layer}) started on {me.username}.")
    logger.info(LOG_STR)
    logger.info(script.LOGO)
    today = date.today()
    now = datetime.now(TZ)
    current_time = now.strftime("%I:%M:%S %p")
    await dreamxbotz.send_message(chat_id=LOG_CHANNEL, text=script.RESTART_TXT.format(temp.B_LINK, today, current_time, TIMEZONE))
    app = web.AppRunner(await web_server())
    await app.setup()
    bind_address = "0.0.0.0"
    await web.TCPSite(app, bind_address, PORT).start()
    asyncio.create_task(keep_alive())

    try:
        await idle()
    finally:
        await app.cleanup()
        await dreamxbotz.stop()

if __name__ == '__main__':
    try:
        logger.info('Service started...')
        asyncio.run(dreamxbotz_start())
    except FloodWait as e:
        logger.info(f"FloodWait! Sleeping for {e.value} seconds then restarting...")
        time.sleep(e.value)
        asyncio.run(dreamxbotz_start())
    except KeyboardInterrupt:
        logger.info('Service stopped. Bye.')