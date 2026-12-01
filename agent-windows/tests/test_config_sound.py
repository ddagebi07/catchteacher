import wave
from datetime import date
from io import BytesIO

from catchteacher_agent import config
from catchteacher_agent.sound import chime_wav, ensure_chime


def test_settings_roundtrip_and_seen_resets_next_day(appdata):
    s = config.load()
    assert s.sound is True
    s.mark_seen(date(2026, 12, 1), {"a", "b"})
    s.sound = False
    config.save(s)
    s2 = config.load()
    assert s2.sound is False
    assert s2.seen_for_today(date(2026, 12, 1)) == {"a", "b"}
    assert s2.seen_for_today(date(2026, 12, 2)) == frozenset()
    s2.mark_seen(date(2026, 12, 2), {"c"})
    assert s2.seen_missed == ["c"]


def test_broken_settings_file_falls_back(appdata):
    config.settings_path().write_text("{not json", encoding="utf-8")
    assert config.load().sound is True


def test_chime_is_valid_wav(appdata):
    with wave.open(BytesIO(chime_wav())) as w:
        assert w.getnchannels() == 1 and w.getframerate() == 22050 and w.getnframes() > 5000
    p = ensure_chime(config.app_dir())
    assert p.read_bytes() == chime_wav()
