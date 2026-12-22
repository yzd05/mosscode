from warehouse import service


def reserve(stock, request):
    return service.reserve(stock, request["sku"], request["qty"], request["unit"])
