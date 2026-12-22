import re

_PATTERN_ORDER_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,11}")
_PATTERN_ORDER_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,12}")
_PATTERN_ORDER_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,13}")
_PATTERN_ORDER_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,14}")
_PATTERN_ORDER_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,15}")
_PATTERN_ORDER_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,16}")
_PATTERN_ORDER_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,17}")
_PATTERN_ORDER_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,18}")
_PATTERN_ORDER_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,19}")
_PATTERN_ORDER_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,11}")
_PATTERN_ORDER_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,12}")
_PATTERN_ORDER_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,13}")
_PATTERN_INVOICE_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,14}")
_PATTERN_INVOICE_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,15}")
_PATTERN_INVOICE_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,16}")
_PATTERN_INVOICE_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,17}")
_PATTERN_INVOICE_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,18}")
_PATTERN_INVOICE_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,19}")
_PATTERN_INVOICE_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,11}")
_PATTERN_INVOICE_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,12}")
_PATTERN_INVOICE_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,13}")
_PATTERN_INVOICE_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,14}")
_PATTERN_INVOICE_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,15}")
_PATTERN_INVOICE_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,16}")
_PATTERN_CUSTOMER_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,17}")
_PATTERN_CUSTOMER_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,18}")
_PATTERN_CUSTOMER_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,19}")
_PATTERN_CUSTOMER_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,11}")
_PATTERN_CUSTOMER_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,12}")
_PATTERN_CUSTOMER_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,13}")
_PATTERN_CUSTOMER_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,14}")
_PATTERN_CUSTOMER_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,15}")
_PATTERN_CUSTOMER_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,16}")
_PATTERN_CUSTOMER_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,17}")
_PATTERN_CUSTOMER_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,18}")
_PATTERN_CUSTOMER_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,19}")
_PATTERN_SHIPMENT_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,11}")
_PATTERN_SHIPMENT_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,12}")
_PATTERN_SHIPMENT_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,13}")
_PATTERN_SHIPMENT_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,14}")
_PATTERN_SHIPMENT_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,15}")
_PATTERN_SHIPMENT_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,16}")
_PATTERN_SHIPMENT_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,17}")
_PATTERN_SHIPMENT_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,18}")
_PATTERN_SHIPMENT_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,19}")
_PATTERN_SHIPMENT_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,11}")
_PATTERN_SHIPMENT_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,12}")
_PATTERN_SHIPMENT_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,13}")
_PATTERN_WAREHOUSE_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,14}")
_PATTERN_WAREHOUSE_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,15}")
_PATTERN_WAREHOUSE_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,16}")
_PATTERN_WAREHOUSE_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,17}")
_PATTERN_WAREHOUSE_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,18}")
_PATTERN_WAREHOUSE_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,19}")
_PATTERN_WAREHOUSE_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,11}")
_PATTERN_WAREHOUSE_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,12}")
_PATTERN_WAREHOUSE_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,13}")
_PATTERN_WAREHOUSE_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,14}")
_PATTERN_WAREHOUSE_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,15}")
_PATTERN_WAREHOUSE_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,16}")
_PATTERN_SUPPLIER_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,17}")
_PATTERN_SUPPLIER_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,18}")
_PATTERN_SUPPLIER_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,19}")
_PATTERN_SUPPLIER_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,11}")
_PATTERN_SUPPLIER_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,12}")
_PATTERN_SUPPLIER_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,13}")
_PATTERN_SUPPLIER_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,14}")
_PATTERN_SUPPLIER_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,15}")
_PATTERN_SUPPLIER_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,16}")
_PATTERN_SUPPLIER_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,17}")
_PATTERN_SUPPLIER_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,18}")
_PATTERN_SUPPLIER_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,19}")
_PATTERN_RETURN_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,11}")
_PATTERN_RETURN_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,12}")
_PATTERN_RETURN_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,13}")
_PATTERN_RETURN_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,14}")
_PATTERN_RETURN_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,15}")
_PATTERN_RETURN_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,16}")
_PATTERN_RETURN_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,17}")
_PATTERN_RETURN_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,18}")
_PATTERN_RETURN_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,19}")
_PATTERN_RETURN_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,11}")
_PATTERN_RETURN_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,12}")
_PATTERN_RETURN_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,13}")
_PATTERN_PAYMENT_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,14}")
_PATTERN_PAYMENT_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,15}")
_PATTERN_PAYMENT_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,16}")
_PATTERN_PAYMENT_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,17}")
_PATTERN_PAYMENT_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,18}")
_PATTERN_PAYMENT_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,19}")
_PATTERN_PAYMENT_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,11}")
_PATTERN_PAYMENT_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,12}")
_PATTERN_PAYMENT_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,13}")
_PATTERN_PAYMENT_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,14}")
_PATTERN_PAYMENT_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,15}")
_PATTERN_PAYMENT_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,16}")
_PATTERN_REFUND_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,17}")
_PATTERN_REFUND_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,18}")
_PATTERN_REFUND_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,19}")
_PATTERN_REFUND_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,11}")
_PATTERN_REFUND_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,12}")
_PATTERN_REFUND_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,13}")
_PATTERN_REFUND_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,14}")
_PATTERN_REFUND_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,15}")
_PATTERN_REFUND_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,16}")
_PATTERN_REFUND_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,17}")
_PATTERN_REFUND_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,18}")
_PATTERN_REFUND_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,19}")
_PATTERN_ACCOUNT_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,11}")
_PATTERN_ACCOUNT_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,12}")
_PATTERN_ACCOUNT_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,13}")
_PATTERN_ACCOUNT_LABEL = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,14}")
_PATTERN_ACCOUNT_HANDLE = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,15}")
_PATTERN_ACCOUNT_TAG = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,16}")
_PATTERN_ACCOUNT_ALIAS = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,17}")
_PATTERN_ACCOUNT_SLUG = re.compile(r"[A-Z0-9][A-Z0-9_-]{3,18}")
_PATTERN_ACCOUNT_KEY = re.compile(r"[A-Z0-9][A-Z0-9_-]{4,19}")
_PATTERN_ACCOUNT_BATCH = re.compile(r"[A-Z0-9][A-Z0-9_-]{5,11}")
_PATTERN_ACCOUNT_LOT = re.compile(r"[A-Z0-9][A-Z0-9_-]{6,12}")
_PATTERN_ACCOUNT_TICKET = re.compile(r"[A-Z0-9][A-Z0-9_-]{7,13}")


