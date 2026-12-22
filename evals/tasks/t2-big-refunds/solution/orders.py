MAX_NOTE = 280


def _record(order, event, **fields):
    order.setdefault("history", []).append({"event": event, **fields})


def _require_state(order, allowed):
    if order["status"] not in allowed:
        raise ValueError(f"cannot apply event in state {order['status']}")


def _find_line(order, sku):
    for line in order["lines"]:
        if line["sku"] == sku:
            return line
    raise KeyError(sku)


def line_total(line):
    gross = line["price"] * line["qty"]
    return round(gross * (1 - line.get("discount_pct", 0) / 100), 2)


def handle_confirm(order, **payload):
    _require_state(order, ["new"])
    previous = order["status"]
    order["status"] = "confirm_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "confirm", previous=previous, note=note)
    return order["status"]


def handle_authorize(order, **payload):
    _require_state(order, ["confirm_done", "new"])
    previous = order["status"]
    order["status"] = "authorize_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "authorize", previous=previous, note=note)
    return order["status"]


def handle_capture(order, **payload):
    _require_state(order, ["authorize_done", "new"])
    previous = order["status"]
    order["status"] = "capture_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "capture", previous=previous, note=note)
    return order["status"]


def handle_pick(order, **payload):
    _require_state(order, ["capture_done", "new"])
    previous = order["status"]
    order["status"] = "pick_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "pick", previous=previous, note=note)
    return order["status"]


def handle_pack(order, **payload):
    _require_state(order, ["new", "pick_done"])
    previous = order["status"]
    order["status"] = "pack_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "pack", previous=previous, note=note)
    return order["status"]


def handle_label(order, **payload):
    _require_state(order, ["new", "pack_done"])
    previous = order["status"]
    order["status"] = "label_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "label", previous=previous, note=note)
    return order["status"]


def handle_dispatch(order, **payload):
    _require_state(order, ["label_done", "new"])
    previous = order["status"]
    order["status"] = "dispatch_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "dispatch", previous=previous, note=note)
    return order["status"]


def handle_ship(order, **payload):
    _require_state(order, ["dispatch_done", "new"])
    previous = order["status"]
    order["status"] = "ship_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "ship", previous=previous, note=note)
    return order["status"]


def handle_deliver(order, **payload):
    _require_state(order, ["new", "ship_done"])
    previous = order["status"]
    order["status"] = "deliver_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "deliver", previous=previous, note=note)
    return order["status"]


def handle_sign(order, **payload):
    _require_state(order, ["deliver_done", "new"])
    previous = order["status"]
    order["status"] = "sign_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "sign", previous=previous, note=note)
    return order["status"]


def handle_hold(order, **payload):
    _require_state(order, ["new", "sign_done"])
    previous = order["status"]
    order["status"] = "hold_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "hold", previous=previous, note=note)
    return order["status"]


def handle_release(order, **payload):
    _require_state(order, ["hold_done", "new"])
    previous = order["status"]
    order["status"] = "release_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "release", previous=previous, note=note)
    return order["status"]


def handle_escalate(order, **payload):
    _require_state(order, ["new", "release_done"])
    previous = order["status"]
    order["status"] = "escalate_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "escalate", previous=previous, note=note)
    return order["status"]


def handle_flag(order, **payload):
    _require_state(order, ["escalate_done", "new"])
    previous = order["status"]
    order["status"] = "flag_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "flag", previous=previous, note=note)
    return order["status"]


def handle_unflag(order, **payload):
    _require_state(order, ["flag_done", "new"])
    previous = order["status"]
    order["status"] = "unflag_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "unflag", previous=previous, note=note)
    return order["status"]


def handle_assign(order, **payload):
    _require_state(order, ["new", "unflag_done"])
    previous = order["status"]
    order["status"] = "assign_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "assign", previous=previous, note=note)
    return order["status"]


def handle_reassign(order, **payload):
    _require_state(order, ["assign_done", "new"])
    previous = order["status"]
    order["status"] = "reassign_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "reassign", previous=previous, note=note)
    return order["status"]


def handle_prioritize(order, **payload):
    _require_state(order, ["new", "reassign_done"])
    previous = order["status"]
    order["status"] = "prioritize_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "prioritize", previous=previous, note=note)
    return order["status"]


def handle_deprioritize(order, **payload):
    _require_state(order, ["new", "prioritize_done"])
    previous = order["status"]
    order["status"] = "deprioritize_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "deprioritize", previous=previous, note=note)
    return order["status"]


