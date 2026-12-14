#!/usr/bin/env python3
"""Bootstrap and run a Mautrix bridge add-on for Confluo."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys

BRIDGE_SLUG = os.environ["CONFLUO_BRIDGE_SLUG"]
BRIDGE_KIND = os.environ.get("CONFLUO_BRIDGE_KIND", "go")
BRIDGE_CMD = shlex.split(os.environ["CONFLUO_BRIDGE_CMD"])
BRIDGE_PORT = int(os.environ.get("CONFLUO_BRIDGE_PORT", "29318"))

DATA_DIR = Path(os.environ.get("BRIDGE_DATA_DIR", "/data"))
SHARE_DIR = Path(os.environ.get("CONFLUO_SHARE_DIR", "/share/confluo"))
OPTIONS_PATH = DATA_DIR / "options.json"
CONFIG_PATH = DATA_DIR / "config.yaml"
REG_PATH = DATA_DIR / "registration.yaml"
SYNAPSE_INFO_PATH = SHARE_DIR / "synapse.json"
SHARED_APPSERVICES_DIR = SHARE_DIR / "appservices"


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def patch_mautrix_config(
    content: str,
    *,
    homeserver_url: str,
    domain: str,
    admin_mxid: str,
    bridge_hostname: str,
    bridge_port: int,
    double_puppet_token: str = "",
    telegram_api_id: str = "",
    telegram_api_hash: str = "",
) -> str:
    """Apply Confluo defaults to a Mautrix bridge config.yaml."""
    text = content
    text = re.sub(
        r"(address:\s*)https?://[^\s]+",
        rf"\g<1>{homeserver_url}",
        text,
        count=1,
    )
    text = re.sub(
        r"(domain:\s*)[^\s#]+",
        lambda m: f"{m.group(1)}{domain}",
        text,
        count=1,
    )
    if re.search(r"^[ \t]*uri:\s*postgres://user:password@host/database", text, re.MULTILINE):
        text = re.sub(
            r"^([ \t]*type:\s*)postgres\b",
            r"\1sqlite3-fk-wal",
            text,
            count=1,
            flags=re.MULTILINE,
        )
        text = re.sub(
            r"^([ \t]*uri:\s*)postgres://user:password@host/database[^\n]*",
            r"\1file:/data/bridge.db?_txlock=immediate",
            text,
            count=1,
            flags=re.MULTILINE,
        )
    if BRIDGE_KIND == "python":
        text = re.sub(
            r"^([ \t]*database:\s*)(?:postgres://[^\n]+|sqlite:///[^/][^\n]*)",
            r"\1sqlite:////data/bridge.db",
            text,
            count=1,
            flags=re.MULTILINE,
        )
    # Only rewrite appservice.address (not homeserver.address, which may be localhost).
    as_section = re.compile(r"(^appservice:\s*\n(?:[ \t]+.*\n|#.*\n|\n)*)", re.MULTILINE)
    text = as_section.sub(
        lambda m: re.sub(
            r"^([ \t]*address:\s*)https?://(?:localhost|127\.0\.0\.1)(?::\d+)?",
            rf"\1http://{bridge_hostname}:{bridge_port}",
            m.group(1),
            count=1,
            flags=re.MULTILINE,
        ),
        text,
        count=1,
    )
    text = re.sub(
        r"^([ \t]*hostname:\s*)(?:127\.0\.0\.1|localhost)\b",
        r"\g<1>0.0.0.0",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r"^([ \t]*port:\s*)\d+\b",
        rf"\g<1>{bridge_port}",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    text = re.sub(r'^[ \t]*["\x27]?\*["\x27]?\s*:\s*relay[ \t]*\r?\n', "", text, flags=re.MULTILINE)
    text = re.sub(r'(["\x27]?\*["\x27]?\s*:\s*admin)', f'"{admin_mxid}": admin', text)
    text = re.sub(
        r'(["\x27]?@admin:example\.com["\x27]?\s*:\s*admin)', f'"{admin_mxid}": admin', text
    )
    text = re.sub(r'(["\x27]?example\.com["\x27]?\s*:\s*user)', f'"{domain}": user', text)
    text = re.sub(r"^([ \t]*batch_count:\s*)0\b", r"\1-1", text, flags=re.MULTILINE)
    text = re.sub(
        r"^([ \t]*max_member_sync:\s*)-1\b", r"\g<1>25", text, count=1, flags=re.MULTILINE
    )
    text = re.sub(
        r"^([ \t]*displayname_template:\s*['\"]\{\{or )(\.BusinessName\b)",
        r"\1.FullName \2",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r"(^backfill:\r?\n(?:[ \t]+#[^\n]*\r?\n)*[ \t]+enabled:\s*)false\b",
        r"\1true",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if double_puppet_token and "double_puppet:" in text:
        dp_entry = f"        {domain}: as_token:{double_puppet_token}"
        if re.search(rf"^[ \t]*{re.escape(domain)}:\s*as_token:.*$", text, re.MULTILINE):
            text = re.sub(
                rf"^([ \t]*{re.escape(domain)}:\s*as_token:).*$",
                rf"\g<1>{double_puppet_token}",
                text,
                count=1,
                flags=re.MULTILINE,
            )
        elif re.search(r"^[ \t]*secrets:\s*\{\s*\}\s*$", text, re.MULTILINE):
            text = re.sub(
                r"^([ \t]*secrets:\s*)\{\s*\}\s*$",
                rf"\1\n{dp_entry}",
                text,
                count=1,
                flags=re.MULTILINE,
            )
        elif re.search(r"^[ \t]*secrets:\s*$", text, re.MULTILINE):
            text = re.sub(
                r"^([ \t]*secrets:\s*)$",
                rf"\1\n{dp_entry}",
                text,
                count=1,
                flags=re.MULTILINE,
            )
    if telegram_api_id and "api_id:" in text:
        text = re.sub(
            r"(api_id:\s*)[^\s#]+", lambda m: f"{m.group(1)}{telegram_api_id}", text, count=1
        )
    if telegram_api_hash and "api_hash:" in text:
        text = re.sub(
            r"(api_hash:\s*)[^\s#]+", lambda m: f"{m.group(1)}{telegram_api_hash}", text, count=1
        )
    return text


def main() -> int:
    opts = load_json(OPTIONS_PATH)
    synapse_info = load_json(SYNAPSE_INFO_PATH)

    homeserver_url = str(
        opts.get("homeserver_url") or synapse_info.get("homeserver_url") or ""
    ).strip()
    domain = str(opts.get("domain") or synapse_info.get("domain") or "").strip()
    admin_mxid = str(opts.get("admin_mxid") or synapse_info.get("admin_mxid") or "").strip()
    dp_token = str(
        opts.get("double_puppet_token") or synapse_info.get("double_puppet_token") or ""
    ).strip()

    if not homeserver_url or not domain:
        print(
            f"[{BRIDGE_SLUG}] Waiting for Confluo Synapse: /share/confluo/synapse.json not found "
            "and homeserver_url/domain options are empty. Start Confluo Synapse first.",
            file=sys.stderr,
            flush=True,
        )
        return 1

    if not admin_mxid:
        admin_mxid = f"@admin:{domain}"

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.chdir(DATA_DIR)
    if not CONFIG_PATH.exists():
        if BRIDGE_KIND == "python":
            example = Path("/opt/mautrix-telegram/example-config.yaml")
            if example.exists():
                shutil.copyfile(example, CONFIG_PATH)
            else:
                subprocess.run([*BRIDGE_CMD, "-e", "-c", str(CONFIG_PATH)], check=True)
        else:
            subprocess.run([*BRIDGE_CMD, "-e", "-c", str(CONFIG_PATH)], check=True)

    patched = patch_mautrix_config(
        CONFIG_PATH.read_text(encoding="utf-8"),
        homeserver_url=homeserver_url,
        domain=domain,
        admin_mxid=admin_mxid,
        bridge_hostname=socket.gethostname(),
        bridge_port=BRIDGE_PORT,
        double_puppet_token=dp_token,
        telegram_api_id=str(opts.get("api_id") or "").strip(),
        telegram_api_hash=str(opts.get("api_hash") or "").strip(),
    )
    CONFIG_PATH.write_text(patched, encoding="utf-8")

    if not REG_PATH.exists():
        subprocess.run([*BRIDGE_CMD, "-g", "-c", str(CONFIG_PATH), "-r", str(REG_PATH)], check=True)

    SHARED_APPSERVICES_DIR.mkdir(parents=True, exist_ok=True)
    shared_reg = SHARED_APPSERVICES_DIR / f"{BRIDGE_SLUG}.yaml"
    reg_text = REG_PATH.read_text(encoding="utf-8")
    if not shared_reg.exists() or shared_reg.read_text(encoding="utf-8") != reg_text:
        shared_reg.write_text(reg_text, encoding="utf-8")
        print(
            f"[{BRIDGE_SLUG}] Wrote appservice registration to {shared_reg}. "
            "Restart Confluo Synapse so it loads this bridge.",
            flush=True,
        )

    os.execvp(BRIDGE_CMD[0], [*BRIDGE_CMD, "-c", str(CONFIG_PATH)])
    return 0


if __name__ == "__main__":
    sys.exit(main())
