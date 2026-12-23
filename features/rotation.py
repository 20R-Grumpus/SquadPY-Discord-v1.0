"""Map rotation, Google Sheet parsing, and squad-browser join links."""

import asyncio
import hashlib
import json
import time
from datetime import datetime, timedelta

import pytz
import aiohttp
import aiomcrcon
import discord
import google_auth_httplib2
import httplib2
from google.auth.exceptions import TransportError
from google.oauth2 import service_account
from googleapiclient.discovery import build

from config import (
    logger,
    SCOPES,
    ROTATION_EMOJI,
    JOIN_REDIRECT_URL_TEMPLATE,
    WEEKLY_SHEET_IDS,
    ROTATION_CYCLE_WEEKS,
    CYCLE_START_DATE,
    GOOGLE_CREDENTIALS_FILE,
    MESSAGE_CHANNEL_ID,
    SFTP_HOST,
    SFTP_PORT,
    SFTP_USER,
    SFTP_PASSWORD,
    SFTP_REMOTE_PATH,
    SQUADJS_SFTP_HOST,
    SQUADJS_SFTP_PORT,
    SQUADJS_SFTP_USER,
    SQUADJS_SFTP_PASSWORD,
    SQUADJS_SFTP_FOG_PATH,
    FOG_JSON_PATH,
    JOIN_LINK_API_KEY,
    JOIN_LINK_API_URL,
    JOIN_LINK_SERVER_NAME,
    JOIN_LINK_RCON_HOST,
    JOIN_LINK_RCON_PORT,
    JOIN_LINK_RCON_PASSWORD,
    RESTART_HOUR,
    RESTART_MINUTE,
)
from state import state, load_rotation_state, update_state
from bot import client
from utils.sftp import sftp_write_content
from utils.retry import close_http_session, init_http_session
from utils.discord_helpers import post_command_response

GOOGLE_SHEETS_MAX_ATTEMPTS = 5
GOOGLE_SHEETS_REQUEST_TIMEOUT_SECONDS = 10
GOOGLE_SHEETS_RETRY_BACKOFF_SECONDS = 1
JOIN_LINK_CLICK_CACHE_SECONDS = 60
MAX_RECENT_ROTATION_MESSAGES = 5

_join_link_click_cache: dict[int, tuple[str | None, bool, float]] = {}
_join_link_click_requests: dict[
    int, asyncio.Task[tuple[str | None, bool]]
] = {}
_seen_join_link_fingerprints: set[str] | None = None


def get_row_values_from_google_sheet(
    sheet_id, sheet_name, credentials_file, column_range="A1:G15"
):
    try:
        creds = service_account.Credentials.from_service_account_file(
            credentials_file, scopes=SCOPES
        )
        http = google_auth_httplib2.AuthorizedHttp(
            creds, http=httplib2.Http(timeout=GOOGLE_SHEETS_REQUEST_TIMEOUT_SECONDS)
        )
        service = build("sheets", "v4", http=http)
        range_name = f"{sheet_name}!{column_range}"
        sheet = service.spreadsheets()

        for attempt in range(1, GOOGLE_SHEETS_MAX_ATTEMPTS + 1):
            try:
                result = (
                    sheet.values()
                    .get(spreadsheetId=sheet_id, range=range_name)
                    .execute()
                )
                values = result.get("values", [])
                return values[1:] if values else []
            except (TransportError, httplib2.HttpLib2Error, TimeoutError) as e:
                if attempt == GOOGLE_SHEETS_MAX_ATTEMPTS:
                    raise

                delay = GOOGLE_SHEETS_RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1))
                logger.warning(
                    "Transient error reading Google Sheet '%s' "
                    "(attempt %s/%s): %s; retrying in %s seconds",
                    sheet_name,
                    attempt,
                    GOOGLE_SHEETS_MAX_ATTEMPTS,
                    e,
                    delay,
                )
                time.sleep(delay)
    except Exception as e:
        logger.error(f"Error reading Google Sheet '{sheet_name}': {e}", exc_info=True)
        return []


