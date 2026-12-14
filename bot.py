import os
import json
import logging
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, ChatMemberHandler, ContextTypes

# Load environment variables
load_dotenv()

# Setup logging
LOG_LEVEL_STR = os.environ.get("LOG_LEVEL", "INFO").upper()
LOG_LEVEL = getattr(logging, LOG_LEVEL_STR, logging.INFO)
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=LOG_LEVEL
)
logger = logging.getLogger("ban-sync-bot")

# Parse static mapping from env
CHANNEL_GROUP_MAP = {}
map_str = os.environ.get("CHANNEL_GROUP_MAP", "{}")
try:
    parsed_map = json.loads(map_str)
    # Convert keys and values to integers as Telegram Chat IDs are numbers
    CHANNEL_GROUP_MAP = {int(k): int(v) for k, v in parsed_map.items()}
    logger.info(f"Loaded static channel-group mappings: {CHANNEL_GROUP_MAP}")
except Exception as e:
    logger.error(f"Failed to parse CHANNEL_GROUP_MAP: {e}. Standard config format should be '{{\"-100123\": -100456}}'")

# In-memory cache for dynamic linked_chat_id lookups
# Key: channel_id (int) -> Value: linked_chat_id (int)
linked_chat_cache = {}


async def get_target_group_id(channel_id: int, bot) -> int:
    """
    Get the target group ID linked to the channel.
    Checks static mappings first, then in-memory cache, and finally Telegram API.
    """
    # 1. Check static mapping first
    if channel_id in CHANNEL_GROUP_MAP:
        return CHANNEL_GROUP_MAP[channel_id]

    # 2. Check in-memory cache
    if channel_id in linked_chat_cache:
        return linked_chat_cache[channel_id]

    # 3. Request channel details via API to find linked_chat_id
    try:
        logger.info(f"Querying channel info dynamically for channel {channel_id}...")
        chat = await bot.get_chat(chat_id=channel_id)
        linked_chat_id = chat.linked_chat_id
        if linked_chat_id:
            linked_chat_cache[channel_id] = linked_chat_id
            logger.info(f"Dynamically cached linked group ID {linked_chat_id} for channel {channel_id}")
            return linked_chat_id
        else:
            logger.warning(f"No linked chat group found for channel {channel_id} in Telegram settings.")
    except Exception as e:
        logger.error(f"Error calling get_chat for channel {channel_id}: {e}")

    return None


async def handle_chat_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Main handler for chat member status changes.
    """
    chat_member = update.chat_member
    if not chat_member:
        return

    chat = chat_member.chat
    # Only process updates that occur inside channels
    if chat.type != "channel":
        return

    channel_id = chat.id
    user = chat_member.new_chat_member.user
    user_id = user.id
    user_name = user.full_name or user.username or str(user_id)

    old_status = chat_member.old_chat_member.status
    new_status = chat_member.new_chat_member.status

    logger.debug(f"Status change detected in channel {channel_id} for user {user_name} ({user_id}): {old_status} -> {new_status}")

    # Case 1: User is banned (Status changes to 'kicked')
    if new_status == "kicked":
        logger.info(f"Ban event detected: User {user_name} ({user_id}) was banned in channel {channel_id}")
        group_id = await get_target_group_id(channel_id, context.bot)
        if group_id:
            try:
                # Ban user in group and revoke their past messages
                await context.bot.ban_chat_member(
                    chat_id=group_id,
                    user_id=user_id,
                    revoke_messages=True
                )
                logger.info(f"Successfully synced BAN: user {user_name} ({user_id}) banned in group {group_id} with history deletion.")
            except Exception as e:
                logger.error(f"Failed to sync BAN in group {group_id} for user {user_name} ({user_id}): {e}")
        else:
            logger.warning(f"Unable to sync BAN: Target group not found for channel {channel_id}")

    # Case 2: User is unbanned (Old status was 'kicked', new status is not 'kicked')
    elif old_status == "kicked" and new_status != "kicked":
        logger.info(f"Unban event detected: User {user_name} ({user_id}) was unbanned in channel {channel_id}")
        group_id = await get_target_group_id(channel_id, context.bot)
        if group_id:
            try:
                # Unban user in group
                await context.bot.unban_chat_member(
                    chat_id=group_id,
                    user_id=user_id,
                    only_if_banned=True
                )
                logger.info(f"Successfully synced UNBAN: user {user_name} ({user_id}) unbanned in group {group_id}")
            except Exception as e:
                logger.error(f"Failed to sync UNBAN in group {group_id} for user {user_name} ({user_id}): {e}")
        else:
            logger.warning(f"Unable to sync UNBAN: Target group not found for channel {channel_id}")


def main() -> None:
    # Read Telegram Bot Token
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token or token == "your_bot_token_here":
        logger.error("TELEGRAM_BOT_TOKEN is not set or using the default template. Please configure it in .env")
        return

    # Build python-telegram-bot Application
    application = Application.builder().token(token).build()

    # Add handler for Chat Member updates
    # We specify CHAT_MEMBER to only monitor updates to other chat members
    application.add_handler(
        ChatMemberHandler(
            handle_chat_member_update,
            chat_member_types=ChatMemberHandler.CHAT_MEMBER
        )
    )

    logger.info("Bot starting up...")
    logger.info("Listening for channel member status updates (Bans and Unbans)...")

    # Start long polling
    # Important: Explicitly allow only 'chat_member' updates to optimize polling
    application.run_polling(allowed_updates=["chat_member"])


if __name__ == "__main__":
    main()
