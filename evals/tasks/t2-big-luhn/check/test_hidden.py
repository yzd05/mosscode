from validators import validate_card_number, validate_order_reference


def test_more_good_numbers():
    assert validate_card_number("4012888888881881")
    assert validate_card_number("6011111111111117")
    assert validate_card_number("378282246310005")


def test_bad_numbers():
    assert not validate_card_number("4111111111111112")
    assert not validate_card_number("378282246310006")
    assert not validate_card_number("1234")


def test_other_validators_unchanged():
    assert validate_order_reference("ORD-12345")
