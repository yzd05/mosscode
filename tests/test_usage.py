import pytest

from mosscode.agent import add_usage
from mosscode.catalog import ModelInfo
from mosscode.messages import Usage, UsageTotals
from mosscode.usage import approx_tokens, cache_hit_rate, cost_text, parse_usage, request_cost


def info(input_price=3e-6, output_price=15e-6, read=3e-7, write=3.75e-6):
    return ModelInfo("m", "anthropic", 200_000, 64_000, input_price, output_price, read, write, True)


def test_anthropic_cost_splits_uncached_cache_read_cache_write_and_output():
    usage = parse_usage(
        {"input_tokens": 100, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200, "output_tokens": 50},
        "anthropic-messages",
    )
    assert request_cost(usage, info()) == pytest.approx(100 * 3e-6 + 1000 * 3e-7 + 200 * 3.75e-6 + 50 * 15e-6)


def test_openai_input_total_includes_cached_tokens():
    usage = parse_usage(
        {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 800}, "output_tokens": 10}, "openai-responses"
    )
    assert usage.cache_write_tokens is None
    assert request_cost(usage, info(write=None)) == pytest.approx(200 * 3e-6 + 800 * 3e-7 + 10 * 15e-6)
    assert request_cost(usage, info()) is None


@pytest.mark.parametrize("chat", [False, True])
def test_openai_omitted_writes_only_prevent_pricing_when_the_rate_differs(chat):
    protocol = "openai-chat-completions" if chat else "openai-responses"
    details = {"cached_tokens": 20_000}
    raw = (
        {"prompt_tokens": 100_000, "completion_tokens": 1_000, "prompt_tokens_details": details}
        if chat
        else {"input_tokens": 100_000, "output_tokens": 1_000, "input_tokens_details": details}
    )
    terra = ModelInfo("gpt-6.1-terra", "openai", None, None, 1e-6, 5e-6, 5e-8, 1.25e-6, False)
    usage = parse_usage(raw, protocol)
    assert usage.cache_write_tokens is None
    assert request_cost(usage, terra) is None
    totals = add_usage(UsageTotals(), usage, terra)
    assert totals.missing_cost == totals.missing_cache_write == 1
    for write in (None, terra.input_price):
        ordinary = info(input_price=1e-6, output_price=5e-6, read=5e-8, write=write)
        assert request_cost(usage, ordinary) == pytest.approx(0.086)
    details["cache_write_tokens"] = 0
    assert request_cost(parse_usage(raw, protocol), terra) == pytest.approx(0.086)
    details["cache_write_tokens"] = 60_000
    assert request_cost(parse_usage(raw, protocol), terra) == pytest.approx(0.101)
    details["cache_write_tokens"] = 80_001
    assert request_cost(parse_usage(raw, protocol), terra) is None


def test_vendor_hit_and_miss_partition_prices_all_input_without_inventing_cache_writes():
    raw = {"prompt_tokens": 100, "completion_tokens": 10, "prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 20}
    usage = parse_usage(raw, "openai-chat-completions")
    assert usage.cache_write_tokens is None
    assert request_cost(usage, info(write=0)) == pytest.approx(20 * 3e-6 + 80 * 3e-7 + 10 * 15e-6)
    raw["prompt_cache_miss_tokens"] = 19
    assert request_cost(parse_usage(raw, "openai-chat-completions"), info(write=0)) is None


@pytest.mark.parametrize("details", [{}, {"cache_read_input_tokens": 0}, {"cache_creation_input_tokens": 0}])
def test_anthropic_incomplete_cache_accounting_never_reports_a_full_charge(details):
    usage = parse_usage({"input_tokens": 100, "output_tokens": 10, **details}, "anthropic-messages")
    assert request_cost(usage, info()) is None


def test_missing_cache_prices_charge_cached_tokens_as_input():
    usage = Usage(1000, 10, cached_input_tokens=800, cache_write_tokens=100)
    assert request_cost(usage, info(read=None, write=None)) == pytest.approx(1000 * 3e-6 + 10 * 15e-6)


@pytest.mark.parametrize(
    "usage,price",
    [(Usage(10, 5), None), (Usage(10, 5), info(input_price=None)), (Usage(None, 5), info()), (Usage(10, None), info())],
)
def test_no_cost_without_a_price_or_counts(usage, price):
    assert request_cost(usage, price) is None


def test_totals_and_their_text_say_when_the_cost_is_partial_or_unknown():
    total = add_usage(UsageTotals(), Usage(1000, 100, 0, 0), info(input_price=1e-6, output_price=2e-6))
    assert total.cost_usd == pytest.approx(0.0012) and total.missing_cost == 0
    assert cost_text(total) == "约 $0.0012"
    partial = add_usage(total, Usage(10, 10), None)
    assert partial.missing_cost == 1 and cost_text(partial) == "≥ $0.0012"
    assert cost_text(add_usage(UsageTotals(), Usage(10, 10))) == "无价格信息"
    big = add_usage(UsageTotals(), Usage(1_000_000, 0, 0, 0), info(input_price=3e-6))
    assert cost_text(big) == "约 $3.00"


def test_cache_hit_rate_needs_every_request_to_report_input_and_cache_reads():
    total = UsageTotals()
    assert cache_hit_rate(total) is None
    total = add_usage(total, Usage(8930, 11, 2944, 0))
    assert cache_hit_rate(total) == 33
    total = add_usage(total, Usage(9000, 20, 8900, 0))
    assert cache_hit_rate(total) == 66
    total = add_usage(total, Usage(100, 1))
    assert cache_hit_rate(total) is None
    zero = UsageTotals()
    zero = add_usage(zero, Usage(500, 5, 0, 0))
    assert cache_hit_rate(zero) == 0


def test_one_off_requests_count_in_usage_but_not_in_the_hit_rate():
    total = add_usage(UsageTotals(), Usage(10_000, 10, 9_000, 0))
    total = add_usage(total, Usage(6_000, 300, 0, 0), side=True)
    assert total.requests == 2 and total.input_tokens == 16_000 and total.cached_input_tokens == 9_000
    assert (total.side_requests, total.side_input_tokens, total.side_cached_input_tokens) == (1, 6_000, 0)
    assert cache_hit_rate(total) == 90
    only = add_usage(UsageTotals(), Usage(6_000, 300, 0, 0), side=True)
    assert cache_hit_rate(only) is None


def test_approximate_token_counts():
    assert [approx_tokens(n) for n in (0, 999, 1000, 8930, 999_499, 999_500, 1_234_567, 2_000_000)] == [
        "0",
        "999",
        "1K",
        "9K",
        "999K",
        "1M",
        "1.2M",
        "2M",
    ]
