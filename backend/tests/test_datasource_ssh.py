"""SSH 隧道接线测试:ssh 非空时经隧道连转发端口、关连接停隧道;ssh=None 路径不变;迁移加列。"""

from __future__ import annotations

import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.utils import remote_db
from app.services.project_context import _ensure_schema_migration_table, _run_datasource_ssh_migration


class _FakeFwd:
    local_bind_port = 54321

    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


def test_connect_over_ssh_routes_to_forwarded_port(monkeypatch):
    calls = {}
    fwd = _FakeFwd()

    def fake_open(ssh, host, port):
        calls["ssh"] = ssh
        calls["remote"] = (host, port)
        return fwd

    monkeypatch.setattr(remote_db, "_open_ssh_tunnel", fake_open)

    captured = {}

    class _Conn:
        def close(self):
            captured["closed"] = True

    def spy_sqlite(host, port, *a, **k):
        captured["host"] = host
        captured["port"] = port
        return _Conn()

    monkeypatch.setattr(remote_db, "_get_sqlite_conn", spy_sqlite)

    ssh = {"host": "bastion.example.com", "port": 22, "username": "ops", "password": "x"}
    conn = remote_db._connect("sqlite", "db.internal", 3306, "u", "p", ssh=ssh)

    # 隧道开到真实库目标
    assert calls["remote"] == ("db.internal", 3306)
    assert calls["ssh"]["host"] == "bastion.example.com"
    # 实际连接走本地转发端口
    assert captured["host"] == "127.0.0.1" and captured["port"] == 54321
    # 关连接 → 停隧道
    conn.close()
    assert captured.get("closed") is True and fwd.stopped is True


def test_connect_without_ssh_is_direct(monkeypatch):
    opened = []
    monkeypatch.setattr(remote_db, "_open_ssh_tunnel", lambda *a, **k: opened.append(1))
    captured = {}

    class _Conn:
        def close(self):
            pass

    monkeypatch.setattr(remote_db, "_get_sqlite_conn",
                        lambda host, port, *a, **k: (captured.update(host=host, port=port), _Conn())[1])
    remote_db._connect("sqlite", "db.internal", 3306, "u", "p")  # ssh=None default
    assert opened == []  # 不开隧道
    assert captured["host"] == "db.internal" and captured["port"] == 3306  # 直连


def test_ssh_config_from_ds_gating():
    class DS:
        ssh_enabled = 0
    assert remote_db.ssh_config_from_ds(DS()) is None  # 未启用 → None(路径不变)

    class DS2:
        ssh_enabled = 1
        ssh_host = "bastion"
        ssh_port = 2222
        ssh_username = "ops"
        ssh_password_encrypted = None
        ssh_private_key_encrypted = None
    cfg = remote_db.ssh_config_from_ds(DS2())
    assert cfg["host"] == "bastion" and cfg["port"] == 2222 and cfg["username"] == "ops"


def test_datasource_ssh_migration_adds_columns_idempotent():
    conn = sqlite3.connect(":memory:")
    try:
        cur = conn.cursor()
        cur.execute("CREATE TABLE datasource_config (id INTEGER PRIMARY KEY, datasource_name TEXT)")
        _ensure_schema_migration_table(cur)
        _run_datasource_ssh_migration(cur)
        cols = {r[1] for r in cur.execute("PRAGMA table_info(datasource_config)")}
        assert {"ssh_enabled", "ssh_host", "ssh_port", "ssh_username",
                "ssh_password_encrypted", "ssh_private_key_encrypted"} <= cols
        _run_datasource_ssh_migration(cur)  # idempotent
        assert cur.execute(
            "SELECT COUNT(*) FROM schema_migration WHERE migration_key = 'v6_datasource_ssh_columns'"
        ).fetchone()[0] == 1
    finally:
        conn.close()