def validate_order_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_REFERENCE.fullmatch(candidate))


def validate_order_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_CODE.fullmatch(candidate))


def validate_order_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_TOKEN.fullmatch(candidate))


def validate_order_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_LABEL.fullmatch(candidate))


def validate_order_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_HANDLE.fullmatch(candidate))


def validate_order_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_TAG.fullmatch(candidate))


def validate_order_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_ALIAS.fullmatch(candidate))


def validate_order_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_SLUG.fullmatch(candidate))


def validate_order_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_KEY.fullmatch(candidate))


def validate_order_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_BATCH.fullmatch(candidate))


def validate_order_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_LOT.fullmatch(candidate))


def validate_order_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ORDER_TICKET.fullmatch(candidate))


def validate_invoice_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_REFERENCE.fullmatch(candidate))


def validate_invoice_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_CODE.fullmatch(candidate))


def validate_invoice_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_TOKEN.fullmatch(candidate))


def validate_invoice_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_LABEL.fullmatch(candidate))


def validate_invoice_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_HANDLE.fullmatch(candidate))


def validate_invoice_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_TAG.fullmatch(candidate))


def validate_invoice_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_ALIAS.fullmatch(candidate))


def validate_invoice_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_SLUG.fullmatch(candidate))


def validate_invoice_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_KEY.fullmatch(candidate))


def validate_invoice_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_BATCH.fullmatch(candidate))


def validate_invoice_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_LOT.fullmatch(candidate))


def validate_invoice_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_INVOICE_TICKET.fullmatch(candidate))


def validate_customer_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_REFERENCE.fullmatch(candidate))


def validate_customer_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_CODE.fullmatch(candidate))


def validate_customer_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_TOKEN.fullmatch(candidate))


def validate_customer_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_LABEL.fullmatch(candidate))


def validate_customer_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_HANDLE.fullmatch(candidate))


def validate_customer_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_TAG.fullmatch(candidate))


def validate_customer_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_ALIAS.fullmatch(candidate))


def validate_customer_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_SLUG.fullmatch(candidate))


def validate_customer_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_KEY.fullmatch(candidate))


def validate_customer_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_BATCH.fullmatch(candidate))


def validate_customer_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_LOT.fullmatch(candidate))


def validate_customer_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_CUSTOMER_TICKET.fullmatch(candidate))


def validate_shipment_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_REFERENCE.fullmatch(candidate))


def validate_shipment_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_CODE.fullmatch(candidate))


def validate_shipment_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_TOKEN.fullmatch(candidate))


def validate_shipment_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_LABEL.fullmatch(candidate))


def validate_shipment_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_HANDLE.fullmatch(candidate))


def validate_shipment_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_TAG.fullmatch(candidate))


def validate_shipment_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_ALIAS.fullmatch(candidate))


def validate_shipment_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_SLUG.fullmatch(candidate))


def validate_shipment_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_KEY.fullmatch(candidate))


def validate_shipment_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_BATCH.fullmatch(candidate))


def validate_shipment_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_LOT.fullmatch(candidate))


def validate_shipment_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SHIPMENT_TICKET.fullmatch(candidate))


def validate_warehouse_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_REFERENCE.fullmatch(candidate))


def validate_warehouse_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_CODE.fullmatch(candidate))


def validate_warehouse_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_TOKEN.fullmatch(candidate))


def validate_warehouse_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_LABEL.fullmatch(candidate))


def validate_warehouse_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_HANDLE.fullmatch(candidate))


def validate_warehouse_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_TAG.fullmatch(candidate))


def validate_warehouse_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_ALIAS.fullmatch(candidate))


