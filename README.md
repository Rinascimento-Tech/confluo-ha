# Confluo for Home Assistant

> [!CAUTION]
> **Confluo is in alpha.** Expect rough edges, especially when installing on setups we haven't tried yet. If something goes wrong, please [open an issue](https://github.com/Rinascimento-Tech/confluo/issues) with what you ran and what you saw, or send a pull request. Every report helps make Confluo install flawlessly for everyone.

Run the [Confluo](https://github.com/Rinascimento-Tech/confluo) self-hosted Matrix backend directly on Home Assistant OS / Supervised, and connect Home Assistant automations to all your bridged chats (WhatsApp, Telegram, Signal, Messenger, Instagram, Discord, Matrix, and more).

| Component | What it does | Install |
| --- | --- | --- |
| **Confluo Add-ons** | Modular add-ons for Home Assistant OS / Supervised: **Confluo Synapse** (core Matrix homeserver with native Sliding Sync MSC4186), optional **Mautrix bridges** (WhatsApp, Telegram, Signal, Messenger, Instagram, Discord), custom marketplace bridges, and AI assistants. | Add this repository to the HA Add-on Store |
| **Confluo Integration** | Connects Home Assistant to any Confluo Matrix backend (the add-on or an external server). Exposes connectivity, unread counts by network, active rooms/bridges sensors, `confluo.send_message` & `confluo.list_rooms` actions, and `confluo_message_received` events. | HACS custom repository |

## Add-ons

[![Add repository](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FRinascimento-Tech%2Fconfluo-ha)

1. In Home Assistant go to **Settings → Add-ons → Add-on store → ⋮ → Repositories** and add `https://github.com/Rinascimento-Tech/confluo-ha`.
2. Install and start **Confluo Synapse** first (set `server_name`, `admin_user`, and `admin_password`).
3. Install only the companion bridge add-ons you need:
   - **Confluo Bridge: WhatsApp** (`confluo_bridge_whatsapp`)
   - **Confluo Bridge: Telegram** (`confluo_bridge_telegram`)
   - **Confluo Bridge: Signal** (`confluo_bridge_signal`)
   - **Confluo Bridge: Messenger** (`confluo_bridge_meta`)
   - **Confluo Bridge: Instagram** (`confluo_bridge_instagram`)
   - **Confluo Bridge: Discord** (`confluo_bridge_discord`)
   - **Confluo Bridge: Custom Portals** (`confluo_custom_bridge`) — Subito.it, Vinted, eBay, Wallapop, Airbnb
   - **Confluo AI Assistants** (`confluo_ai_bot`) — `@claudebot`, `@chatgptbot`, `@grokbot`, `@musebot`
4. Start each bridge add-on once so it writes its Matrix registration into `/share/confluo/appservices/`, then **restart Confluo Synapse** to load the newly registered bridges.
5. Open the **Confluo** app, sign in to your homeserver, and pair each bridge from **Add Account & Bridges**.

## Integration (HACS)

1. In HACS, open **⋮ → Custom repositories**, add `https://github.com/Rinascimento-Tech/confluo-ha` as type **Integration**, download **Confluo**, and restart Home Assistant.
2. Go to **Settings → Devices & services → Add integration → Confluo**.
3. Enter your homeserver URL (for the local add-on, `http://local-confluo-synapse:8008`; for an external Confluo backend, its `https://...` URL) and sign in with either username + password or an existing Matrix access token.

### Entities

- `binary_sensor.<account>_backend_connected` — diagnostic connectivity sensor with `sliding_sync_supported` and `detected_bridges` attributes.
- `sensor.<account>_unread_messages` — total unread messages across all non-bot chats, with `by_network`, `highlights`, and `rooms_with_unread` attributes.
- `sensor.<account>_unread_<network>` — per-network unread message sensors created automatically for each detected bridge (e.g. `unread_whatsapp`, `unread_telegram`, `unread_subito`).
- `sensor.<account>_last_message` — preview and metadata (`room_id`, `room_name`, `network`, `sender`, `event_id`) of the latest incoming message.
- `sensor.<account>_active_rooms` — count of joined chats (excluding bridge management bots).
- `sensor.<account>_active_bridges` — count of detected bridged networks (`bridges` attribute).
- `notify.<account>_notify` — native Home Assistant `notify` entity targeting the default room configured in integration options.

### Actions

Send a text message, file (`media_path`), or live camera snapshot (`camera_entity_id`) to any Matrix or bridged chat:

```yaml
action: confluo.send_message
data:
  room_name: "Family Group"
  network: whatsapp
  camera_entity_id: camera.front_door
  message: "Motion detected at the front door."
```

React to or reply to an incoming message (for example to acknowledge a chat command):

```yaml
action: confluo.react
data:
  room_id: "{{ trigger.event.data.room_id }}"
  event_id: "{{ trigger.event.data.event_id }}"
  emoji: "✅"
```

```yaml
action: confluo.reply_message
data:
  room_id: "{{ trigger.event.data.room_id }}"
  event_id: "{{ trigger.event.data.event_id }}"
  message: "Gate opened."
```

Mark a room as read (`confluo.mark_read`) or list available rooms (`confluo.list_rooms`):

```yaml
action: confluo.list_rooms
data:
  network: whatsapp
  only_unread: true
response_variable: confluo_rooms
```

### Events

When `emit_events` is enabled (default), incoming messages fire `confluo_message_received` on the Home Assistant event bus (note: end-to-end encrypted rooms using `m.room.encrypted` cannot be decrypted by the integration and do not emit events):

```yaml
trigger:
  - platform: event
    event_type: confluo_message_received
    event_data:
      network: whatsapp
```

Event payload includes `room_id`, `room_name`, `network`, `sender`, `body`, `msgtype`, `event_id`, and `origin_server_ts`.

> [!WARNING]
> The event payload contains the **full message body**, and Home Assistant's recorder persists event data in its database by default — so message text ends up stored in the HA database (and any backups of it) for as long as your recorder retention keeps it. If you don't want that, either:
>
> - Turn off **Include the message body in `confluo_message_received` events** in the integration options (Settings → Devices & services → Confluo → Configure). Events still fire with all the other fields, just without `body`. Note the `last_message` sensor still shows a preview of the latest message; this option only affects the event payload.
> - Or exclude the event type from the recorder entirely:
>
>   ```yaml
>   recorder:
>     exclude:
>       event_types:
>         - confluo_message_received
>   ```

## Development

```sh
uv venv -p 3.13 .venv
uv pip install -p .venv -r requirements_test.txt
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## License

MIT — see [LICENSE](LICENSE).
