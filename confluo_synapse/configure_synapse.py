#!/usr/bin/env python3
"""Configure Synapse for Confluo inside a Home Assistant add-on container."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import urllib.error
import urllib.request

DATA_DIR = Path(os.environ.get("SYNAPSE_DATA_DIR", "/data"))
SHARE_DIR = Path(os.environ.get("CONFLUO_SHARE_DIR", "/share/confluo"))
OPTIONS_PATH = DATA_DIR / "options.json"
HOMESERVER_PATH = DATA_DIR / "homeserver.yaml"
APPSERVICES_DIR = SHARE_DIR / "appservices"
# Registrations that only Synapse needs (the double-puppet one) stay in the add-on's private /data.
PRIVATE_APPSERVICES_DIR = DATA_DIR / "appservices"
SYNAPSE_INFO_PATH = SHARE_DIR / "synapse.json"


def load_options(path: Path = OPTIONS_PATH) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _restrict(path: Path, mode: int) -> None:
    """chmod, and hand the path to the uid Synapse runs as (start.py drops root to UID:GID)."""
    os.chmod(path, mode)
    if os.geteuid() == 0:
        uid = int(os.environ.get("UID", "991"))
        gid = int(os.environ.get("GID", "991"))
        os.chown(path, uid, gid)


def _write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _restrict(path.parent, 0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)
    _restrict(path, 0o600)


def _double_puppet_yaml(domain: str, as_tok: str, hs_tok: str) -> str:
    escaped_domain = re.escape(domain)
    return (
        "id: doublepuppet\n"
        "url: null\n"
        f"as_token: {as_tok}\n"
        f"hs_token: {hs_tok}\n"
        "sender_localpart: doublepuppet\n"
        "rate_limited: false\n"
        "namespaces:\n"
        "  users:\n"
        f"    - regex: '@.*:{escaped_domain}'\n"
        "      exclusive: false\n"
    )


_TOKEN_RE = re.compile(r"^(as_token|hs_token):\s*([A-Za-z0-9_-]+)\s*$", re.MULTILINE)


def ensure_double_puppet(
    appservices_dir: Path, domain: str, legacy_dir: Path | None = None
) -> tuple[str, str]:
    """Create doublepuppet.yaml in the private appservices directory if missing.

    Older versions wrote it to the shared folder; it is moved here (keeping its token, so bridges
    already configured keep working) and the shared copy is removed.
    """
    dp_path = appservices_dir / "doublepuppet.yaml"
    legacy_path = legacy_dir / "doublepuppet.yaml" if legacy_dir else None
    sources = [p for p in (dp_path, legacy_path) if p is not None and p.exists()]
    tokens: dict[str, str] = {}
    if sources:
        # Keep only the tokens (bridges already use as_token); everything else is regenerated
        # from the template, so a tampered legacy file cannot smuggle in its url or namespaces.
        tokens = dict(_TOKEN_RE.findall(sources[0].read_text(encoding="utf-8")))
    if legacy_path is not None and legacy_path.exists():
        legacy_path.unlink()

    as_tok = tokens.get("as_token") or secrets.token_hex(32)
    hs_tok = tokens.get("hs_token") or secrets.token_hex(32)
    _write_private(dp_path, _double_puppet_yaml(domain, as_tok, hs_tok))
    return str(dp_path), as_tok


def patch_homeserver_yaml(
    content: str,
    *,
    enable_federation: bool,
    max_upload_size: str,
    database_type: str,
    postgres_host: str,
    postgres_port: int,
    postgres_user: str,
    postgres_password: str,
    postgres_db: str,
    appservice_files: list[str],
) -> str:
    """Idempotently apply Confluo defaults (MSC4186, privacy, DB, appservices)."""
    text = content

    if database_type == "postgres" and postgres_host:
        db_block = (
            "database:\n"
            "  name: psycopg2\n"
            "  args:\n"
            f"    user: {postgres_user}\n"
            f"    password: {json.dumps(postgres_password)}\n"
            f"    dbname: {postgres_db}\n"
            f"    host: {postgres_host}\n"
            f"    port: {postgres_port}\n"
            "    cp_min: 5\n"
            "    cp_max: 10"
        )
    else:
        db_block = "database:\n  name: sqlite3\n  args:\n    database: /data/homeserver.db"

    db_pattern = re.compile(r"^database:\s*\n(?:[ \t]+.*\n)*", re.MULTILINE)
    if db_pattern.search(text):
        text = db_pattern.sub(lambda _: db_block + "\n", text, count=1)
    else:
        text += f"\n{db_block}\n"

    if re.search(r"^enable_registration:\s*.*$", text, re.MULTILINE):
        text = re.sub(
            r"^enable_registration:\s*.*$",
            "enable_registration: false",
            text,
            flags=re.MULTILINE,
        )
    else:
        text += "\nenable_registration: false\n"

    if not enable_federation:
        if re.search(r"^federation_domain_whitelist:\s*.*$", text, re.MULTILINE):
            text = re.sub(
                r"^federation_domain_whitelist:\s*.*$",
                "federation_domain_whitelist: []",
                text,
                flags=re.MULTILINE,
            )
        else:
            text += "federation_domain_whitelist: []\n"
    else:
        text = re.sub(
            r"^federation_domain_whitelist:\s*\[\s*\]\s*\n?", "", text, flags=re.MULTILINE
        )

    if re.search(r"^#?\s*max_upload_size:\s*.*$", text, re.MULTILINE):
        text = re.sub(
            r"^#?\s*max_upload_size:\s*.*$",
            f"max_upload_size: {max_upload_size}",
            text,
            count=1,
            flags=re.MULTILINE,
        )
    else:
        text += f"max_upload_size: {max_upload_size}\n"

    if "msc4186_enabled" not in text:
        if re.search(r"^experimental_features:\s*$", text, re.MULTILINE):
            text = re.sub(
                r"^experimental_features:\s*$",
                "experimental_features:\n  msc4186_enabled: true",
                text,
                count=1,
                flags=re.MULTILINE,
            )
        else:
            text += "\nexperimental_features:\n  msc4186_enabled: true\n"

    for key, block in (
        (
            "rc_message",
            "rc_message:\n  per_second: 50\n  burst_count: 500\n",
        ),
        (
            "rc_joins",
            "rc_joins:\n  local:\n    per_second: 50\n    burst_count: 500\n"
            "  remote:\n    per_second: 5\n    burst_count: 50\n",
        ),
        (
            "rc_room_creation",
            "rc_room_creation:\n  per_second: 50\n  burst_count: 500\n",
        ),
        (
            "rc_presence",
            "rc_presence:\n  per_user:\n    per_second: 50\n    burst_count: 500\n",
        ),
    ):
        if not re.search(rf"^{key}:\s*", text, re.MULTILINE):
            text += "\n" + block

    if appservice_files:
        rendered_block = "app_service_config_files:\n" + "".join(
            f"  - {p}\n" for p in sorted(set(appservice_files))
        )
        as_block_pattern = re.compile(
            r"^app_service_config_files:\s*\n((?:[ \t]+-\s*.*\n)*)",
            re.MULTILINE,
        )
        if as_block_pattern.search(text):
            text = as_block_pattern.sub(rendered_block, text, count=1)
        elif re.search(r"^#?\s*app_service_config_files:\s*\[\s*\]\s*$", text, re.MULTILINE):
            text = re.sub(
                r"^#?\s*app_service_config_files:\s*\[\s*\]\s*$",
                rendered_block.rstrip(),
                text,
                count=1,
                flags=re.MULTILINE,
            )
        else:
            text += "\n" + rendered_block

    return text


# A bridge's users namespace is either its ghosts (`@prefix_...`) or its bot (`@namebot:...`).
_BRIDGE_USER_REGEX = re.compile(r"^\^?@(?:[a-z0-9.=-]+_|[a-z0-9._=-]*bot(?=:|\\:))")


def validate_registration(path: Path, domain: str, protected_mxids: list[str]) -> str | None:
    """Return why a shared appservice registration must not be loaded, or None if it is safe.

    Anything with write access to the shared folder can drop a registration there, so only
    bridge-shaped registrations are accepted: their user namespace must not cover real users.
    """
    import yaml  # PyYAML ships with Synapse

    try:
        reg = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return f"unreadable ({exc.__class__.__name__})"
    if not isinstance(reg, dict):
        return "not a mapping"
    reg_id = str(reg.get("id") or "")
    if not reg_id or reg_id == "doublepuppet":
        return "missing or reserved id"
    if not reg.get("as_token") or not reg.get("hs_token"):
        return "missing tokens"
    sender = str(reg.get("sender_localpart") or "")
    if not sender or f"@{sender}:{domain}" in protected_mxids:
        return "invalid sender_localpart"
    namespaces = reg.get("namespaces") or {}
    if not isinstance(namespaces, dict):
        return "invalid namespaces"
    probes = [*protected_mxids, f"@alice:{domain}", f"@{secrets.token_hex(6)}:{domain}"]
    for kind in ("users", "aliases", "rooms"):
        entries = namespaces.get(kind) or []
        if not isinstance(entries, list):
            return f"invalid {kind} namespace"
        for entry in entries:
            regex = entry.get("regex") if isinstance(entry, dict) else None
            if not isinstance(regex, str) or not regex:
                return f"invalid {kind} namespace"
            try:
                compiled = re.compile(regex)
            except re.error:
                return f"invalid {kind} regex"
            if kind != "users":
                continue
            # Synapse uses re.match (anchored at the start only), so mirror it exactly.
            if any(compiled.match(mxid) for mxid in probes):
                return "user namespace covers regular users"
            if not _BRIDGE_USER_REGEX.match(regex):
                return "user namespace is not bridge-shaped (@<prefix>_... or @<name>bot:...)"
    return None


def discover_appservices(
    appservices_dir: Path, domain: str = "", protected_mxids: list[str] | None = None
) -> list[str]:
    if not appservices_dir.exists():
        return []
    accepted: list[str] = []
    for path in sorted(appservices_dir.glob("*.yaml")):
        if not path.is_file():
            continue
        if domain:
            reason = validate_registration(path, domain, protected_mxids or [])
            if reason:
                print(
                    f"[confluo-synapse] Ignoring appservice registration {path.name}: {reason}.",
                    flush=True,
                )
                continue
        accepted.append(str(path))
    return accepted


def write_synapse_info(
    info_path: Path,
    *,
    domain: str,
    admin_user: str,
    double_puppet_token: str,
    hostname: str | None = None,
) -> None:
    host = hostname or socket.gethostname()
    info = {
        "homeserver_url": f"http://{host}:8008",
        "domain": domain,
        "admin_user": admin_user,
        "admin_mxid": f"@{admin_user}:{domain}",
        "double_puppet_token": double_puppet_token,
    }
    info_path.parent.mkdir(parents=True, exist_ok=True)
    info_path.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    opts = load_options()
    server_name = str(opts.get("server_name") or "confluo.local").strip()
    admin_user = str(opts.get("admin_user") or "admin").strip()
    enable_federation = bool(opts.get("enable_federation", False))
    max_upload_size = str(opts.get("max_upload_size") or "100M").strip()
    database_type = str(opts.get("database_type") or "sqlite").strip()
    postgres_host = str(opts.get("postgres_host") or "").strip()
    postgres_port = int(opts.get("postgres_port") or 5432)
    postgres_user = str(opts.get("postgres_user") or "synapse").strip()
    postgres_password = str(opts.get("postgres_password") or "")
    postgres_db = str(opts.get("postgres_db") or "synapse").strip()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not HOMESERVER_PATH.exists():
        env = dict(os.environ)
        env["SYNAPSE_SERVER_NAME"] = server_name
        env["SYNAPSE_REPORT_STATS"] = "no"
        env["SYNAPSE_CONFIG_DIR"] = str(DATA_DIR)
        env["SYNAPSE_DATA_DIR"] = str(DATA_DIR)
        subprocess.run(["/start.py", "generate"], check=True, env=env)

    dp_path, dp_token = ensure_double_puppet(
        PRIVATE_APPSERVICES_DIR, server_name, legacy_dir=APPSERVICES_DIR
    )
    appservices = [
        dp_path,
        *discover_appservices(
            APPSERVICES_DIR, server_name, protected_mxids=[f"@{admin_user}:{server_name}"]
        ),
    ]

    patched = patch_homeserver_yaml(
        HOMESERVER_PATH.read_text(encoding="utf-8"),
        enable_federation=enable_federation,
        max_upload_size=max_upload_size,
        database_type=database_type,
        postgres_host=postgres_host,
        postgres_port=postgres_port,
        postgres_user=postgres_user,
        postgres_password=postgres_password,
        postgres_db=postgres_db,
        appservice_files=appservices,
    )
    HOMESERVER_PATH.write_text(patched, encoding="utf-8")

    write_synapse_info(
        SYNAPSE_INFO_PATH,
        domain=server_name,
        admin_user=admin_user,
        double_puppet_token=dp_token,
    )
    print(
        f"[confluo-synapse] Configured for {server_name} with "
        f"{len(appservices) - 1} bridge appservice(s) registered.",
        flush=True,
    )
    return 0


def register_admin_user(
    *,
    options_path: Path = OPTIONS_PATH,
    homeserver_path: Path = HOMESERVER_PATH,
    marker_path: Path = DATA_DIR / ".admin_created",
    base_url: str = "http://127.0.0.1:8008",
) -> str:
    """Create the initial Matrix admin via Synapse's shared-secret register API.

    Reads the password directly from options.json (never passed on argv) and only
    touches ``marker_path`` when the user is created or already exists.
    Returns one of: ``"skipped"``, ``"created"``, ``"exists"``.
    Raises RuntimeError on transient or configuration failures so creation is retried.
    """
    import yaml  # PyYAML ships with Synapse

    if marker_path.exists():
        return "skipped"

    options = load_options(options_path)
    admin_user = str(options.get("admin_user") or "admin").strip()
    admin_password = str(options.get("admin_password") or "")
    if not admin_password:
        return "skipped"

    hs_cfg = yaml.safe_load(homeserver_path.read_text(encoding="utf-8")) or {}
    secret = str(hs_cfg.get("registration_shared_secret") or "")
    if not secret:
        raise RuntimeError("registration_shared_secret missing in homeserver.yaml")

    url = f"{base_url.rstrip('/')}/_synapse/admin/v1/register"
    with urllib.request.urlopen(url, timeout=15) as resp:
        nonce = json.loads(resp.read().decode("utf-8"))["nonce"]

    mac = hmac.new(secret.encode("utf-8"), digestmod=hashlib.sha1)
    mac.update(nonce.encode("utf-8"))
    mac.update(b"\x00")
    mac.update(admin_user.encode("utf-8"))
    mac.update(b"\x00")
    mac.update(admin_password.encode("utf-8"))
    mac.update(b"\x00")
    mac.update(b"admin")

    body = json.dumps(
        {
            "nonce": nonce,
            "username": admin_user,
            "password": admin_password,
            "admin": True,
            "mac": mac.hexdigest(),
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
        marker_path.touch()
        print(f"[confluo-synapse] Admin user '{admin_user}' created.", flush=True)
        return "created"
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        if err.code == 400 and ("M_USER_IN_USE" in detail or "User ID already taken" in detail):
            marker_path.touch()
            print(f"[confluo-synapse] Admin user '{admin_user}' already exists.", flush=True)
            return "exists"
        raise RuntimeError(f"Admin creation failed (HTTP {err.code}): {detail.strip()}") from err


if __name__ == "__main__":
    if "--register-admin" in sys.argv[1:]:
        try:
            register_admin_user()
            sys.exit(0)
        except Exception as exc:  # noqa: BLE001
            print(f"[confluo-synapse] {exc}", file=sys.stderr, flush=True)
            sys.exit(1)
    sys.exit(main())
