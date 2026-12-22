from validators import validate_card_number


def test_known_good_card_numbers():
    assert validate_card_number("4111 1111 1111 1111")
    assert validate_card_number("5555-5555-5555-4444")
