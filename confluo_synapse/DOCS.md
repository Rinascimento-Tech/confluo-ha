# Confluo Synapse Add-on

Self-hosted Matrix homeserver ([Synapse](https://github.com/element-hq/synapse)) pre-configured for **Confluo**, with:

- **Native Sliding Sync (MSC4186)** enabled out of the box.
- **Private by default**: public registration and federation are disabled unless you turn federation on.
- **Automatic bridge discovery**: installs a shared `/share/confluo/` coordination folder (`synapse.json` and `appservices/*.yaml`) so companion Confluo bridge add-ons register automatically. Only bridge-shaped registrations are loaded from that folder (a user namespace covering regular users is rejected), and the double-puppet registration stays private in the add-on's `/data`. Keep in mind that `synapse.json` holds the double-puppet token the bridges need: only install add-ons you trust with access to `/share`.
- **Zero-config SQLite** by default, with optional external PostgreSQL support.

## Setup

1. Set `server_name` (for example your domain `chat.example.com` or `confluo.local`).
2. Set `admin_user` and `admin_password` so your first Matrix admin account is created automatically on first boot.
3. Start the add-on.
4. Install any companion **Confluo Bridge** add-ons you want (WhatsApp, Telegram, Signal, Meta, Instagram, Discord), start them once to generate their registration files, and then restart **Confluo Synapse** so it loads the new bridges.
5. Point the **Confluo** Android app (via Tailscale Serve or your reverse proxy) and the **Confluo Home Assistant integration** at this homeserver.

## Security & TLS (Port 8008)

Port `8008` serves the Matrix Client-Server API over plain HTTP. Do **not** expose port `8008` directly to untrusted networks or the public internet:

- Place Synapse behind a TLS-terminating reverse proxy (such as Tailscale Serve, Caddy, or NGINX Proxy Manager).
- If you only access Synapse from Home Assistant or companion add-ons over the internal Supervisor network, you can clear the host port mapping in the add-on's **Network** configuration tab.
