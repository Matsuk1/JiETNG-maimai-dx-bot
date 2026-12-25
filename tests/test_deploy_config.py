"""A split gateway deployment must be able to start with a read-only config mount."""

import copy
import json
import subprocess
import sys
from pathlib import Path

from modules.config_loader import DEFAULT_CONFIG, _merge_defaults


def test_line_config_split_does_not_require_writing_to_core_mount(tmp_path):
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["line_channel"] = dict(
        secret="fixture-secret", access_token="fixture-access", account_id="fixture-id"
    )
    config["liff"] = dict(enabled=True, id="fixture-liff")
    config["rich_menu"] = dict(enabled=True, menus={"ja": {"main": "richmenu-fixture"}})
    config["keys"]["bind_token"] = "fixture-existing-key"
    config["web_push"].update(vapid_private_key="fixture-private", vapid_public_key="fixture-public")
    (tmp_path / "config.json").write_text(json.dumps(config))
    script = Path(__file__).resolve().parents[1] / "deploy" / "configure.py"
    subprocess.run(
        [sys.executable, str(script), "--root", ".", "--origin", "https://example.org", "--enable", "line"],
        cwd=tmp_path,
        check=True,
    )
    private = tmp_path / "private"
    core = (private / "core.json").read_text()
    gateway = (private / "line.env").read_text()
    parsed = json.loads(core)
    assert _merge_defaults(copy.deepcopy(parsed), DEFAULT_CONFIG) == parsed
    assert parsed["keys"] == config["keys"] and parsed["web_push"] == config["web_push"]
    for value in ("fixture-secret", "fixture-access", "fixture-id", "fixture-liff", "richmenu-fixture"):
        assert value in gateway and value not in core


def test_site_origins_and_menu_links(tmp_path, monkeypatch):
    from deploy.configure import configure

    monkeypatch.chdir(tmp_path)
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["domain"] = "old.example"
    config["line_channel"] = {"secret": "test", "access_token": "test"}
    config["urls"]["support_page"] = "https://old.example/"
    config["rich_menu"]["support_url"] = "https://old.example/"
    (tmp_path / "config.json").write_text(json.dumps(config))
    configure(tmp_path, "https://jietng.org/", ["line"], "https://endpoint.jietng.org/", site=True)
    public = json.loads((tmp_path / "private/core.json").read_text())
    assert public["domain"] == "jietng.org"
    assert public["urls"]["support_page"] == "https://jietng.org/guide/getting-started"
    line = (tmp_path / "private/line.env").read_text()
    assert "old.example" not in line and line.count("https://jietng.org/guide/getting-started") == 2
    env = (tmp_path / "private/core.env").read_text()
    assert "JIETNG_API_URL='https://endpoint.jietng.org'" in env
    assert "JIETNG_PUBLIC_URL='https://jietng.org'" in env

def test_qq_secret_isolated_and_invalid_input_does_not_create_files(tmp_path, monkeypatch):
    import pytest

    from deploy.configure import configure

    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.json").write_text("{}")
    monkeypatch.setenv("QQ_APP_ID", "123")
    monkeypatch.setenv("QQ_SECRET", "  ")
    with pytest.raises(ValueError, match="QQ_SECRET"):
        configure(tmp_path, "https://example.org", ["qq"])
    private = tmp_path / "private"
    assert not private.exists()
    monkeypatch.setenv("QQ_SECRET", "qq-fixture-secret")
    configure(tmp_path, "https://example.org", ["qq"])
    gateway = (private / "qq.env").read_text()
    assert "QQ_SECRET='qq-fixture-secret'" in gateway
    for path in private.iterdir():
        if path.name != "qq.env":
            assert "qq-fixture-secret" not in path.read_text()
    key = next(line.split("=", 1)[1] for line in gateway.splitlines() if line.startswith("CHANNEL_KEY="))
    assert len(key) > 32 and "JIETNG_QQ_KEY=" + key in (private / "core.env").read_text()

def test_discord_secret_isolated_in_unified_deployment(tmp_path, monkeypatch):
    import pytest

    from deploy.configure import configure

    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.json").write_text("{}")
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
    with pytest.raises(ValueError, match="DISCORD_BOT_TOKEN"):
        configure(tmp_path, "https://example.org", ["discord"])
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "discord-fixture-token")
    monkeypatch.setenv("JIETNG_DISCORD_GUILD_ID", "123456")
    configure(tmp_path, "https://example.org", ["discord"])
    private = tmp_path / "private"
    gateway = (private / "discord.env").read_text()
    assert "DISCORD_BOT_TOKEN='discord-fixture-token'" in gateway
    assert "JIETNG_DISCORD_GUILD_ID='123456'" in gateway
    for path in private.iterdir():
        if path.name != "discord.env":
            assert "discord-fixture-token" not in path.read_text()
    key = next(line.split("=", 1)[1] for line in gateway.splitlines() if line.startswith("CHANNEL_KEY="))
    assert "JIETNG_DISCORD_KEY=" + key in (private / "core.env").read_text()


def test_verify_channel_routes_both_directions():
    import pytest

    from deploy.check_channels import check

    services = {
        "core": {"command": ["-b", "127.0.0.1:5000"], "environment": {"JIETNG_LINE_GATEWAY_URL": "http://127.0.0.1:5010"}},
        "line": {"command": ["-b", "127.0.0.1:5010"], "environment": {"CORE_URL": "http://127.0.0.1:5000"}},
    }
    check(services)
    services["line"]["command"][-1] = "127.0.0.1:5011"
    with pytest.raises(ValueError, match="JIETNG_LINE_GATEWAY_URL"):
        check(services)
    services["line"]["command"][-1] = "127.0.0.1:5010"
    services["core"]["command"][-1] = "127.0.0.1:5001"
    with pytest.raises(ValueError, match="CORE_URL"):
        check(services)
