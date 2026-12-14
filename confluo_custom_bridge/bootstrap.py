#!/usr/bin/env python3
"""Bootstrap and run the Confluo Custom Bridge add-on."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import socket
import sys

DATA_DIR = Path(os.environ.get("BRIDGE_DATA_DIR", "/data"))
SHARE_DIR = Path(os.environ.get("CONFLUO_SHARE_DIR", "/share/confluo"))
OPTIONS_PATH = DATA_DIR / "options.json"
REG_PATH = DATA_DIR / "registration.yaml"
SYNAPSE_INFO_PATH = SHARE_DIR / "synapse.json"
SHARED_APPSERVICES_DIR = SHARE_DIR / "appservices"
LISTEN_PORT = 29340

REGISTRATION_TEMPLATE = """id: confluo-custom-bridge
url: http://{hostname}:{port}
as_token: {as_token}
hs_token: {hs_token}
sender_localpart: custombridgebot
rate_limited: false

namespaces:
  users:
    - exclusive: true
      regex: "@subitobot:.*"
    - exclusive: true
      regex: "@subito_.*:.*"
    - exclusive: true
      regex: "@vintedbot:.*"
    - exclusive: true
      regex: "@vinted_.*:.*"
    - exclusive: true
      regex: "@ebaybot:.*"
    - exclusive: true
      regex: "@ebay_.*:.*"
    - exclusive: true
      regex: "@wallapopbot:.*"
    - exclusive: true
      regex: "@wallapop_.*:.*"
    - exclusive: true
      regex: "@airbnbbot:.*"
    - exclusive: true
      regex: "@airbnb_.*:.*"
    - exclusive: true
      regex: "@emailbot:.*"
    - exclusive: true
      regex: "@email_.*:.*"
  aliases: []
  rooms: []
"""


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_registration(reg_path: Path, hostname: str, port: int = LISTEN_PORT) -> str:
    """Create or update registration.yaml preserving existing tokens."""
    as_token = ""
    hs_token = ""
    if reg_path.exists():
        existing = reg_path.read_text(encoding="utf-8")
        m_as = re.search(r"^as_token:\s*(\S+)", existing, re.MULTILINE)
        m_hs = re.search(r"^hs_token:\s*(\S+)", existing, re.MULTILINE)
        if m_as:
            as_token = m_as.group(1)
        if m_hs:
            hs_token = m_hs.group(1)

    content = REGISTRATION_TEMPLATE.format(
        hostname=hostname,
        port=port,
        as_token=as_token or secrets.token_hex(32),
        hs_token=hs_token or secrets.token_hex(32),
    )
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    reg_path.write_text(content, encoding="utf-8")
    return content


def build_env(
    opts: dict,
    synapse_info: dict,
    base_env: dict[str, str] | None = None,
    data_dir: Path = DATA_DIR,
    reg_path: Path = REG_PATH,
    listen_port: int = LISTEN_PORT,
) -> dict[str, str]:
    homeserver_url = str(
        opts.get("homeserver_url") or synapse_info.get("homeserver_url") or ""
    ).strip()
    domain = str(opts.get("domain") or synapse_info.get("domain") or "").strip()
    allowed_users = str(opts.get("allowed_users") or synapse_info.get("admin_mxid") or "").strip()

    env = dict(os.environ if base_env is None else base_env)
    env["MATRIX_HOMESERVER"] = homeserver_url
    env["MATRIX_DOMAIN"] = domain
    env["BRIDGE_DATA_DIR"] = str(data_dir)
    env["REGISTRATION_PATH"] = str(reg_path)
    env["AS_LISTEN_PORT"] = str(listen_port)
    env["ALLOWED_USERS"] = allowed_users
    env["POLL_INTERVAL_SECONDS"] = str(int(opts.get("poll_interval_seconds") or 20))
    env["LOG_LEVEL"] = str(opts.get("log_level") or "INFO")

    if "email_filter_bulk" in opts and opts["email_filter_bulk"] is not None:
        env["EMAIL_FILTER_BULK"] = "true" if bool(opts["email_filter_bulk"]) else "false"
    if opts.get("email_lookback_days") is not None:
        env["EMAIL_LOOKBACK_DAYS"] = str(int(opts["email_lookback_days"]))
    if opts.get("email_max_messages_per_poll") is not None:
        env["EMAIL_MAX_MESSAGES_PER_POLL"] = str(int(opts["email_max_messages_per_poll"]))

    return env


def main() -> int:
    opts = load_json(OPTIONS_PATH)
    synapse_info = load_json(SYNAPSE_INFO_PATH)

    homeserver_url = str(
        opts.get("homeserver_url") or synapse_info.get("homeserver_url") or ""
    ).strip()
    domain = str(opts.get("domain") or synapse_info.get("domain") or "").strip()

    if not homeserver_url or not domain:
        print(
            "[confluo_custom_bridge] Waiting for Confluo Synapse: /share/confluo/synapse.json "
            "not found and homeserver_url/domain options are empty.",
            file=sys.stderr,
            flush=True,
        )
        return 1

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    reg_text = ensure_registration(REG_PATH, socket.gethostname(), LISTEN_PORT)

    SHARED_APPSERVICES_DIR.mkdir(parents=True, exist_ok=True)
    shared_reg = SHARED_APPSERVICES_DIR / "confluo_custom_bridge.yaml"
    if not shared_reg.exists() or shared_reg.read_text(encoding="utf-8") != reg_text:
        shared_reg.write_text(reg_text, encoding="utf-8")
        print(
            f"[confluo_custom_bridge] Wrote registration to {shared_reg}. "
            "Restart Confluo Synapse so it loads this bridge.",
            flush=True,
        )

    env = build_env(opts, synapse_info)

    os.chdir("/app")
    os.execvpe("python3", ["python3", "-u", "/app/appservice.py"], env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
