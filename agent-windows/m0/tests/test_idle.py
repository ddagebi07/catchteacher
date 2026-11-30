import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("probe", Path(__file__).parents[1] / "probe.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def test_idle_normal():
    assert probe.idle_ms(10_000, 4_000) == 6_000


def test_idle_tick_wraparound():
    # GetTickCount가 0xFFFFFFFF를 넘어 0으로 돌아간 경우
    assert probe.idle_ms(500, 0xFFFFFFFF - 499) == 1_000
