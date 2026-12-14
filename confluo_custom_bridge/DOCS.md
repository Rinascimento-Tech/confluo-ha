# Confluo Bridge: Custom Portals Add-on

Runs the Confluo Matrix Application Service for portals without official Mautrix bridges: **Subito.it**, **Vinted**, **eBay**, **Wallapop**, **Airbnb**, and **Email (IMAP/SMTP)**.

## Setup

1. Ensure **Confluo Synapse** is installed and started at least once.
2. Start this add-on. On first boot it writes `/share/confluo/appservices/confluo_custom_bridge.yaml`.
3. **Restart Confluo Synapse** once to register the new appservice.
4. In Confluo, start a chat with `@subitobot`, `@vintedbot`, `@ebaybot`, `@wallapopbot`, `@airbnbbot`, or `@emailbot` on your Matrix domain and follow the login instructions.

## Email options

- `email_filter_bulk` (default `true`): skip newsletters and automated bulk mail.
- `email_lookback_days` (default `7`): days of history synced on first login.
- `email_max_messages_per_poll` (default `50`): cap on messages ingested per polling cycle.