ignore_list = []  # add as many map base names as needed


def process_rotation_sheet(rows, ignore_prefixes=ignore_list):
    logger.info(f"Processing {len(rows)} rows from rotation sheet")
    processed_rows = []
    fog_off_rows = []
    fog_off_flags = []

    if ignore_prefixes is None:
        ignore_prefixes = []
        logger.debug("No ignore prefixes configured")

    skipped_count = 0
    fog_off_count = 0

    for i, row in enumerate(rows):
        # Skip empty rows safely
        if not row or len(row) == 0:
            logger.debug(f"Row {i}: Skipped (empty)")
            skipped_count += 1
            continue

        col_a = row[0].strip() if row[0] else ""

        # Skip row if column A contains any ignored base name
        if any(substr.lower() in col_a.lower() for substr in ignore_prefixes):
            logger.debug(f"Row {i}: Skipped (ignored prefix: {col_a})")
            skipped_count += 1
            continue

        # Ensure at least 7 columns
        while len(row) < 7:
            row.append("")

        formatted_row = row[:6]

        if formatted_row[3]:
            formatted_row[3] = f"+{formatted_row[3]}"
        if formatted_row[5]:
            formatted_row[5] = f"+{formatted_row[5]}"
        if formatted_row[2]:
            formatted_row[2] = f" {formatted_row[2]}"
        if formatted_row[4]:
            formatted_row[4] = f" {formatted_row[4]}"

        # Build final formatted string
        map_line = (
            f"{formatted_row[0]}{formatted_row[1]}{formatted_row[2]}"
            f"{formatted_row[3]}{formatted_row[4]}{formatted_row[5]}"
        ).strip()
        processed_rows.append(map_line)
        logger.debug(f"Row {i}: Added map {map_line}")

        # Handle fog-of-war column
        g_val = row[6].strip().lower() if len(row) > 6 else ""
        is_fog_off = g_val == "true"
        fog_off_flags.append(is_fog_off)

        if is_fog_off:
            fog_id = f"{row[0]}{row[1]}"
            fog_off_rows.append(fog_id)
            fog_off_count += 1
            logger.debug(f"Row {i}: Fog-off enabled for {fog_id}")

    logger.info(
        f"Processing complete: {len(processed_rows)} maps, {fog_off_count} fog-off, {skipped_count} skipped"
    )
    return processed_rows, fog_off_rows, fog_off_flags


# --- Main Rotation Update Function ---