def handle_split(order, **payload):
    _require_state(order, ["deprioritize_done", "new"])
    previous = order["status"]
    order["status"] = "split_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "split", previous=previous, note=note)
    return order["status"]


def handle_merge(order, **payload):
    _require_state(order, ["new", "split_done"])
    previous = order["status"]
    order["status"] = "merge_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "merge", previous=previous, note=note)
    return order["status"]


def handle_reserve(order, **payload):
    _require_state(order, ["merge_done", "new"])
    previous = order["status"]
    order["status"] = "reserve_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "reserve", previous=previous, note=note)
    return order["status"]


def handle_unreserve(order, **payload):
    _require_state(order, ["new", "reserve_done"])
    previous = order["status"]
    order["status"] = "unreserve_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "unreserve", previous=previous, note=note)
    return order["status"]


def handle_backorder(order, **payload):
    _require_state(order, ["new", "unreserve_done"])
    previous = order["status"]
    order["status"] = "backorder_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "backorder", previous=previous, note=note)
    return order["status"]


def handle_restock(order, **payload):
    _require_state(order, ["backorder_done", "new"])
    previous = order["status"]
    order["status"] = "restock_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "restock", previous=previous, note=note)
    return order["status"]


def handle_inspect(order, **payload):
    _require_state(order, ["new", "restock_done"])
    previous = order["status"]
    order["status"] = "inspect_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "inspect", previous=previous, note=note)
    return order["status"]


def handle_approve(order, **payload):
    _require_state(order, ["inspect_done", "new"])
    previous = order["status"]
    order["status"] = "approve_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "approve", previous=previous, note=note)
    return order["status"]


def handle_reject(order, **payload):
    _require_state(order, ["approve_done", "new"])
    previous = order["status"]
    order["status"] = "reject_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "reject", previous=previous, note=note)
    return order["status"]


def handle_archive(order, **payload):
    _require_state(order, ["new", "reject_done"])
    previous = order["status"]
    order["status"] = "archive_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "archive", previous=previous, note=note)
    return order["status"]


def handle_restore(order, **payload):
    _require_state(order, ["archive_done", "new"])
    previous = order["status"]
    order["status"] = "restore_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "restore", previous=previous, note=note)
    return order["status"]


def handle_partial_refund(order, sku, qty):
    line = _find_line(order, sku)
    if qty <= 0 or qty > line["qty"] - line.get("refunded_qty", 0):
        raise ValueError("refund exceeds purchased quantity")
    amount = round(line["price"] * qty * (1 - line.get("discount_pct", 0) / 100), 2)
    line["refunded_qty"] = line.get("refunded_qty", 0) + qty
    order["refunded"] = round(order.get("refunded", 0) + amount, 2)
    _record(order, "partial_refund", sku=sku, qty=qty, amount=amount)
    return amount


def handle_notify(order, **payload):
    _require_state(order, ["new", "restore_done"])
    previous = order["status"]
    order["status"] = "notify_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "notify", previous=previous, note=note)
    return order["status"]


def handle_remind(order, **payload):
    _require_state(order, ["new", "notify_done"])
    previous = order["status"]
    order["status"] = "remind_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "remind", previous=previous, note=note)
    return order["status"]


def handle_schedule(order, **payload):
    _require_state(order, ["new", "remind_done"])
    previous = order["status"]
    order["status"] = "schedule_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "schedule", previous=previous, note=note)
    return order["status"]


def handle_reschedule(order, **payload):
    _require_state(order, ["new", "schedule_done"])
    previous = order["status"]
    order["status"] = "reschedule_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "reschedule", previous=previous, note=note)
    return order["status"]


def handle_cancel(order, **payload):
    _require_state(order, ["new", "reschedule_done"])
    previous = order["status"]
    order["status"] = "cancel_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "cancel", previous=previous, note=note)
    return order["status"]


def handle_void(order, **payload):
    _require_state(order, ["cancel_done", "new"])
    previous = order["status"]
    order["status"] = "void_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "void", previous=previous, note=note)
    return order["status"]


def handle_reopen(order, **payload):
    _require_state(order, ["new", "void_done"])
    previous = order["status"]
    order["status"] = "reopen_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "reopen", previous=previous, note=note)
    return order["status"]


def handle_close(order, **payload):
    _require_state(order, ["new", "reopen_done"])
    previous = order["status"]
    order["status"] = "close_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "close", previous=previous, note=note)
    return order["status"]


def handle_audit(order, **payload):
    _require_state(order, ["close_done", "new"])
    previous = order["status"]
    order["status"] = "audit_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "audit", previous=previous, note=note)
    return order["status"]


