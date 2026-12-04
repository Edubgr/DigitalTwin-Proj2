from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools import compare_architectures as comparison


def test_comparison_order_alternates_within_pairs_and_balances_modes():
    order = comparison.run_order(5)
    assert order[:4] == [(1, "sequential"), (1, "concurrent"), (2, "concurrent"), (2, "sequential")]
    assert sum(mode == "sequential" for _, mode in order) == 5
    assert sum(mode == "concurrent" for _, mode in order) == 5


def health():
    return {
        "backend_ready": True,
        "execution": {"architecture": "sequential", "running": False},
        "telemetry": {
            "valid": True,
            "applied_command": [0, 0, 0],
            "proximity": {"valid": True, "state": "clear"},
        },
    }


@pytest.mark.parametrize("fault", ["run", "pwm", "telemetry", "sensor", "mode"])
def test_passive_experiment_rejects_unsafe_or_uncontrolled_conditions(fault):
    data = health()
    if fault == "run":
        data["execution"]["running"] = True
    if fault == "pwm":
        data["telemetry"]["applied_command"][0] = 60
    if fault == "telemetry":
        data["telemetry"]["valid"] = False
    if fault == "sensor":
        data["telemetry"]["proximity"]["state"] = "blocked"
    if fault == "mode":
        data["execution"]["architecture"] = "concurrent"
    with pytest.raises(RuntimeError):
        comparison.require_idle(data, "sequential")


def test_runner_cannot_start_without_exclusive_ownership_confirmation(monkeypatch):
    popen = MagicMock()
    monkeypatch.setattr(comparison.subprocess, "Popen", popen)
    with pytest.raises(RuntimeError, match="exclusive"):
        comparison.execute(SimpleNamespace(exclusive_port_confirmed=False))
    popen.assert_not_called()


def test_resource_cpu_includes_both_parent_and_worker_and_normalizes_by_actual_elapsed_time():
    from tools.analyze_comparison import resource_metrics

    def sample(at, parent_ticks, worker_ticks):
        return {
            "at_s": at,
            "processes": [
                {"pid": 1, "start_ticks": 10, "cpu_ticks": parent_ticks},
                {"pid": 2, "start_ticks": 11, "cpu_ticks": worker_ticks},
            ],
            "rss_sum_bytes": 4 * 2**20,
            "pss_sum_bytes": 3 * 2**20,
            "host_cpu_ticks": at * 400,
            "host_idle_ticks": at * 300,
            "temperature_c": 50,
            "frequency_mhz": 1500,
        }

    result = resource_metrics([sample(0, 100, 200), sample(2, 120, 240)], 100)
    assert result["aggregate_cpu_percent_one_core_mean"] == pytest.approx(30)
    assert result["host_cpu_percent_all_cores"]["median"] == pytest.approx(25)
    assert result["pss_sum_mib"]["median"] == 3
    assert result["process_tree_changes"] == 0


def test_offline_chart_escapes_titles_and_labels_modes_without_external_assets():
    from tools.analyze_comparison import svg_chart

    chart = svg_chart(
        "Example <test>",
        {"sequential": [(1, 1), (2, 2)], "concurrent": [(1, 2), (2, 1)]},
        "Pair",
        "%",
    )
    assert "&lt;test&gt;" in chart
    assert 'role="img"' in chart and "sequential" in chart and "concurrent" in chart
    assert "http" not in chart and "script" not in chart
