import importlib.util
from pathlib import Path


def preflight_module():
    path = Path(__file__).resolve().parents[2] / "deploy/raspberry/preflight.py"
    spec = importlib.util.spec_from_file_location("pi_preflight", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pi_inventory_parses_memory_without_external_dependencies():
    module = preflight_module()
    assert module.memory_kib("MemTotal: 2048000 kB\nMemAvailable: 900000 kB\nOther: 123 kB") == {
        "MemTotal": 2048000,
        "MemAvailable": 900000,
    }
    assert module.memory_kib(None) == {}


def test_pi_preflight_reports_platform_requirements():
    module = preflight_module()
    assert module.compatibility("Linux", "aarch64", (3, 11)) == []
    assert module.compatibility("Linux", "armv7l", (3, 11))
    assert module.compatibility("Windows", "AMD64", (3, 14))
    assert module.compatibility("Linux", "aarch64", (3, 9))


def test_pi_inventory_does_not_claim_runtime_validation():
    result = preflight_module().report()
    assert result["read_only"]
    assert "no motor" in result["limitations"]
    assert "mujoco" in result["installed_packages"]