def validate_warehouse_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_SLUG.fullmatch(candidate))


def validate_warehouse_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_KEY.fullmatch(candidate))


def validate_warehouse_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_BATCH.fullmatch(candidate))


def validate_warehouse_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_LOT.fullmatch(candidate))


def validate_warehouse_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_WAREHOUSE_TICKET.fullmatch(candidate))


def luhn_valid(number):
    digits = [int(ch) for ch in number if ch.isdigit()]
    if len(digits) < 12:
        return False
    total = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def validate_card_number(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    compact = value.replace(" ", "").replace("-", "")
    if not compact.isdigit():
        return False
    return luhn_valid(compact)


def validate_supplier_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_REFERENCE.fullmatch(candidate))


def validate_supplier_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_CODE.fullmatch(candidate))


def validate_supplier_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_TOKEN.fullmatch(candidate))


def validate_supplier_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_LABEL.fullmatch(candidate))


def validate_supplier_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_HANDLE.fullmatch(candidate))


def validate_supplier_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_TAG.fullmatch(candidate))


def validate_supplier_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_ALIAS.fullmatch(candidate))


def validate_supplier_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_SLUG.fullmatch(candidate))


def validate_supplier_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_KEY.fullmatch(candidate))


def validate_supplier_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_BATCH.fullmatch(candidate))


def validate_supplier_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_LOT.fullmatch(candidate))


def validate_supplier_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_SUPPLIER_TICKET.fullmatch(candidate))


def validate_return_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_REFERENCE.fullmatch(candidate))


def validate_return_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_CODE.fullmatch(candidate))


def validate_return_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_TOKEN.fullmatch(candidate))


def validate_return_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_LABEL.fullmatch(candidate))


def validate_return_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_HANDLE.fullmatch(candidate))


def validate_return_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_TAG.fullmatch(candidate))


def validate_return_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_ALIAS.fullmatch(candidate))


def validate_return_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_SLUG.fullmatch(candidate))


def validate_return_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_KEY.fullmatch(candidate))


def validate_return_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_BATCH.fullmatch(candidate))


def validate_return_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_LOT.fullmatch(candidate))


def validate_return_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_RETURN_TICKET.fullmatch(candidate))


def validate_payment_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_REFERENCE.fullmatch(candidate))


def validate_payment_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_CODE.fullmatch(candidate))


def validate_payment_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_TOKEN.fullmatch(candidate))


def validate_payment_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_LABEL.fullmatch(candidate))


def validate_payment_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_HANDLE.fullmatch(candidate))


def validate_payment_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_TAG.fullmatch(candidate))


def validate_payment_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_ALIAS.fullmatch(candidate))


def validate_payment_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_SLUG.fullmatch(candidate))


def validate_payment_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_KEY.fullmatch(candidate))


def validate_payment_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_BATCH.fullmatch(candidate))


def validate_payment_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_LOT.fullmatch(candidate))


def validate_payment_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_PAYMENT_TICKET.fullmatch(candidate))


def validate_refund_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_REFERENCE.fullmatch(candidate))


def validate_refund_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_CODE.fullmatch(candidate))


def validate_refund_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_TOKEN.fullmatch(candidate))


def validate_refund_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_LABEL.fullmatch(candidate))


def validate_refund_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_HANDLE.fullmatch(candidate))


def validate_refund_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_TAG.fullmatch(candidate))


def validate_refund_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_ALIAS.fullmatch(candidate))


def validate_refund_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_SLUG.fullmatch(candidate))


def validate_refund_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_KEY.fullmatch(candidate))


def validate_refund_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_BATCH.fullmatch(candidate))


def validate_refund_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_LOT.fullmatch(candidate))


def validate_refund_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_REFUND_TICKET.fullmatch(candidate))


def validate_account_reference(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_REFERENCE.fullmatch(candidate))


def validate_account_code(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_CODE.fullmatch(candidate))


def validate_account_token(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_TOKEN.fullmatch(candidate))


def validate_account_label(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 15:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_LABEL.fullmatch(candidate))


def validate_account_handle(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 16:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_HANDLE.fullmatch(candidate))


def validate_account_tag(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 17:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_TAG.fullmatch(candidate))


def validate_account_alias(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 18:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_ALIAS.fullmatch(candidate))


def validate_account_slug(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 4 <= len(candidate) <= 19:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_SLUG.fullmatch(candidate))


def validate_account_key(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 5 <= len(candidate) <= 20:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_KEY.fullmatch(candidate))


def validate_account_batch(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 6 <= len(candidate) <= 12:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_BATCH.fullmatch(candidate))


def validate_account_lot(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 7 <= len(candidate) <= 13:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_LOT.fullmatch(candidate))


def validate_account_ticket(value):
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    candidate = value.strip().upper()
    if not 8 <= len(candidate) <= 14:
        return False
    if candidate.startswith("-") or candidate.endswith("-"):
        return False
    if "--" in candidate:
        return False
    return bool(_PATTERN_ACCOUNT_TICKET.fullmatch(candidate))
