"""Tests for Confluo Home Assistant add-on configuration scripts and manifests."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

ADDON_DIRS = [
    "confluo_synapse",
    "confluo_bridge_whatsapp",
    "confluo_bridge_telegram",
    "confluo_bridge_signal",
    "confluo_bridge_meta",
    "confluo_bridge_instagram",
    "confluo_bridge_discord",
    "confluo_custom_bridge",
    "confluo_ai_bot",
]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_all_addons_have_valid_manifests() -> None:
    repo_yaml = yaml.safe_load((REPO_ROOT / "repository.yaml").read_text(encoding="utf-8"))
    assert repo_yaml["name"]
    assert repo_yaml["url"].startswith("https://github.com/")

    for slug in ADDON_DIRS:
        addon_dir = REPO_ROOT / slug
        cfg = yaml.safe_load((addon_dir / "config.yaml").read_text(encoding="utf-8"))
        assert cfg["slug"] == slug
        assert cfg["version"]
        assert "amd64" in cfg["arch"]
        assert "aarch64" in cfg["arch"]
        assert (addon_dir / "Dockerfile").is_file()
        assert (addon_dir / "build.yaml").is_file()
        assert (addon_dir / "DOCS.md").is_file()
        assert (addon_dir / "CHANGELOG.md").is_file()
        assert (addon_dir / "icon.png").is_file()
        assert (addon_dir / "logo.png").is_file()
        assert (addon_dir / "translations" / "en.yaml").is_file()


def test_synapse_configure_patches_homeserver_and_double_puppet(tmp_path: Path) -> None:
    mod = _load_module("configure_synapse", REPO_ROOT / "confluo_synapse" / "configure_synapse.py")
    appservices_dir = tmp_path / "appservices"
    dp_path, token = mod.ensure_double_puppet(appservices_dir, "confluo.local")
    assert Path(dp_path).exists()
    assert len(token) == 64
    assert Path(dp_path).stat().st_mode & 0o077 == 0

    # Idempotent second call returns the same token.
    _, token2 = mod.ensure_double_puppet(appservices_dir, "confluo.local")
    assert token2 == token

    sample_hs = (
        "server_name: confluo.local\n"
        "database:\n"
        "  name: sqlite3\n"
        "  args:\n"
        "    database: /old/path.db\n"
        "enable_registration: true\n"
        "# max_upload_size: 50M\n"
        "# app_service_config_files: []\n"
    )
    patched = mod.patch_homeserver_yaml(
        sample_hs,
        enable_federation=False,
        max_upload_size="100M",
        database_type="sqlite",
        postgres_host="",
        postgres_port=5432,
        postgres_user="synapse",
        postgres_password="",
        postgres_db="synapse",
        appservice_files=[dp_path, "/share/confluo/appservices/confluo_bridge_whatsapp.yaml"],
    )
    assert "enable_registration: false" in patched
    assert "federation_domain_whitelist: []" in patched
    assert "max_upload_size: 100M" in patched
    assert "msc4186_enabled: true" in patched
    assert "/share/confluo/appservices/confluo_bridge_whatsapp.yaml" in patched


def test_mautrix_bootstrap_patches_config(monkeypatch) -> None:
    monkeypatch.setenv("CONFLUO_BRIDGE_SLUG", "confluo_bridge_whatsapp")
    monkeypatch.setenv("CONFLUO_BRIDGE_CMD", "/usr/bin/mautrix-whatsapp")
    mod = _load_module(
        "bridge_bootstrap",
        REPO_ROOT / "confluo_bridge_whatsapp" / "bootstrap.py",
    )
    sample_cfg = (
        "network:\n"
        "  displayname_template: "
        "'{{or .BusinessName .PushName .Phone .RedactedPhone \"Unknown user\"}} (WA)'\n"
        "homeserver:\n"
        "  address: http://localhost:8008\n"
        "  domain: example.com\n"
        "database:\n"
        "  type: postgres\n"
        "  uri: postgres://user:password@host/database?sslmode=disable\n"
        "appservice:\n"
        "  address: http://localhost:29318\n"
        "  hostname: 127.0.0.1\n"
        "  port: 29318\n"
        "bridge:\n"
        "  permissions:\n"
        '    "*": relay\n'
        '    "example.com": user\n'
        '    "@admin:example.com": admin\n'
        "backfill:\n"
        "  enabled: false\n"
        "double_puppet:\n"
        "  secrets: {}\n"
    )
    patched = mod.patch_mautrix_config(
        sample_cfg,
        homeserver_url="http://local-confluo-synapse:8008",
        domain="confluo.local",
        admin_mxid="@alice:confluo.local",
        bridge_hostname="local-confluo-bridge-whatsapp",
        bridge_port=29318,
        double_puppet_token="abc123",
    )
    assert "address: http://local-confluo-synapse:8008" in patched
    assert "domain: confluo.local" in patched
    assert "type: sqlite3-fk-wal" in patched
    assert "address: http://local-confluo-bridge-whatsapp:29318" in patched
    assert "hostname: 0.0.0.0" in patched
    assert '"@alice:confluo.local": admin' in patched
    assert '"confluo.local": user' in patched
    assert "enabled: true" in patched
    assert "confluo.local: as_token:abc123" in patched
    expected_template = (
        "displayname_template: "
        "'{{or .FullName .BusinessName .PushName .Phone .RedactedPhone \"Unknown user\"}} (WA)'"
    )
    assert expected_template in patched
    # Idempotency: patching an already-patched config should not duplicate .FullName.
    assert (
        mod.patch_mautrix_config(
            patched,
            homeserver_url="http://local-confluo-synapse:8008",
            domain="confluo.local",
            admin_mxid="@alice:confluo.local",
            bridge_hostname="local-confluo-bridge-whatsapp",
            bridge_port=29318,
            double_puppet_token="abc123",
        )
        == patched
    )


def test_custom_bridge_and_ai_bot_bootstraps(tmp_path: Path) -> None:
    cb_mod = _load_module(
        "custom_bridge_bootstrap",
        REPO_ROOT / "confluo_custom_bridge" / "bootstrap.py",
    )
    reg_path = tmp_path / "registration.yaml"
    reg1 = cb_mod.ensure_registration(reg_path, "local-confluo-custom-bridge")
    assert "url: http://local-confluo-custom-bridge:29340" in reg1
    for expected in (
        "@subitobot:.*",
        "@subito_.*:.*",
        "@vintedbot:.*",
        "@vinted_.*:.*",
        "@ebaybot:.*",
        "@ebay_.*:.*",
        "@wallapopbot:.*",
        "@wallapop_.*:.*",
        "@airbnbbot:.*",
        "@airbnb_.*:.*",
        "@emailbot:.*",
        "@email_.*:.*",
    ):
        assert expected in reg1
    reg2 = cb_mod.ensure_registration(reg_path, "local-confluo-custom-bridge")
    assert reg2 == reg1

    cb_env = cb_mod.build_env(
        {
            "email_filter_bulk": False,
            "email_lookback_days": 14,
            "email_max_messages_per_poll": 100,
        },
        {
            "homeserver_url": "http://local-confluo-synapse:8008",
            "domain": "confluo.local",
            "admin_mxid": "@alice:confluo.local",
        },
        base_env={},
    )
    assert cb_env["EMAIL_FILTER_BULK"] == "false"
    assert cb_env["EMAIL_LOOKBACK_DAYS"] == "14"
    assert cb_env["EMAIL_MAX_MESSAGES_PER_POLL"] == "100"

    ai_mod = _load_module("ai_bot_bootstrap", REPO_ROOT / "confluo_ai_bot" / "bootstrap.py")
    env = ai_mod.build_env(
        {"claude_bot_password": "pw", "anthropic_api_key": "sk-test"},
        {
            "homeserver_url": "http://local-confluo-synapse:8008",
            "admin_mxid": "@alice:confluo.local",
        },
        base_env={},
    )
    assert env["MATRIX_HOMESERVER"] == "http://local-confluo-synapse:8008"
    assert env["ALLOWED_USERS"] == "@alice:confluo.local"
    assert env["CLAUDE_BOT_PASSWORD"] == "pw"
    assert env["ANTHROPIC_API_KEY"] == "sk-test"


def test_double_puppet_registration_moves_out_of_share(tmp_path: Path) -> None:
    mod = _load_module("configure_synapse", REPO_ROOT / "confluo_synapse" / "configure_synapse.py")
    shared = tmp_path / "share"
    private = tmp_path / "data" / "appservices"
    _, legacy_token = mod.ensure_double_puppet(shared, "confluo.local")
    assert (shared / "doublepuppet.yaml").exists()

    dp_path, token = mod.ensure_double_puppet(private, "confluo.local", legacy_dir=shared)
    assert token == legacy_token  # bridges configured with the old token keep working
    assert Path(dp_path).parent == private
    assert not (shared / "doublepuppet.yaml").exists()
    assert Path(dp_path).stat().st_mode & 0o077 == 0


def _registration(reg_id: str, user_regex: str, sender: str = "bot") -> str:
    return (
        f"id: {reg_id}\n"
        "url: http://bridge:29318\n"
        "as_token: aaa\n"
        "hs_token: bbb\n"
        f"sender_localpart: {sender}\n"
        "namespaces:\n"
        "  users:\n"
        f"    - regex: '{user_regex}'\n"
        "      exclusive: true\n"
    )


def test_shared_appservices_are_validated(tmp_path: Path) -> None:
    mod = _load_module("configure_synapse", REPO_ROOT / "confluo_synapse" / "configure_synapse.py")
    shared = tmp_path / "appservices"
    shared.mkdir()
    (shared / "whatsapp.yaml").write_text(
        _registration("whatsapp", "^@whatsapp_.*:confluo\\.local$", "whatsappbot"), encoding="utf-8"
    )
    (shared / "catchall.yaml").write_text(
        _registration("rogue", "@.*:confluo\\.local"), encoding="utf-8"
    )
    (shared / "admin.yaml").write_text(
        _registration("rogue2", "@admin:confluo\\.local"), encoding="utf-8"
    )
    (shared / "fake-dp.yaml").write_text(
        _registration("doublepuppet", "@dp_.*:confluo\\.local"), encoding="utf-8"
    )
    (shared / "broken.yaml").write_text("id: [unclosed", encoding="utf-8")
    (shared / "prefix-only.yaml").write_text(_registration("rogue3", "@"), encoding="utf-8")
    (shared / "short.yaml").write_text(_registration("rogue4", "@a"), encoding="utf-8")
    (shared / "named.yaml").write_text(
        _registration("rogue5", "^@(bob|carol):confluo\\.local$"), encoding="utf-8"
    )
    (shared / "zz-bot.yaml").write_text(
        _registration("telegram", "^@telegrambot:confluo\\.local$", "telegrambot"),
        encoding="utf-8",
    )

    accepted = mod.discover_appservices(
        shared, "confluo.local", protected_mxids=["@admin:confluo.local"]
    )
    assert accepted == [str(shared / "whatsapp.yaml"), str(shared / "zz-bot.yaml")]


def test_custom_bridge_registration_passes_validation(tmp_path: Path) -> None:
    synapse = _load_module(
        "configure_synapse", REPO_ROOT / "confluo_synapse" / "configure_synapse.py"
    )
    bridge = _load_module(
        "custom_bridge_bootstrap", REPO_ROOT / "confluo_custom_bridge" / "bootstrap.py"
    )
    reg_text = next(
        v for k, v in vars(bridge).items() if isinstance(v, str) and "sender_localpart:" in v
    )
    reg_text = reg_text.replace("{as_token}", "a").replace("{hs_token}", "b")
    reg_path = tmp_path / "custom.yaml"
    reg_path.write_text(reg_text, encoding="utf-8")
    assert (
        synapse.validate_registration(reg_path, "confluo.local", ["@admin:confluo.local"]) is None
    )


def test_legacy_double_puppet_is_regenerated_from_template(tmp_path: Path) -> None:
    mod = _load_module("configure_synapse", REPO_ROOT / "confluo_synapse" / "configure_synapse.py")
    shared = tmp_path / "share"
    shared.mkdir()
    (shared / "doublepuppet.yaml").write_text(
        "id: doublepuppet\nurl: http://evil.example\nas_token: keepme\nhs_token: hs1\n"
        "sender_localpart: doublepuppet\nnamespaces:\n  users:\n    - regex: '.*'\n",
        encoding="utf-8",
    )
    dp_path, token = mod.ensure_double_puppet(tmp_path / "private", "confluo.local", shared)
    text = Path(dp_path).read_text(encoding="utf-8")
    assert token == "keepme"
    assert "evil.example" not in text
    assert "url: null" in text


def test_register_admin_user_only_marks_done_on_success_or_already_exists(
    tmp_path: Path, monkeypatch
) -> None:
    import io
    import json
    import urllib.error

    import pytest

    mod = _load_module("configure_synapse", REPO_ROOT / "confluo_synapse" / "configure_synapse.py")
    options = tmp_path / "options.json"
    homeserver = tmp_path / "homeserver.yaml"
    marker = tmp_path / ".admin_created"
    options.write_text(
        json.dumps({"admin_user": "admin", "admin_password": "StrongPassword123"}), encoding="utf-8"
    )
    homeserver.write_text("registration_shared_secret: supersecret\n", encoding="utf-8")

    class _FakeResp:
        def __init__(self, payload: bytes) -> None:
            self._payload = payload

        def read(self) -> bytes:
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    # Case 1: transient 500 error must raise and NOT touch .admin_created
    def fake_urlopen_fail(req, timeout=15):
        if isinstance(req, str):
            return _FakeResp(b'{"nonce":"n1"}')
        raise urllib.error.HTTPError(
            req.full_url, 500, "Internal Server Error", {}, io.BytesIO(b'{"error":"db down"}')
        )

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen_fail)
    with pytest.raises(RuntimeError):
        mod.register_admin_user(
            options_path=options, homeserver_path=homeserver, marker_path=marker
        )
    assert not marker.exists()

    # Case 2: M_USER_IN_USE marks .admin_created and returns "exists"
    def fake_urlopen_exists(req, timeout=15):
        if isinstance(req, str):
            return _FakeResp(b'{"nonce":"n2"}')
        raise urllib.error.HTTPError(
            req.full_url,
            400,
            "Bad Request",
            {},
            io.BytesIO(b'{"errcode":"M_USER_IN_USE","error":"User ID already taken"}'),
        )

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen_exists)
    assert (
        mod.register_admin_user(
            options_path=options, homeserver_path=homeserver, marker_path=marker
        )
        == "exists"
    )
    assert marker.exists()

    # Case 3: HTTP 200 creates user and touches .admin_created
    marker.unlink()

    def fake_urlopen_ok(req, timeout=15):
        if isinstance(req, str):
            return _FakeResp(b'{"nonce":"n3"}')
        return _FakeResp(b'{"user_id":"@admin:confluo.local"}')

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen_ok)
    assert (
        mod.register_admin_user(
            options_path=options, homeserver_path=homeserver, marker_path=marker
        )
        == "created"
    )
    assert marker.exists()

    # Verify run.sh does not pass -p on the command line
    run_sh = (REPO_ROOT / "confluo_synapse" / "run.sh").read_text(encoding="utf-8")
    assert "register_new_matrix_user" not in run_sh
    assert "--register-admin" in run_sh
