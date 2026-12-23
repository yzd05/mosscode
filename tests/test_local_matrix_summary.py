from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not (ROOT / "scripts" / "summarize_local_matrix.py").is_file()
    or not (ROOT / "evals" / "results" / "local_matrix_v041.json.gz").is_file(),
    reason="source repository check",
)


def test_checked_in_618_trial_bundle_reproduces_published_tables_and_p_values(capsys):
    mod = pytest.importorskip("scripts.summarize_local_matrix")
    assert mod.DEFAULT_BUNDLE.is_file()
    raw_text = gzip.decompress(mod.DEFAULT_BUNDLE.read_bytes()).decode("utf-8")
    assert not re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/]", raw_text)
    bundle = mod.load_bundle(mod.DEFAULT_BUNDLE)
    report = mod.summarize_bundle(bundle)

    assert report["total_trials"] == 618
    assert report["public_anchor_tag"] == "v0.4.1"
    summaries = report["summaries"]

    assert summaries["A0_deepseek"]["majority_all"] == 25
    assert summaries["A0_deepseek"]["strict_passes"] == 74
    assert summaries["A0_deepseek"]["total_outbound_bytes"] == 11_705_054
    assert summaries["A0_deepseek"]["total_cloud_cost_usd"] == 0.15694

    assert summaries["L0_4b"]["majority_all"] == 7
    assert summaries["L0_4b"]["strict_passes"] == 18
    assert summaries["L0_4b"]["mean_seconds"] == 62.9
    assert summaries["L0_4b"]["mean_requests"] == 14.1
    assert summaries["L0_4b"]["mean_main_input_tokens"] == 121_555
    assert summaries["L0_4b"]["total_outbound_bytes"] == 0

    assert summaries["L1_4b"]["majority_all"] == 5
    assert summaries["L1_4b"]["strict_passes"] == 18
    assert summaries["L1_4b"]["mean_seconds"] == 34.9
    assert summaries["L1_4b"]["mean_requests"] == 11.2
    assert summaries["L1_4b"]["mean_main_input_tokens"] == 64_471
    assert summaries["L1_4b"]["context_overflows"] == 0
    assert summaries["L1_4b"]["total_outbound_bytes"] == 0

    assert summaries["L1_self_4b"]["majority_all"] == 6
    assert summaries["L1_self_4b"]["strict_passes"] == 14
    assert summaries["L1_self_4b"]["total_outbound_bytes"] == 0
    assert summaries["L1_self_4b"]["rescue"]["patch_ok"] == 0

    assert summaries["L2_4b"]["majority_all"] == 12
    assert summaries["L2_4b"]["majority_t14"] == 11
    assert summaries["L2_4b"]["strict_passes"] == 36
    assert summaries["L2_4b"]["bootstrap_95ci"] == [29.3, 65.3]
    assert summaries["L2_4b"]["per_seed_strict"] == [12, 12, 12]
    assert summaries["L2_4b"]["total_outbound_bytes"] == 112_979
    assert summaries["L2_4b"]["rescue"] == {
        "triggered": 27,
        "patch_ok": 25,
        "patch_applied": 25,
        "verify_zero": 24,
        "verify_and_strict": 23,
        "patch_and_strict": 24,
        "direct_no_handback_strict": 23,
        "rolled_back": 0,
        "rescued_strict": 24,
    }

    assert summaries["L1_8b"]["strict_passes"] == 6
    assert summaries["L1_self_8b"]["strict_passes"] == 14
    assert summaries["L1_self_8b"]["rescue"]["rolled_back"] == 7
    assert summaries["L2_8b"]["majority_all"] == 11
    assert summaries["L2_8b"]["majority_t14"] == 10
    assert summaries["L2_8b"]["strict_passes"] == 32
    assert summaries["L2_8b"]["rescue"]["triggered"] == 28
    assert summaries["L2_8b"]["rescue"]["patch_and_strict"] == 21
    assert summaries["L2_8b"]["rescue"]["direct_no_handback_strict"] == 20

    pairs = {item["pair"]: item for item in report["paired_tests"]}
    assert pairs["L1_4b vs L0_4b"]["attempt_exact_p"] == 1.0
    assert pairs["L2_4b vs L1_4b"]["attempt_exact_p"] == 0.0009
    assert pairs["L2_4b vs L1_4b"]["majority_exact_p"] == 0.0391
    assert pairs["L2_4b vs L1_self_4b"]["majority_exact_p"] == 0.0312
    assert pairs["L1_self_4b vs L1_4b"]["attempt_exact_p"] == 0.4807
    assert pairs["L2_8b vs L1_8b"]["majority_exact_p"] == 0.0020
    assert pairs["L2_8b vs L1_self_8b"]["majority_exact_p"] == 0.0078
    assert pairs["L1_8b vs L1_4b"]["attempt_exact_p"] == 0.0118
    assert pairs["A0_deepseek vs L2_4b"]["majority_exact_p"] == 0.0002

    assert report["savings"]["L2_4b"]["cost_reduction_vs_a0_pct"] == 74.42
    assert report["savings"]["L2_4b"]["outbound_byte_reduction_vs_a0_pct"] == 99.03
    assert report["no_progress_ablation"]["np_triggered_pairs"] == 7
    assert report["no_progress_ablation"]["saved_seconds_on_triggered"] == 175.6
    assert report["no_progress_ablation"]["saved_tokens_on_triggered"] == 90_002
    assert report["no_progress_ablation"]["false_kills"] == 0

    assert mod.main(["--json"]) == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["total_trials"] == 618
