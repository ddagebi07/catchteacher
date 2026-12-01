import gen_theme


def test_theme_is_in_sync_with_tokens_css():
    """tokens.css를 바꾸고 gen_theme.py를 다시 실행하지 않으면 실패한다."""
    expected = gen_theme.render(gen_theme.TOKENS.read_text(encoding="utf-8"))
    assert gen_theme.OUT.read_text(encoding="utf-8") == expected


def test_dark_overrides_light():
    from catchteacher_agent import theme

    assert theme.DARK["primary"] != theme.LIGHT["primary"]
    assert theme.DARK["on-primary"] == theme.LIGHT["on-primary"]  # 어둡게에 없는 값은 밝게 값