async def send_rotation_update(publish: bool = True, post: bool = True):

    london_tz = pytz.timezone("Europe/London")
    now = datetime.now(london_tz)
    day_of_week = now.strftime("%A")

    if ROTATION_CYCLE_WEEKS == 0:
        logger.error("No Google Sheet IDs configured for rotation.")
        return "No Google Sheet IDs configured for rotation"

    days_since_start = (now - CYCLE_START_DATE).days
    cycle_day = days_since_start % (ROTATION_CYCLE_WEEKS * 7)
    week_of_cycle = (cycle_day // 7) + 1

    sheet_id = WEEKLY_SHEET_IDS.get(week_of_cycle)

    if not sheet_id:
        logger.error(f"No Google Sheet ID configured for week {week_of_cycle}.")
        return f"No sheet ID found for {day_of_week} week {week_of_cycle}"

    logger.info(
        f"Today is {now.strftime('%A %Y-%m-%d')} "
        f"(Cycle Day: {cycle_day + 1}) → Week {week_of_cycle}"
    )

    logger.info(f"Using Google Sheet ID for Week {week_of_cycle}: {sheet_id}")

    # ----------------------------
    # FETCH SERVER NAME ONCE
    # ----------------------------
    if state.cached_server_name is None:
        logger.info("Fetching server name from RCON")
        state.cached_server_name = await get_server_name_rcon()

        if not state.cached_server_name:
            logger.error("Failed to fetch server name from RCON")
            return "Failed to fetch server name"
    else:
        logger.info(f"Using cached server name: {state.cached_server_name}")

    sftp_rotation_ok = False
    sftp_fog_ok = False

    try:
        rotation_rows = await asyncio.to_thread(
            get_row_values_from_google_sheet,
            sheet_id,
            day_of_week,
            GOOGLE_CREDENTIALS_FILE,
        )

        if not rotation_rows:
            logger.warning(f"No rotation data found for {day_of_week}")
            return "No rotation data found"

        processed_rows, fog_off_rows, fog_off_flags = process_rotation_sheet(
            rotation_rows
        )

        processed_rows_for_upload = processed_rows.copy()
        last_two = []

        for i in reversed(range(len(processed_rows_for_upload))):
            if processed_rows_for_upload[i].strip():
                last_two.insert(0, processed_rows_for_upload.pop(i))

                if len(last_two) == 2:
                    break

        processed_rows_for_upload = last_two + processed_rows_for_upload

        processed_rotation_data = "\n".join(processed_rows_for_upload)

        logger.info(f"Processed rotation data:\n{processed_rotation_data}")

        # ----------------------------
        # STEP 1: Rotation upload
        # ----------------------------
        logger.info("Starting SFTP upload: rotation data → main host")

        try:
            sftp_rotation_ok = await sftp_write_content(
                SFTP_HOST,
                SFTP_PORT,
                SFTP_USER,
                SFTP_PASSWORD,
                SFTP_REMOTE_PATH,
                processed_rotation_data,
            )

            if sftp_rotation_ok:
                logger.info("✅ SFTP upload successful: main rotation file")
            else:
                logger.error("❌ SFTP upload failed: main rotation file")

            await asyncio.sleep(1)

        except Exception as sftp_err:
            logger.error(
                f"❌ SFTP upload crashed (main rotation): {sftp_err}",
                exc_info=True,
            )

        # ----------------------------
        # STEP 2: Fog upload
        # ----------------------------
        fog_json_data = json.dumps(
            {"layers": fog_off_rows},
            indent=2,
        )

        logger.info("Starting SFTP upload: fog_off_maps.json → SquadJS host")

        try:
            with open(FOG_JSON_PATH, "w") as f:
                f.write(fog_json_data)

            logger.info(
                f"fog_off_maps.json written locally " f"({len(fog_off_rows)} entries)"
            )

            sftp_fog_ok = await sftp_write_content(
                SQUADJS_SFTP_HOST,
                SQUADJS_SFTP_PORT,
                SQUADJS_SFTP_USER,
                SQUADJS_SFTP_PASSWORD,
                SQUADJS_SFTP_FOG_PATH,
                fog_json_data,
            )

            if sftp_fog_ok:
                logger.info("✅ SFTP upload successful: fog_off_maps.json")
            else:
                logger.error("❌ SFTP upload failed: fog_off_maps.json")

        except Exception as sftp_err:
            logger.error(
                f"❌ SFTP upload crashed (fog_off_maps.json): {sftp_err}",
                exc_info=True,
            )

        # ----------------------------
        # STATUS MESSAGE
        # ----------------------------
        if sftp_rotation_ok and sftp_fog_ok:
            status_msg = "✅ Rotation and fog status successfully uploaded."

        elif sftp_rotation_ok and not sftp_fog_ok:
            status_msg = "⚠️ Rotation uploaded but fog status failed to update."

        elif not sftp_rotation_ok and sftp_fog_ok:
            status_msg = "⚠️ Fog status uploaded but rotation failed to update."

        else:
            status_msg = "❌ Both rotation and fog status uploads failed."

        logger.info(status_msg)

        if not post:
            logger.info("Skipping Discord rotation post (post=False)")
            return f"{status_msg} Discord rotation post skipped."

        # ----------------------------
        # STEP 3: Discord embed
        # ----------------------------
        if not sftp_rotation_ok:
            logger.error("Rotation upload failed — skipping Discord embed send.")

            return "❌ Rotation upload failed — nothing posted to Discord."

        channel = client.get_channel(MESSAGE_CHANNEL_ID)

        if not channel:
            logger.error("Rotation update: Message channel not found")

            return "Message channel not found"

        custom_emoji = ROTATION_EMOJI

        embed_lines = []

        for line, fog_flag in zip(processed_rows, fog_off_flags):
            if not line.strip():
                continue

            display_line = line if len(line) <= 47 else line[:47] + "…"

            fog_status = "OFF" if fog_flag else ""

            embed_lines.append(f"{display_line:<49}{fog_status}")

        header_line = f"{'Layer':<49}Fog" if any(fog_off_flags) else "Layer"

        formatted_text = (
            f"```apache\n{header_line}\n\n" + "\n\n".join(embed_lines) + "\n```"
            if embed_lines
            else "No rotation data available."
        )

        embed = discord.Embed(
            title=(
                f"{custom_emoji}"
                f"{day_of_week} #{week_of_cycle} Rotation Updated"
                f"{custom_emoji}"
            ),
            description=formatted_text[:4000],
            color=9247733,
        )

        view = RotationJoinView()

        sent_message = await channel.send(
            embed=embed,
            view=view,
        )

        # ----------------------------
        # TRACK ACTIVE ROTATION MESSAGE
        # ----------------------------
        _track_recent_rotation_message(sent_message.id, channel.id)
        logger.info(
            "Tracking rotation message (channel_id=%s, message_id=%s)",
            channel.id,
            sent_message.id,
        )

        logger.info("Rotation update sent to Discord")

        # ----------------------------
        # publish
        # ----------------------------
        if publish:
            try:
                await sent_message.publish()

                logger.info("Rotation update published to announcement channel")

            except discord.Forbidden:
                logger.warning("Bot lacks permission to publish rotation message")

            except discord.HTTPException as e:
                logger.error(
                    f"Failed to publish rotation message: {e}",
                    exc_info=True,
                )

        else:
            logger.info("Skipping publish (testing mode)")

        return (
            f"{status_msg} (Week #{week_of_cycle}, publish={publish})\n"
            f"{sent_message.jump_url}"
        )

    except Exception as e:
        logger.error(
            f"Error in send_rotation_update: {e}",
            exc_info=True,
        )

        return f"Error sending rotation update: {e}"


class RotationJoinView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Get Join Link",
        style=discord.ButtonStyle.primary,
        custom_id="rotation:get_current_join_link",
    )
    async def get_current_join_link(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ):
        logger.debug(
            "Join-link button '%s' clicked by %s", _button.label, interaction.user
        )
        await interaction.response.defer(ephemeral=True, thinking=True)

        join_link = None
        duplicate_link = False
        try:
            server_name = state.cached_server_name
            if server_name is None:
                server_name = await get_server_name_rcon()
                if server_name:
                    state.cached_server_name = server_name

            if server_name:
                join_link, duplicate_link = await _get_join_link_for_button(
                    server_name, interaction.user.id
                )
        except Exception:
            logger.exception("Failed to fetch join link after button click")

        if join_link:
            link_view = discord.ui.View(timeout=60)
            link_view.add_item(
                discord.ui.Button(
                    label="Join Server",
                    url=join_link,
                    style=discord.ButtonStyle.link,
                )
            )
            content = "Here is the current join link:"
        elif duplicate_link:
            link_view = None
            content = (
                "The join-link service returned a link that was already issued. "
                "It was not shared; please try again later."
            )
        else:
            link_view = None
            content = "The join link is unavailable right now. Please try again."

        await interaction.edit_original_response(content=content, view=link_view)