def handle_tag(order, **payload):
    _require_state(order, ["audit_done", "new"])
    previous = order["status"]
    order["status"] = "tag_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "tag", previous=previous, note=note)
    return order["status"]


def handle_untag(order, **payload):
    _require_state(order, ["new", "tag_done"])
    previous = order["status"]
    order["status"] = "untag_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "untag", previous=previous, note=note)
    return order["status"]


def handle_lock(order, **payload):
    _require_state(order, ["new", "untag_done"])
    previous = order["status"]
    order["status"] = "lock_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "lock", previous=previous, note=note)
    return order["status"]


def handle_unlock(order, **payload):
    _require_state(order, ["lock_done", "new"])
    previous = order["status"]
    order["status"] = "unlock_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "unlock", previous=previous, note=note)
    return order["status"]


def handle_verify(order, **payload):
    _require_state(order, ["new", "unlock_done"])
    previous = order["status"]
    order["status"] = "verify_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "verify", previous=previous, note=note)
    return order["status"]


def handle_quarantine(order, **payload):
    _require_state(order, ["new", "verify_done"])
    previous = order["status"]
    order["status"] = "quarantine_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "quarantine", previous=previous, note=note)
    return order["status"]


def handle_clear(order, **payload):
    _require_state(order, ["new", "quarantine_done"])
    previous = order["status"]
    order["status"] = "clear_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "clear", previous=previous, note=note)
    return order["status"]


def handle_route(order, **payload):
    _require_state(order, ["clear_done", "new"])
    previous = order["status"]
    order["status"] = "route_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "route", previous=previous, note=note)
    return order["status"]


def handle_reroute(order, **payload):
    _require_state(order, ["new", "route_done"])
    previous = order["status"]
    order["status"] = "reroute_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "reroute", previous=previous, note=note)
    return order["status"]


def handle_consolidate(order, **payload):
    _require_state(order, ["new", "reroute_done"])
    previous = order["status"]
    order["status"] = "consolidate_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "consolidate", previous=previous, note=note)
    return order["status"]


def handle_deconsolidate(order, **payload):
    _require_state(order, ["consolidate_done", "new"])
    previous = order["status"]
    order["status"] = "deconsolidate_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "deconsolidate", previous=previous, note=note)
    return order["status"]


def handle_weigh(order, **payload):
    _require_state(order, ["deconsolidate_done", "new"])
    previous = order["status"]
    order["status"] = "weigh_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "weigh", previous=previous, note=note)
    return order["status"]


def handle_measure(order, **payload):
    _require_state(order, ["new", "weigh_done"])
    previous = order["status"]
    order["status"] = "measure_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "measure", previous=previous, note=note)
    return order["status"]


def handle_photograph(order, **payload):
    _require_state(order, ["measure_done", "new"])
    previous = order["status"]
    order["status"] = "photograph_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "photograph", previous=previous, note=note)
    return order["status"]


def handle_catalog(order, **payload):
    _require_state(order, ["new", "photograph_done"])
    previous = order["status"]
    order["status"] = "catalog_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "catalog", previous=previous, note=note)
    return order["status"]


def handle_invoice(order, **payload):
    _require_state(order, ["catalog_done", "new"])
    previous = order["status"]
    order["status"] = "invoice_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "invoice", previous=previous, note=note)
    return order["status"]


def handle_settle(order, **payload):
    _require_state(order, ["invoice_done", "new"])
    previous = order["status"]
    order["status"] = "settle_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "settle", previous=previous, note=note)
    return order["status"]


def handle_dispute(order, **payload):
    _require_state(order, ["new", "settle_done"])
    previous = order["status"]
    order["status"] = "dispute_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "dispute", previous=previous, note=note)
    return order["status"]


def handle_resolve(order, **payload):
    _require_state(order, ["dispute_done", "new"])
    previous = order["status"]
    order["status"] = "resolve_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "resolve", previous=previous, note=note)
    return order["status"]


def handle_expire(order, **payload):
    _require_state(order, ["new", "resolve_done"])
    previous = order["status"]
    order["status"] = "expire_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "expire", previous=previous, note=note)
    return order["status"]


def handle_renew(order, **payload):
    _require_state(order, ["expire_done", "new"])
    previous = order["status"]
    order["status"] = "renew_done"
    note = payload.get("note", "")
    if len(note) > MAX_NOTE:
        raise ValueError("note too long")
    _record(order, "renew", previous=previous, note=note)
    return order["status"]
