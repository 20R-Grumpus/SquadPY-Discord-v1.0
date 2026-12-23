# SquadPY Discord

A Discord bot for managing a Squad game-server community. It encourages server
"seeding" (getting enough players online to make a server live), posts the daily
map rotation, manages competitive `Admins.cfg` files, synchronizes BattleMetrics
bans to a Discord evidence forum and SquadJS, and runs the prospect-recruitment
workflow.

This is the public/template branch: it ships with **no community-specific
defaults** (channel/role IDs, emoji, branding, or file paths). Configure it for
your own server entirely through the environment file described below.

The codebase is a modular Python package. For a map of its files and key
components, see [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Requirements

- Python 3.12+
- The dependencies in [`requirements.txt`](requirements.txt)
- A Discord bot token and a configured `env.txt` (see below)
- A Google service-account JSON file (for the Google Sheets features)

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Create your environment file from the template and fill in the values
cp env.txt.example env.txt       # then edit env.txt

python main.py
```

> By default the bot reads `env.txt` from the project root. Override its location
> with the `ENV_FILE` environment variable if you keep it elsewhere.
> Runtime files (state, database, backups) are written to a `data/` folder next to
> the code unless you override `DATA_DIR` or the individual path variables.

## Configuration reference

All configuration is loaded in [`config.py`](config.py) from the environment
file. Every key below corresponds to a line in `env.txt.example`.

**Required** variables have no default for the feature noted; missing or malformed
values may prevent startup or cause that feature to fail. **Optional** variables
fall back to the listed default.

### Discord core

| Variable | Required | Description |
| --- | --- | --- |
| `DISCORD_TOKEN` | Yes | Bot token used to log in to Discord. Keep this secret. |
| `GUILD_ID` | Yes | ID of the Discord server (guild). Slash commands are synced to this guild. |
| `COMMAND_CHANNEL_ID` | Yes | Channel where the bot posts command responses/output. |
| `MESSAGE_CHANNEL_ID` | Yes | Default channel for seeding/announcement messages. |
| `LOG_CHANNEL_ID` | Yes | Channel the logging handler mirrors log records into. |
| `STICKY_CHANNEL_ID` | No (default `0`) | Report-only channel that gets the auto-reposted "sticky" reminder message. `0` disables it. |
| `FORUM_CHANNEL_ID` | Yes (for ban sync) | Forum channel where BattleMetrics bans are posted and updated. |
| `PROSPECT_ANNOUNCEMENT_CHANNEL_ID` | Yes | Channel where new-prospect announcements are posted. |
| `TEST_CHANNEL_ID` | No (default `0` = disabled) | If a command is run in this channel, seeding messages are mirrored here instead of `MESSAGE_CHANNEL_ID`. Useful for testing. |

### Roles

| Variable | Required | Description |
| --- | --- | --- |
| `SQUAD_ROLE_ID` | Yes | Role pinged in the seeding message ("We're seeding!"). |
| `PROSPECT_ROLE_ID` | Yes | Role assigned to approved prospects. |
| `ALLOWED_ROLE_IDS` | No (default empty) | Comma-separated role IDs allowed to use gated slash commands. Empty means no role passes the check. |
| `PROSPECT_EXCLUDE_ROLE_IDS` | No (default empty) | Comma-separated role IDs that are never treated as prospects (e.g. staff/admins) when scanning a ticket. |
| `STICKY_PING_ROLE_ID` | No (default `0`) | Role mentioned in the sticky reminder embed for urgent matters. |

### Prospect welcome message

These are the channels linked in the welcome message posted in a prospect's ticket.

| Variable | Required | Description |
| --- | --- | --- |
| `PROSPECT_QUESTIONS_CHANNEL_ID` | No (default `0`) | Channel prospects are told to ask questions in. |
| `PROSPECT_FORM_CHANNEL_ID` | No (default `0`) | Channel with the form prospects should fill out. |
| `PROSPECT_RULES_CHANNEL_ID` | No (default `0`) | Rules channel prospects are told to read. |
| `PROSPECT_INFO_CHANNEL_ID` | No (default `0`) | Additional info channel prospects are told to read. |

### Community text

| Variable | Required | Description |
| --- | --- | --- |
| `COMMUNITY_NAME` | No (default `the community`) | Name used in the prospect welcome message ("Welcome to &lt;name&gt; …"). |
| `PROSPECT_NICK_PREFIX` | No (default empty) | Prefix added to an approved prospect's nickname, e.g. `[P] `. Empty means nicknames are left unchanged. |

### Sticky reminder embed

| Variable | Required | Description |
| --- | --- | --- |
| `STICKY_TICKET_CHANNEL_ID` | No (default `0`) | Ticket channel linked in the sticky reminder for users who need to add details. |
| `STICKY_PING_ROLE_ID` | No (default set) | See Roles above. |

### Emoji

Discord custom-emoji markup, e.g. `<a:name:id>` (animated) or `<:name:id>` (static).

| Variable | Required | Description |
| --- | --- | --- |
| `ALARM_EMOJI` | No (default empty) | Emoji repeated around the seeding announcement. |
| `ROTATION_EMOJI` | No (default empty) | Emoji shown in the rotation embed title. |

### Seeding / monitoring

| Variable | Required | Description |
| --- | --- | --- |
| `MAIN_BATTLEMETRICS_SERVER_ID` | Yes | BattleMetrics server ID used to read the main server's player count. |
| `BATTLEMETRICS_API_KEY` | No (default empty) | BattleMetrics API token sent as `Authorization: Bearer …` on player-count requests. Blank means unauthenticated requests, which BattleMetrics rate-limits much more aggressively. |
| `MILESTONE_STEP` | Yes | Step size for player-count milestones; milestones are `range(10, 70, MILESTONE_STEP)`. |
| `CHECK_INTERVAL_SECONDS` | Yes | How often the monitor loop polls the player count. |
| `LIVE_PLAYER_COUNT` | Yes | Player count at/above which the server is considered "live". |
| `RESTART_HOUR` | Yes | Hour (London time) used for the scheduled daily restart/reset logic. Does not restart server, pushes rotation prior to restart. |
| `RESTART_MINUTE` | Yes | Minute used alongside `RESTART_HOUR`. Set at least 5 min prior to server restart; Google Sheets reads use bounded retries and request timeouts. |
| `COMPETING_SERVER_DICT` | No (default `{}`) | JSON object of `{"Display Name": "battlemetrics_id"}` for the `/seedtrack` command. |
| `BATTLEMETRICS_BAN_LIST_ID` | No (unset disables ban sync) | BattleMetrics ban-list ID synchronized to the Discord forum and SquadJS. |
| `BATTLEMETRICS_BAN_CHECK_INTERVAL` | No (default `300`) | Seconds between BattleMetrics ban-list syncs. |

### Whitelist API

| Variable | Required | Description |
| --- | --- | --- |
| `WHITELIST_API_KEY` | Required for whitelist commands | Whitelister API key. Keep it secret; requests send it in the query and request body as required by the API. |
| `WHITELIST_API_BASE_URL` | No (default `https://whitelister.20rsquad.win`) | HTTPS base URL for the Whitelister API. |
| `WHITELIST_MAIN_CLAN_NAME` | Required for `/addwl` | Exact clan `full_name` used for new whitelist entries; its ID is discovered and persisted automatically. |
| `WHITELIST_LOG_CHANNEL_ID` | No (default `0`, disabled) | Channel receiving audit logs for `/addwl` and `/removewl`. |
| `WHITELIST_REFRESH_INTERVAL_SECONDS` | No (default `300`) | Seconds between refreshes of eligible game groups, the `Main` list and clan IDs, and its whitelist entries. |

Fixed seeding behavior (not env-configurable, defined in `config.py`):
`COOLDOWN_HOURS=8`, auto-trigger band `45`–`55` players, and an auto-seed window of
`11:00`–`18:00` London time.

### BattleMetrics ban synchronization

Set `BATTLEMETRICS_BAN_LIST_ID` to enable the periodic ban-list sync. The first
successful sync imports the current list into the local SQLite database as a
baseline without creating historical Discord posts. Later syncs create forum
threads for new bans, post changes or removals to existing threads, and export
currently active, unexpired bans as JSON to the configured SquadJS SFTP path.
`BATTLEMETRICS_API_KEY` is shared with player-count requests and is recommended
to avoid the stricter rate limits on unauthenticated BattleMetrics requests.
The export uses `SQUADJS_SFTP_*` credentials and
`SQUADJS_SFTP_BANNED_PLAYERS_PATH`. A sync cycle is cancelled and retried after
30 minutes if it does not finish; unexpected worker exits are logged and
automatically restarted. SFTP connection and transfer operations have
30-second timeouts.

### Google Sheets

| Variable | Required | Description |
| --- | --- | --- |
| `GOOGLE_CREDENTIALS_FILE` | Yes (for Sheets features) | Path to the Google service-account JSON credentials file. |
| `GOOGLE_SHEET_ID_WEEK_1` | Yes (for rotation) | Spreadsheet ID for week 1 of the rotation cycle. |
| `GOOGLE_SHEET_ID_WEEK_2` | No | Spreadsheet ID for week 2; configuring it adds a second week to the cycle. |
| `GOOGLE_SHEET_ID_WEEK_3` | No | Spreadsheet ID for week 3; configure weeks sequentially. |
| `GOOGLE_SHEET_ID_WEEK_4` | No | Spreadsheet ID for week 4; configure weeks sequentially. |
| `COMP_ROSTER_SHEET_ID` | Yes (for prospects) | Spreadsheet ID of the competitive team roster. |
| `CYCLE_START_DATE` | No (default `2025-06-01`) | `YYYY-MM-DD` anchor date for the rotation cycle (interpreted in London time); each configured weekly sheet adds seven days. |

Configure rotation sheet IDs consecutively from week 1. The cycle duration follows
the number configured (for example, two sheets make a two-week cycle; four make
a four-week cycle).

### Join link (squad browser / RCON)

The rotation button fetches a personal join link when clicked. Each user's
result, including an unavailable response, is reused for 60 seconds, and
simultaneous clicks by that user share one API request. Issued links are
fingerprinted and checked across users and restarts; duplicate links are
withheld and reported. The five most recent rotation posts created after this
behavior is deployed keep working across restarts; older posts are not
retroactively changed.

| Variable | Required | Description |
| --- | --- | --- |
| `JOIN_LINK_API_KEY` | Yes (for join link) | API key for the squad-browser join-link service. |
| `JOIN_LINK_API_URL` | Yes (for join link) | Base URL of the join-link service. |
| `JOIN_LINK_SERVER_NAME` | No (default empty) | Server name used to look up the join link. When set it is used verbatim and RCON is not queried; when empty the name is read from RCON (`ShowServerInfo`) on first use and cached for the process lifetime. Must match the name the squad-browser service sees, exactly. |
| `JOIN_LINK_RCON_HOST` | Yes (for join link) | RCON host used to read the live server name. |
| `JOIN_LINK_RCON_PORT` | Yes (for join link) | RCON port. |
| `JOIN_LINK_RCON_PASSWORD` | Yes (for join link) | RCON password. Keep this secret. |
| `JOIN_REDIRECT_URL_TEMPLATE` | No (default empty) | Optional public redirect for the Join button; must contain `{lobby_id}`, e.g. `https://example.com/join?id={lobby_id}`. When empty, the raw join URL is used as-is. |

### Main SFTP (rotation files / logs)

| Variable | Required | Description |
| --- | --- | --- |
| `SFTP_HOST` | Yes (for SFTP features) | Host of the main game server's SFTP. |
| `SFTP_PORT` | No (default `22`) | SFTP port. |
| `SFTP_USER` | Yes (for SFTP features) | SFTP username. |
| `SFTP_PASSWORD` | Yes (for SFTP features) | SFTP password. Keep this secret. |
| `SFTP_REMOTE_PATH` | Yes (for rotation) | Remote path the rotation file is written to. |
| `SFTP_REMOTE_LOG_PATH` | Yes (for killfeed) | Remote path of the server log read by `/killfeed`. |

### SquadJS SFTP (fog / banned players / IP tracking)

| Variable | Required | Description |
| --- | --- | --- |
| `SQUADJS_SFTP_HOST` | Yes (for these features) | Host of the SquadJS data SFTP. |
| `SQUADJS_SFTP_PORT` | No (default `22`) | SFTP port. |
| `SQUADJS_SFTP_USER` | Yes | SFTP username. |
| `SQUADJS_SFTP_PASSWORD` | Yes | SFTP password. Keep this secret. |
| `SQUADJS_SFTP_FOG_PATH` | Yes (for fog commands) | Remote path of the fog-off layers JSON. |
| `SQUADJS_SFTP_IP_TRACK_PATH` | Yes (for IP tracking) | Remote path of the IP-tracking data. |
| `SQUADJS_SFTP_BANNED_PLAYERS_PATH` | No (default `/data/banned_players.json`) | Remote SFTP path where the active-ban JSON export is written, passed to the server as-is. Use a path visible and writable to the configured SFTP account; SFTP chroot setups may expose a different root than the server's container filesystem. |

### Competitive SFTP servers (NA / EU)

Two competitive servers whose `Admins.cfg` the bot manages. Each region has its own
host/port/user/password. They are combined into `COMP_SFTP_SERVERS` in `config.py`.

| Variable | Required | Description |
| --- | --- | --- |
| `SFTP_COMP_NA_HOST` | Yes (for comp admin) | NA competitive server SFTP host. |
| `SFTP_COMP_NA_PORT` | No (default `22`) | NA SFTP port. |
| `SFTP_COMP_NA_USER` | Yes | NA SFTP username. |
| `SFTP_COMP_NA_PASSWORD` | Yes | NA SFTP password. Keep this secret. |
| `SFTP_COMP_EU_HOST` | Yes (for comp admin) | EU competitive server SFTP host. |
| `SFTP_COMP_EU_PORT` | No (default `22`) | EU SFTP port. |
| `SFTP_COMP_EU_USER` | Yes | EU SFTP username. |
| `SFTP_COMP_EU_PASSWORD` | Yes | EU SFTP password. Keep this secret. |

The remote `Admins.cfg` / `RemoteAdminListHosts.cfg` paths
(`SFTP_COMP_ADMIN_PATH`, `SFTP_COMP_REMOTEADMIN_PATH`) are fixed in `config.py`.

### Competitive admin list

| Variable | Required | Description |
| --- | --- | --- |
| `COMP_ADMIN_LIST_URL` | No (default empty) | URL of the canonical competitive admin list fetched by `/resetconfig`. Empty disables the fetch. |

### File path overrides (optional)

All of these have sensible defaults in `config.py` and only need to be set if you
want to relocate the files (e.g. on a different machine).

By default every runtime file lives under a portable `data/` directory next to the
code (created automatically at startup), so the bot works out of the box. Override
`DATA_DIR` to move them all at once, or override an individual path below.

| Variable | Default | Description |
| --- | --- | --- |
| `ENV_FILE` | `./env.txt` | Path to the environment file this table is loaded from. |
| `DATA_DIR` | `./data` | Base directory for all files the bot creates. |
| `UNIFIED_STATE_FILE` | `./data/bot_state.json` | Single JSON file holding all runtime state sections (`seedtrack`, `rotation`, `sticky`, …). |
| `SEEDING_LEADERBOARD_FILE` | `./data/seeding_leaderboard.json` | Legacy JSON path retained for the currently disabled `/seederboard` command. |
| `FOG_JSON_PATH` | `./data/fog_off_maps.json` | Local cache of fog-off layers. |
| `BATTLEMETRICS_BANS_DB_PATH` | `./data/battlemetrics_bans.db` | SQLite database for BattleMetrics ban and Discord-sync state. |
| `BANNED_PLAYERS_DB_PATH` | `./data/banned_players.db` | Legacy config setting; not used by the current BattleMetrics ban sync. |
| `BACKUP_DIR` | `./data/admin_backups` | Local directory where `Admins.cfg` backups are written (created at startup). |
| `POP_TRACK_FILE` | `./data/seedtrack_state.json` | **Legacy.** Only read once to migrate seedtrack state into `UNIFIED_STATE_FILE`. |
| `ROTATION_TRACK_FILE` | `./data/rotation_state.json` | **Legacy.** Only read once to migrate rotation state into `UNIFIED_STATE_FILE`. |
| `STICKY_STATE_FILE` | `./data/sticky_state.json` | **Legacy.** Only read once to migrate sticky state into `UNIFIED_STATE_FILE`. |

## Runtime state

All persistent runtime state lives in a single JSON file (`UNIFIED_STATE_FILE`),
organized into named sections. Code reads/writes it through `state.py`:

```python
from state import get_state, set_state, update_state

update_state("rotation", message_id=123)   # merge a key without clobbering others
get_state("rotation")                       # -> {"message_id": 123, ...}
set_state("rotation", {})                    # replace/clear the whole section
```

On first run the bot automatically migrates the older per-feature files
(`seedtrack_state.json`, `rotation_state.json`, `sticky_state.json`) into the
unified file, so existing state is preserved.

## Commands

Slash commands are defined under `commands/` and registered when `main.py` imports
those modules. Summary:

- **Seeding:** `/seedbotstart`, `/seedbotstop`, `/seedbotstatus`, `/seedbothelp`, `/seedbotreload`
- **Competitive admin config:** `/matchconfig`, `/resetconfig`, `/addcameraman`
- **Whitelist:** `/addwl`, `/removewl` (gated by `ALLOWED_ROLE_IDS`)
- **Prospects:** `/addprospect`
- **Utilities:** `/addfog`, `/showfog`, `/removefog`, `/killfeed`, `/test`, `/seedtrack`

`/addwl` and `/removewl` require a role listed in `ALLOWED_ROLE_IDS`. `/addwl`
offers only game groups whose sole permission is `reserve`. `/removewl` accepts a
SteamID or EOSID and removes every matching Main-list entry in those reserve-only
groups; other groups, including admin groups, are untouched. Both commands post
the API result publicly. Permanent entries send `durationHours: 0`; month
durations are sent as 30 days per month. The Main-list and configured clan IDs
are discovered from the API and persisted in the unified `data/bot_state.json`
file. Set `WHITELIST_MAIN_CLAN_NAME` to the clan's exact `full_name`. Commands are
guild-only (not limited to one server) and are globally synced, so they are
available in each server the bot joins. Configure `WHITELIST_API_KEY` and, if
desired, `WHITELIST_LOG_CHANNEL_ID` for API access and addition/removal audit
logs.

`/seedbotreload` has `post` and `publish` options, both defaulting to `yes`.
Setting `post=no` still uploads the rotation and fog files but skips the Discord
rotation embed and leaves the tracked recent messages unchanged. `publish` only
applies when `post=yes`.

The `/seederboard` command is currently disabled (its implementation is commented
out); `/seedtrack` is the active command for tracked-server player counts. Bans
are synchronized automatically rather than managed through `/addtodb` or
`/removefromdb` commands.

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for what each command and helper does.

## Security notes

- `env.txt` and the runtime state/DB files are gitignored — never commit real
  tokens, passwords, or API keys.
- `env.txt.example` is a configuration template and contains no secrets.
