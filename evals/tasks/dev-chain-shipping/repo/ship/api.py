from ship.service import shipping_cost


def quote(order):
    return {"postcode": order["postcode"], "shipping": shipping_cost(order["postcode"], order["weight"])}
