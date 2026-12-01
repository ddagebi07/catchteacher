from catchteacher_agent import config




def test_guide_seen_defaults_false_and_persists(tmp_path):
    s = config.load(tmp_path)
    assert s.guide_seen is False
    s.guide_seen = True
    config.save(s, tmp_path)
    assert config.load(tmp_path).guide_seen is True


def test_autostart_default_on():
    assert config.Settings().autostart is True
