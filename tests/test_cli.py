from spike_log import cli, paths


def damage_history():
    paths.db_file().parent.mkdir(parents=True, exist_ok=True)
    paths.db_file().write_bytes(b"not a database" * 1000)


def test_status_reports_a_damaged_history_file(capsys):
    damage_history()
    assert cli.status() == 0
    assert "damaged" in capsys.readouterr().out


def test_cleanup_reports_a_damaged_history_file_without_a_traceback(capsys):
    damage_history()
    assert cli.cleanup() == 1
    err = capsys.readouterr().err
    assert "damaged" in err and "Traceback" not in err
    assert paths.db_file().read_bytes().startswith(b"not a database")


def test_status_names_the_stat_collector(capsys):
    assert cli.status() == 0
    assert "Stat Collector: stopped" in capsys.readouterr().out
