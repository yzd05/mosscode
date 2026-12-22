from shop.service import price_cart


def quote(cart):
    result = price_cart(cart["lines"], cart["region"])
    return {key: str(value) for key, value in result.items()}
