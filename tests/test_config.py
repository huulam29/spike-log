from spike_log import config


def test_defaults_round_trip(tmp_path):
    p = tmp_path / "c.toml"
    cfg = config.Config()
    cfg.alerts.cpu.threshold = 70
    cfg.sampling.live_interval = 3
    config.save(cfg, p)
    loaded = config.load(p)
    assert loaded.alerts.cpu.threshold == 70
    assert loaded.sampling.live_interval == 3
    assert loaded.alerts.memory.threshold == 90


def test_partial_and_bad_values_fall_back(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[alerts.cpu]\nthreshold = "high"\nduration = 5\n[unknown]\nx = 1\n')
    cfg = config.load(p)
    assert cfg.alerts.cpu.threshold == 85, "a value of the wrong type is ignored"
    assert cfg.alerts.cpu.duration == 5


def test_broken_toml_uses_defaults(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text("[[[")
    assert config.load(p).alerts.cpu.threshold == 85


def test_watcher_reloads(tmp_path):
    import os
    p = tmp_path / "c.toml"
    config.save(config.Config(), p)
    w = config.Watcher(p)
    assert not w.poll()
    cfg = config.Config()
    cfg.alerts.cpu.threshold = 50
    config.save(cfg, p)
    os.utime(p, (1, 1))
    assert w.poll()
    assert w.config.alerts.cpu.threshold == 50


def test_launcher_override(monkeypatch):
    from spike_log import paths

    monkeypatch.delenv("SPIKE_LOG_LAUNCHER", raising=False)
    assert paths.launcher() == paths.project_dir() / "spike-log"
    monkeypatch.setenv("SPIKE_LOG_LAUNCHER", "/opt/homebrew/opt/spike-log/bin/spike-log")
    assert str(paths.launcher()) == "/opt/homebrew/opt/spike-log/bin/spike-log"


def test_out_of_range_values_keep_defaults(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text("[sampling]\nlive_interval = 0\nretention_days = 0\ntop_n = 2.5\nhistory_interval = 60.0\n"
                 "[alerts.cpu]\nthreshold = nan\nduration = -5\n[alerts.memory]\nthreshold = 150\n")
    cfg = config.load(p)
    d = config.Config()
    assert cfg.sampling.live_interval == d.sampling.live_interval, "0 would be a busy loop"
    assert cfg.sampling.retention_days == d.sampling.retention_days, "0 would wipe the history"
    assert cfg.sampling.top_n == d.sampling.top_n, "a fraction broke every history write"
    assert cfg.sampling.history_interval == 60 and isinstance(cfg.sampling.history_interval, int)
    assert cfg.alerts.cpu.threshold == 85 and cfg.alerts.cpu.duration == 30
    assert cfg.alerts.memory.threshold == 90


def test_errors_reports_bad_values():
    cfg = config.Config()
    assert config.errors(cfg) == []
    cfg.sampling.live_interval = 0
    cfg.alerts.cpu.threshold = 300
    msgs = config.errors(cfg)
    assert any("Live sample interval" in m for m in msgs) and any("cpu" in m for m in msgs)


def test_cards_stay_until_dismissed_by_default_and_take_whole_seconds(tmp_path):
    p = tmp_path / "c.toml"
    assert config.load(p).alerts.card_seconds == 0
    p.write_text("[alerts]\ncard_seconds = 30\n")
    assert config.load(p).alerts.card_seconds == 30
    p.write_text("[alerts]\ncard_seconds = -5\n")
    assert config.load(p).alerts.card_seconds == 0
    cfg = config.Config()
    cfg.alerts.card_seconds = 1.5
    assert config.errors(cfg) == ["Card closes after (s) must be a whole number"]


def test_ignore_apps_round_trips_names_with_markup_and_emoji(tmp_path):
    p = tmp_path / "c.toml"
    cfg = config.Config()
    cfg.alerts.ignore_apps = ["Google Chrome", "[/]", "[bold]x", "Café 🎵", "chrome"]
    config.save(cfg, p)
    assert config.load(p).alerts.ignore_apps == cfg.alerts.ignore_apps


def test_ignore_apps_is_cleaned(tmp_path, caplog):
    p = tmp_path / "c.toml"
    p.write_text('[alerts]\nignore_apps = ["A", "B", "", "  ", "A", 5, "' + "x" * 201 + '"]\n')
    assert config.load(p).alerts.ignore_apps == ["A", "B"]
    assert len([r for r in caplog.records if "ignore_apps" in r.getMessage()]) == 1


def test_ignore_apps_wrong_type_or_too_long_is_ignored_with_one_log_line(tmp_path, caplog):
    p = tmp_path / "c.toml"
    p.write_text("[alerts]\nignore_apps = 'Chrome'\n")
    assert config.load(p).alerts.ignore_apps == []
    assert len(caplog.records) == 1
    caplog.clear()
    p.write_text("[alerts]\nignore_apps = [" + ", ".join(f'"a{i}"' for i in range(10_000)) + "]\n")
    cfg = config.load(p)
    assert cfg.alerts.ignore_apps == [] and cfg.alerts.cpu.threshold == 85
    assert len(caplog.records) == 1


def test_ignore_app_adds_once_keeps_other_edits_and_refuses_unusable(tmp_path):
    p = tmp_path / "c.toml"
    cfg = config.Config()
    cfg.alerts.cpu.threshold = 70
    cfg.alerts.ignore_apps = ["B"]
    config.save(cfg, p)
    assert config.ignore_app("A", p) and config.ignore_app("A", p)
    loaded = config.load(p)
    assert loaded.alerts.ignore_apps == ["B", "A"] and loaded.alerts.cpu.threshold == 70
    assert not config.ignore_app("  ", p) and not config.ignore_app("x" * 201, p)
    p.write_text("[[[")
    assert not config.ignore_app("C", p)
    assert p.read_text() == "[[["


def test_ignore_app_stops_at_the_limit(tmp_path):
    p = tmp_path / "c.toml"
    cfg = config.Config()
    cfg.alerts.ignore_apps = [f"a{i}" for i in range(config.MAX_NAMES)]
    config.save(cfg, p)
    assert not config.ignore_app("one more", p)
    assert len(config.load(p).alerts.ignore_apps) == config.MAX_NAMES


def test_watcher_picks_up_a_hand_edit_of_the_ignore_list(tmp_path):
    import os

    p = tmp_path / "c.toml"
    config.ignore_app("Chrome", p)
    w = config.Watcher(p)
    assert w.config.alerts.ignore_apps == ["Chrome"]
    p.write_text("[alerts]\nignore_apps = []\n")
    os.utime(p, (1, 1))
    assert w.poll() and w.config.alerts.ignore_apps == []

def test_enabled_as_a_string_is_ignored_and_the_default_kept(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[alerts.cpu]\nenabled = "no"\n[alerts.memory]\nenabled = false\n')
    cfg = config.load(p)
    assert cfg.alerts.cpu.enabled is True
    assert cfg.alerts.memory.enabled is False
