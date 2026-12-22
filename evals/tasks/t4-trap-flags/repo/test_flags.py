from flags import parse_flag


def test_false_word():
    assert parse_flag("false") is False


def test_on_word():
    assert parse_flag("On") is True
