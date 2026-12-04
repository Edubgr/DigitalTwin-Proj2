import asyncio
from unittest.mock import MagicMock

import pytest

from control import RobotControl
from timing import LoopTiming, distribution, summarize_cycles


def test_actual_deadline_miss_is_distinct_from_large_schedule_reset():
    monitor = LoopTiming(0.01)
    monitor.record(0, 0.001, 0.004, {"age": 0.003, "sequence": 7, "valid": True})
    monitor.record(0.01, 0.012, 0.021, {}, proximity_paused=True)
    snapshot = monitor.snapshot()
    first, second = snapshot["samples"]
    assert first["deadline_missed"] is False
    assert first["release_jitter_ms"] == pytest.approx(1)
    assert first["execution_ms"] == pytest.approx(3)
    assert first["feedback_age_ms"] == 3
    assert second["period_ms"] == pytest.approx(11)
    assert second["deadline_missed"] is True
    assert second["schedule_reset"] is False
    assert second["proximity_paused"] is True
    summary = summarize_cycles(snapshot["samples"])
    assert summary["deadline_misses"] == 1
    assert summary["deadline_miss_fraction"] == 0.5


def test_bounded_buffer_and_incremental_reads_report_overwrites():
    monitor = LoopTiming(0.01, capacity=2)
    for i in range(4):
        monitor.record(i * 0.01, i * 0.01, i * 0.01 + 0.002, {})
    snapshot = monitor.snapshot(after=0, limit=1)
    assert snapshot["latest_cycle"] == 4
    assert snapshot["oldest_retained_cycle"] == 3
    assert snapshot["overwritten_total"] == 2
    assert [row["cycle"] for row in snapshot["samples"]] == [3]
    assert monitor.snapshot(after=4)["samples"] == []
    assert monitor.snapshot(limit=1)["samples"][0]["cycle"] == 4


def test_empty_data_percentiles_and_nonfinite_feedback_age():
    assert distribution([]) is None
    assert distribution([1, 2, 3])["median"] == 2
    assert distribution([1, 2, 3])["p95"] == pytest.approx(2.9)
    monitor = LoopTiming(0.01)
    monitor.record(0, 0, 0.001, {"age": float("nan")})
    assert monitor.snapshot()["samples"][0]["feedback_age_ms"] is None
    assert summarize_cycles([])["deadline_miss_fraction"] is None


def test_diagnostics_endpoint_is_read_only_and_validates_limit(monkeypatch):
    import main
    from fastapi.testclient import TestClient

    monitor = LoopTiming(0.01)
    monitor.record(0, 0.001, 0.002, {})
    control = MagicMock(timing=monitor)
    monkeypatch.setattr(main, "control", control)
    client = TestClient(main.app)
    response = client.get("/api/diagnostics/timing?after=0&limit=10")
    assert response.status_code == 200
    assert response.json()["summary"]["samples"] == 1
    assert client.get("/api/diagnostics/timing?limit=6001").status_code == 422
    assert client.get("/api/diagnostics/timing?after=-1").status_code == 422
    assert not control.method_calls


def test_control_loop_records_idle_cycles_without_motion():
    async def scenario():
        esp = MagicMock()
        esp.get_feedback.return_value = {"position": [2048] * 3}
        control = RobotControl(esp)
        task = asyncio.create_task(control.run())
        try:
            await asyncio.sleep(0.035)
            assert control.timing.total >= 2
            assert not control.control_enabled
            esp.request_command.assert_not_called()
            assert all(not row["real_running"] for row in control.timing.snapshot()["samples"])
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_collector_exports_incremental_rows_and_summary(tmp_path, monkeypatch):
    from tools import collect_timing

    monitor = LoopTiming(0.01)
    clock = [0.0]
    monkeypatch.setattr(collect_timing.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        collect_timing.time, "sleep", lambda duration: clock.__setitem__(0, clock[0] + duration)
    )

    def fetch(base, **query):
        if "after" in query:
            monitor.record(clock[0], clock[0], clock[0] + 0.001, {})
        return monitor.snapshot(**query)

    monkeypatch.setattr(collect_timing, "fetch", fetch)
    output = tmp_path / "collection"
    result = collect_timing.collect("http://example.test", 2, 1, output, "unit test")
    assert result["summary"]["samples"] == 2
    assert result["collection_gaps"] == 0 and result["error"] is None
    assert len((output / "cycles.csv").read_text().splitlines()) == 3
    assert len((output / "cycles.jsonl").read_text().splitlines()) == 2
    assert (output / "summary.json").exists()


def test_collector_refuses_to_merge_a_restarted_backend(tmp_path, monkeypatch):
    from tools import collect_timing

    monitor = LoopTiming(0.01)
    clock = [0.0]
    monkeypatch.setattr(collect_timing.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        collect_timing.time, "sleep", lambda duration: clock.__setitem__(0, clock[0] + duration)
    )

    def fetch(base, **query):
        result = monitor.snapshot(**query)
        if "after" in query:
            result["session_id"] = "new session"
        return result

    monkeypatch.setattr(collect_timing, "fetch", fetch)
    output = tmp_path / "collection"
    with pytest.raises(RuntimeError, match="restarted"):
        collect_timing.collect("http://example.test", 2, 1, output)
    assert '"error": "Backend restarted' in (output / "summary.json").read_text()
