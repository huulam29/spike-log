import plistlib
import sqlite3
import stat
import subprocess
from types import SimpleNamespace

import pytest

from spike_log import cli, control, doctor, paths, store


def snapshot(root):
    return sorted((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*"))


@pytest.fixture(autouse=True)
def fakes(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "HOME", tmp_path / "home")
    monkeypatch.setattr(control, "is_running", lambda: False)
    tools = tmp_path / "tools"
    (tools / "usr" / "bin").mkdir(parents=True)
    (tools / "usr" / "bin" / "git").write_text("")
    calls = []

    def run(args):
        calls.append(args)
        if args[0] == "xcode-select":
            return SimpleNamespace(returncode=0, stdout=f"{tools}\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(doctor, "_run", run)
    monkeypatch.setattr(
        doctor, "_stat", lambda p: SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | stat.S_ISUID | 0o755)
    )
    return SimpleNamespace(tools=tools, calls=calls)


def launcher(tmp_path, monkeypatch, executable=True):
    path = tmp_path / "bin" / "spike-log"
    path.parent.mkdir(exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755 if executable else 0o644)
    monkeypatch.setenv("SPIKE_LOG_LAUNCHER", str(path))
    return path


def write_plist(program):
    paths.agent_plist().parent.mkdir(parents=True, exist_ok=True)
    with paths.agent_plist().open("wb") as fh:
        plistlib.dump({"ProgramArguments": [str(program), "daemon"]}, fh)


def make_db(version=store.SCHEMA_VERSION, ts=None):
    paths.db_file().parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(paths.db_file())
    db.execute("CREATE TABLE samples(ts REAL)")
    if ts is not None:
        db.execute("INSERT INTO samples VALUES(?)", (ts,))
    db.execute(f"PRAGMA user_version={version}")
    db.commit()
    db.close()


def test_agent_info_without_plist():
    assert doctor.check_agent()[0] == doctor.INFO


def test_agent_ok(tmp_path, monkeypatch):
    write_plist(launcher(tmp_path, monkeypatch))
    status, message, _ = doctor.check_agent()
    assert status == doctor.OK and "loaded" in message


def test_agent_fails_when_the_program_is_gone(tmp_path, monkeypatch):
    launcher(tmp_path, monkeypatch)
    write_plist("/opt/homebrew/Cellar/spike-log/0.1/bin/spike-log")
    status, message, fix = doctor.check_agent()
    assert status == doctor.FAIL and "Cellar" in message and "install-agent" in fix


def test_agent_fails_when_not_executable(tmp_path, monkeypatch):
    write_plist(launcher(tmp_path, monkeypatch, executable=False))
    status, message, _ = doctor.check_agent()
    assert status == doctor.FAIL and "not executable" in message


def test_agent_warns_when_it_is_not_the_current_launcher(tmp_path, monkeypatch):
    launcher(tmp_path, monkeypatch)
    other = tmp_path / "other"
    other.write_text("")
    other.chmod(0o755)
    write_plist(other)
    assert doctor.check_agent()[0] == doctor.WARN


def test_agent_warns_when_not_loaded(tmp_path, monkeypatch):
    write_plist(launcher(tmp_path, monkeypatch))
    monkeypatch.setattr(doctor, "_run", lambda args: SimpleNamespace(returncode=113, stdout="", stderr=""))
    status, message, _ = doctor.check_agent()
    assert status == doctor.WARN and "not loaded" in message


def test_agent_warns_when_launchctl_cannot_run(tmp_path, monkeypatch):
    write_plist(launcher(tmp_path, monkeypatch))

    def boom(args):
        raise subprocess.TimeoutExpired(args, 5)

    monkeypatch.setattr(doctor, "_run", boom)
    assert doctor.check_agent()[0] == doctor.WARN


def test_agent_fails_on_an_unreadable_plist():
    paths.agent_plist().parent.mkdir(parents=True)
    paths.agent_plist().write_text("not a plist")
    assert doctor.check_agent()[0] == doctor.FAIL


def test_ps_ok():
    assert doctor.check_ps()[0] == doctor.OK


def test_ps_warns_without_the_setuid_bit(monkeypatch):
    monkeypatch.setattr(doctor, "_stat", lambda p: SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o755))
    status, message, fix = doctor.check_ps()
    assert status == doctor.WARN and "WindowServer" in message and "system_processes" in fix


def test_ps_info_when_system_processes_are_off(monkeypatch):
    monkeypatch.setattr(doctor, "_stat", lambda p: SimpleNamespace(st_uid=501, st_mode=stat.S_IFREG | 0o755))
    monkeypatch.setattr(doctor, "_sampling_off", lambda: True)
    assert doctor.check_ps()[0] == doctor.INFO


def test_ps_missing_file_warns(monkeypatch):
    def gone(path):
        raise FileNotFoundError

    monkeypatch.setattr(doctor, "_stat", gone)
    assert doctor.check_ps()[0] == doctor.WARN


def test_database_info_when_missing():
    assert doctor.check_database()[0] == doctor.INFO


def test_database_ok_for_an_empty_file():
    paths.db_file().parent.mkdir(parents=True)
    paths.db_file().write_bytes(b"")
    assert doctor.check_database()[0] == doctor.OK


def test_database_ok_shows_sizes():
    make_db(ts=1.0)
    status, message, _ = doctor.check_database()
    assert status == doctor.OK and "MB" in message and "write-ahead log" in message


def test_database_damaged_names_the_stat_collector():
    paths.db_file().parent.mkdir(parents=True)
    paths.db_file().write_bytes(b"not a database" * 1000)
    status, message, fix = doctor.check_database()
    assert status == doctor.FAIL and "damaged" in message and "sets it aside" in fix


def test_database_with_a_corrupt_page_is_damaged():
    paths.db_file().parent.mkdir(parents=True)
    db = sqlite3.connect(paths.db_file())
    db.execute("CREATE TABLE samples(ts REAL, pad TEXT)")
    db.execute("CREATE INDEX i ON samples(pad)")
    db.executemany("INSERT INTO samples VALUES(?,?)", [(i, "x" * 200) for i in range(500)])
    db.commit()
    db.close()
    raw = bytearray(paths.db_file().read_bytes())
    page = 4096
    for i in range(2 * page, 3 * page, 7):
        raw[i] = 0xFF
    paths.db_file().write_bytes(bytes(raw))
    assert doctor.check_database()[0] == doctor.FAIL


def test_database_locked_is_busy_not_damaged(monkeypatch):
    make_db()
    monkeypatch.setattr(doctor, "BUSY_TIMEOUT", 0.05)
    db = sqlite3.connect(paths.db_file(), isolation_level=None)
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("BEGIN EXCLUSIVE")
    try:
        status, message, fix = doctor.check_database()
    finally:
        db.execute("ROLLBACK")
        db.close()
    assert status == doctor.WARN and "busy" in message and "again" in fix


def test_database_from_a_newer_version_warns():
    make_db(version=store.SCHEMA_VERSION + 1)
    status, message, _ = doctor.check_database()
    assert status == doctor.WARN and "newer" in message


def test_database_stale_samples_warn_only_while_running(monkeypatch):
    import time

    make_db(ts=time.time() - 3600)
    assert doctor.check_database()[0] == doctor.OK
    monkeypatch.setattr(control, "is_running", lambda: True)
    status, message, _ = doctor.check_database()
    assert status == doctor.WARN and "newest sample" in message


def test_database_fresh_samples_ok_while_running(monkeypatch):
    import time

    make_db(ts=time.time())
    monkeypatch.setattr(control, "is_running", lambda: True)
    assert doctor.check_database()[0] == doctor.OK


def test_database_check_changes_nothing(tmp_path):
    make_db(ts=1.0)
    before = snapshot(paths.data_dir())
    doctor.check_database()
    assert snapshot(paths.data_dir()) == before


def test_database_check_creates_nothing_without_a_database(tmp_path):
    doctor.run_checks()
    assert not paths.data_dir().exists()
    assert not paths.config_dir().exists()


def test_tools_ok(fakes):
    assert doctor.check_command_line_tools()[0] == doctor.OK


def test_tools_fail_when_not_installed(monkeypatch):
    monkeypatch.setattr(doctor, "_run", lambda args: SimpleNamespace(returncode=2, stdout="", stderr="error"))
    status, _, fix = doctor.check_command_line_tools()
    assert status == doctor.FAIL and "xcode-select --install" in fix


def test_tools_fail_when_the_folder_is_missing(monkeypatch, tmp_path):
    missing = SimpleNamespace(returncode=0, stdout=f"{tmp_path}/nope\n", stderr="")
    monkeypatch.setattr(doctor, "_run", lambda args: missing)
    assert doctor.check_command_line_tools()[0] == doctor.FAIL


def test_tools_fail_without_git(fakes):
    (fakes.tools / "usr" / "bin" / "git").unlink()
    status, message, _ = doctor.check_command_line_tools()
    assert status == doctor.FAIL and "git" in message


def test_one_failing_check_does_not_hide_the_others(monkeypatch, capsys):
    def boom():
        raise RuntimeError("boom")

    monkeypatch.setattr(doctor, "CHECKS", [("Agent", boom), ("System processes", doctor.check_ps)])
    assert doctor.run() == 1
    out = capsys.readouterr().out
    assert "fail  Agent: the check itself failed (RuntimeError: boom)" in out
    assert "ok    System processes" in out


def test_quiet_mac_exits_zero_with_ok_and_info_only(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "_stat", lambda p: SimpleNamespace(st_uid=501, st_mode=stat.S_IFREG | 0o755))
    cfg = paths.config_file()
    cfg.parent.mkdir(parents=True)
    cfg.write_text("[sampling]\nsystem_processes = false\n")
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "warn  " not in out and "fail  " not in out
    assert out.strip().splitlines()[-1] == "4 checks: 1 ok, 0 warn, 0 fail, 3 info"


def test_a_failure_exits_one_and_a_warning_exits_zero(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "CHECKS", [("A", lambda: (doctor.WARN, "careful", "do this"))])
    assert doctor.run() == 0
    out = capsys.readouterr().out
    assert "warn  A: careful\n      Fix: do this\n1 checks: 0 ok, 1 warn, 0 fail, 0 info" in out
    monkeypatch.setattr(doctor, "CHECKS", [("A", lambda: (doctor.FAIL, "broken", "fix it"))])
    assert doctor.run() == 1


def test_output_is_plain_text_as_written(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "CHECKS", [("A [b]x[/]", lambda: (doctor.INFO, "/tmp/My [Dir]/x", ""))])
    doctor.run()
    out = capsys.readouterr().out
    assert "A [b]x[/]: /tmp/My [Dir]/x" in out and "\x1b" not in out


def test_never_starts_anything_or_uses_the_network(fakes):
    doctor.run_checks()
    assert {c[0] for c in fakes.calls} <= {"launchctl", "xcode-select"}
    assert all(c[1] in ("print", "-p") for c in fakes.calls)


def test_doctor_is_a_subcommand(monkeypatch):
    monkeypatch.setattr(doctor, "run", lambda: 7)
    assert cli.main(["doctor"]) == 7


def test_database_in_write_ahead_mode_leaves_no_side_files():
    paths.db_file().parent.mkdir(parents=True)
    db = sqlite3.connect(paths.db_file())
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE samples(ts REAL)")
    db.commit()
    db.close()
    before = snapshot(paths.data_dir())
    assert doctor.check_database()[0] == doctor.OK
    assert snapshot(paths.data_dir()) == before


def test_database_in_write_ahead_mode_in_use_is_read_with_its_log():
    paths.db_file().parent.mkdir(parents=True)
    writer = sqlite3.connect(paths.db_file())
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("CREATE TABLE samples(ts REAL)")
    writer.execute("INSERT INTO samples VALUES(1)")
    writer.commit()
    try:
        status, message, _ = doctor.check_database()
    finally:
        writer.close()
    assert status == doctor.OK and "write-ahead log" in message
