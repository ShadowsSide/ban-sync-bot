import os

from ban_sync_bot import healthcheck


def test_missing_heartbeat_is_unhealthy(tmp_path, monkeypatch):
    monkeypatch.setenv("BAN_SYNC_BOT_HEARTBEAT_FILE", str(tmp_path / "hb"))
    ok, message = healthcheck.check()
    assert not ok and "no heartbeat" in message


def test_fresh_and_stale_heartbeat(tmp_path, monkeypatch):
    path = tmp_path / "hb"
    monkeypatch.setenv("BAN_SYNC_BOT_HEARTBEAT_FILE", str(path))
    monkeypatch.setenv("BAN_SYNC_BOT_HEARTBEAT_MAX_AGE", "60")
    healthcheck.write_heartbeat()
    mtime = os.path.getmtime(path)
    assert healthcheck.check(now=mtime + 10)[0]
    ok, message = healthcheck.check(now=mtime + 61)
    assert not ok and "old" in message


def test_main_exit_code(tmp_path, monkeypatch):
    monkeypatch.setenv("BAN_SYNC_BOT_HEARTBEAT_FILE", str(tmp_path / "hb"))
    assert healthcheck.main() == 1
    healthcheck.write_heartbeat()
    assert healthcheck.main() == 0