def format_join_link(join_url: str) -> str | None:
    if not join_url or join_url == "not found":
        return None

    lobby_id = join_url.split("/")[-1]

    if JOIN_REDIRECT_URL_TEMPLATE:
        return JOIN_REDIRECT_URL_TEMPLATE.format(lobby_id=lobby_id)
    return join_url


async def get_server_name_rcon() -> str | None:
    """Fetch server name from RCON connection (or return cached value)"""

    # Return cached server name if available
    if state.cached_server_name is not None:
        logger.info(f"Using cached server name: {state.cached_server_name}")
        return state.cached_server_name

    if JOIN_LINK_SERVER_NAME:
        logger.info(f"Using configured server name: {JOIN_LINK_SERVER_NAME}")
        state.cached_server_name = JOIN_LINK_SERVER_NAME
        return JOIN_LINK_SERVER_NAME

    if not JOIN_LINK_RCON_HOST or not JOIN_LINK_RCON_PASSWORD:
        logger.warning("RCON credentials not set")
        return None
    try:
        logger.info(
            f"Connecting to RCON " f"{JOIN_LINK_RCON_HOST}:{JOIN_LINK_RCON_PORT}"
        )

        async with aiomcrcon.Client(
            host=JOIN_LINK_RCON_HOST,
            password=JOIN_LINK_RCON_PASSWORD,
            port=JOIN_LINK_RCON_PORT,
        ) as rcon_client:
            response = await rcon_client.command("ShowServerInfo")
            server_name = json.loads(response)["ServerName_s"]

        logger.info(f"Server name = {repr(server_name)}")
        return server_name

    except Exception as e:
        logger.exception(f"Unexpected error: {e}")
        return None


async def fetch_join_link_squadbrowser(server_name: str) -> str:
    """Fetch join link from SquadBrowser API using cached server name"""
    if not JOIN_LINK_API_KEY:
        logger.warning("JOIN_LINK_API_KEY is not set")
        return "not found"
    if not server_name:
        logger.warning("Server_name is None")
        return "not found"
    try:
        await init_http_session()
        logger.info(f"Requesting join link for '{server_name}'")
        async with state.http_session.post(
            JOIN_LINK_API_URL,
            headers={
                "Content-Type": "application/json",
                "x-api-key": JOIN_LINK_API_KEY,
            },
            json={"serverName": server_name},
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            logger.info(f"API response HTTP {resp.status}")
            data = await resp.json()
            logger.info(f"API response body = {data}")
            if resp.status in (401, 403):
                logger.warning(f"Invalid API key: " f"{data.get('message')}")
                return "not found"
            if resp.status == 404:
                logger.warning(f"Server not found: " f"{data.get('message')}")
                return "not found"
            if not resp.ok:
                logger.warning(f"API error {resp.status}: " f"{data.get('message')}")
                return "not found"
            join_url = data.get("joinUrl")
            if not join_url:
                logger.warning("JoinUrl missing in response")
                return "not found"
            logger.info(f"Join URL = {join_url}")
            return join_url
    except asyncio.TimeoutError:
        logger.warning("Request timed out")
        await close_http_session()
        return "not found"
    except json.JSONDecodeError as e:
        logger.warning(f"JSON decode error: {e}")
        await close_http_session()
        return "not found"
    except aiohttp.ClientError as e:
        logger.error(f"HTTP client error: {e}")
        await close_http_session()
        return "not found"
    except Exception as e:
        logger.exception(f"Unexpected error: {e}")
        await close_http_session()
        return "not found"


async def _get_join_link_for_button(
    server_name: str, user_id: int
) -> tuple[str | None, bool]:
    now = time.monotonic()
    expired_users = [
        cached_user_id
        for cached_user_id, (_, _, cached_at) in _join_link_click_cache.items()
        if now - cached_at >= JOIN_LINK_CLICK_CACHE_SECONDS
    ]
    for cached_user_id in expired_users:
        del _join_link_click_cache[cached_user_id]

    cached_result = _join_link_click_cache.get(user_id)
    if cached_result:
        return cached_result[0], cached_result[1]

    request = _join_link_click_requests.get(user_id)
    if request is None:
        request = asyncio.create_task(
            _fetch_join_link_for_user(server_name, user_id)
        )
        _join_link_click_requests[user_id] = request
        request.add_done_callback(
            lambda completed, requested_user_id=user_id: _clear_join_link_request(
                requested_user_id, completed
            )
        )

    return await asyncio.shield(request)


async def _fetch_join_link_for_user(
    server_name: str, user_id: int
) -> tuple[str | None, bool]:
    try:
        join_url = await fetch_join_link_squadbrowser(server_name)
        join_link = format_join_link(join_url)
        duplicate_link = False

        if join_link:
            fingerprint = hashlib.sha256(join_link.encode("utf-8")).hexdigest()
            seen_fingerprints = _load_seen_join_link_fingerprints()
            if fingerprint in seen_fingerprints:
                logger.warning(
                    "Join-link API returned a previously issued link for user %s",
                    user_id,
                )
                duplicate_link = True
                join_link = None
            else:
                update_state(
                    "rotation",
                    issued_join_link_fingerprints=sorted(
                        {*seen_fingerprints, fingerprint}
                    ),
                )
                seen_fingerprints.add(fingerprint)
    except Exception:
        _join_link_click_cache[user_id] = (None, False, time.monotonic())
        raise

    result = (join_link, duplicate_link)
    _join_link_click_cache[user_id] = (*result, time.monotonic())
    return result


def _load_seen_join_link_fingerprints() -> set[str]:
    global _seen_join_link_fingerprints

    if _seen_join_link_fingerprints is None:
        saved_fingerprints = load_rotation_state().get(
            "issued_join_link_fingerprints", []
        )
        if not isinstance(saved_fingerprints, list):
            saved_fingerprints = []
        _seen_join_link_fingerprints = {
            fingerprint
            for fingerprint in saved_fingerprints
            if isinstance(fingerprint, str)
        }

    return _seen_join_link_fingerprints


def _clear_join_link_request(
    user_id: int, request: asyncio.Task[str | None]
) -> None:
    if _join_link_click_requests.get(user_id) is request:
        del _join_link_click_requests[user_id]


def _track_recent_rotation_message(message_id: int, channel_id: int) -> None:
    """Keep only message IDs created with the interactive join button."""
    saved_state = load_rotation_state()
    recent_messages = saved_state.get("recent_messages", [])
    if not isinstance(recent_messages, list):
        recent_messages = []

    recent_messages = [
        item
        for item in recent_messages
        if isinstance(item, dict)
        and isinstance(item.get("message_id"), int)
        and isinstance(item.get("channel_id"), int)
    ]
    recent_messages.append({"message_id": message_id, "channel_id": channel_id})
    update_state(
        "rotation",
        recent_messages=recent_messages[-MAX_RECENT_ROTATION_MESSAGES:],
    )


def register_recent_rotation_views() -> int:
    """Restore click handlers for recent rotation messages after a restart."""
    recent_messages = load_rotation_state().get("recent_messages", [])
    if not isinstance(recent_messages, list):
        return 0

    registered = 0
    for item in recent_messages[-MAX_RECENT_ROTATION_MESSAGES:]:
        if not isinstance(item, dict):
            continue

        message_id = item.get("message_id")
        if not isinstance(message_id, int):
            continue

        client.add_view(RotationJoinView(), message_id=message_id)
        registered += 1

    return registered


async def schedule_daily_rotation_update():
    """Schedule a task to send rotation update every day at 09:55 London time"""
    london_tz = pytz.timezone("Europe/London")
    while True:
        now = datetime.now(london_tz)
        target = now.replace(
            hour=RESTART_HOUR, minute=RESTART_MINUTE, second=0, microsecond=0
        )
        if now > target:
            target += timedelta(days=1)
        wait_seconds = (target - now).total_seconds()
        hours = int(wait_seconds // 3600)
        minutes = int((wait_seconds % 3600) // 60)
        logger.info(
            f"Waiting {hours}h {minutes}m until next rotation update at {RESTART_HOUR}:{RESTART_MINUTE:02d} London time"
        )
        await asyncio.sleep(wait_seconds)
        result = await send_rotation_update()
        await post_command_response(result)
