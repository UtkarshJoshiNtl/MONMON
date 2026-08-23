"""Tests for Phase 2: static system context on benchmark results.

All filesystem-dependent helpers are exercised against tmp_path fixtures so
these tests never depend on the host's actual /proc, /sys, or dmidecode state.
"""

import json
import stat
import textwrap
import time
from pathlib import Path
from unittest.mock import patch

from visage.collectors.system import (
    UNAVAILABLE,
    _format_governors,
    _gpu_model_from_payload,
    _read_core_counts,
    _read_cpu_model,
    _read_disk_models,
    _read_memory_speed,
    _read_os_release,
    collect_run_context,
    collect_system_spec,
    summarize_spec,
)
from visage.runners.ci import CiGateConfig, generate_markdown_report
from visage.runners.isolated import BenchmarkSummary


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


CPUINFO_FULL = textwrap.dedent(
    """\
    processor\t: 0
    core id\t\t: 0
    physical id\t: 0
    model name\t: Test CPU Model X1 @ 3.0GHz
    flags\t\t: fpu sse

    processor\t: 1
    core id\t\t: 1
    physical id\t: 0
    model name\t: Test CPU Model X1 @ 3.0GHz

    """
)

CPUINFO_NO_TOPOLOGY = textwrap.dedent(
    """\
    processor\t: 0
    model name\t: VM Virtual CPU

    processor\t: 1
    model name\t: VM Virtual CPU

    """
)


class TestCpuModel:
    def test_reads_model_name(self, tmp_path):
        p = _write(tmp_path / "cpuinfo", CPUINFO_FULL)
        assert _read_cpu_model(p) == "Test CPU Model X1 @ 3.0GHz"

    def test_missing_file_reports_unavailable(self, tmp_path):
        assert _read_cpu_model(tmp_path / "nope") == UNAVAILABLE

    def test_file_without_model_field(self, tmp_path):
        p = _write(tmp_path / "cpuinfo", "processor\t: 0\n")
        assert _read_cpu_model(p) == UNAVAILABLE


class TestCoreCounts:
    def test_physical_and_logical(self, tmp_path):
        p = _write(tmp_path / "cpuinfo", CPUINFO_FULL)
        # Two (physical id, core id) pairs = two physical cores.
        assert _read_core_counts(p) == (2, 2)

    def test_hyperthread_shares_physical_core(self, tmp_path):
        text = CPUINFO_FULL.replace("core id\t\t: 1", "core id\t\t: 0", 1)
        p = _write(tmp_path / "cpuinfo", text)
        assert _read_core_counts(p) == (1, 2)

    def test_two_sockets_counted_separately(self, tmp_path):
        text = CPUINFO_FULL.replace("physical id\t: 0", "physical id\t: 1", 1)
        p = _write(tmp_path / "cpuinfo", text)
        assert _read_core_counts(p) == (2, 2)

    def test_no_topology_falls_back_to_logical(self, tmp_path):
        p = _write(tmp_path / "cpuinfo", CPUINFO_NO_TOPOLOGY)
        physical, logical = _read_core_counts(p)
        assert physical == UNAVAILABLE
        assert logical == 2


class TestGovernors:
    def test_empty_set_is_unavailable(self):
        assert _format_governors(set()) == UNAVAILABLE

    def test_single_value(self):
        assert _format_governors({"performance"}) == "performance"

    def test_mixed_values_sorted_joined(self):
        assert _format_governors({"schedutil", "performance"}) == (
            "performance,schedutil"
        )


class TestDiskModels:
    def test_collects_models_and_skips_virtual(self, tmp_path):
        block = tmp_path / "block"
        _write(block / "nvme0n1" / "device" / "model", "Samsung SSD 980\n")
        _write(block / "loop0" / "device" / "model", "Loopback Device\n")
        _write(block / "zram0" / "device" / "model", "zram\n")
        _write(block / "dm-0" / "device" / "model", "LVM\n")
        assert _read_disk_models(block) == ["Samsung SSD 980"]

    def test_deduplicates_same_model(self, tmp_path):
        block = tmp_path / "block"
        for dev in ("sda", "sdb"):
            _write(block / dev / "device" / "model", "WDC WD10EZEX\n")
        assert _read_disk_models(block) == ["WDC WD10EZEX"]

    def test_dev_without_device_dir_skipped(self, tmp_path):
        block = tmp_path / "block"
        (block / "sda").mkdir(parents=True)
        assert _read_disk_models(block) == UNAVAILABLE

    def test_missing_block_dir_is_unavailable(self, tmp_path):
        assert _read_disk_models(tmp_path / "absent") == UNAVAILABLE


class TestOsRelease:
    def test_parses_quoted_and_unquoted(self, tmp_path):
        p = _write(
            tmp_path / "os-release",
            'NAME="Debian GNU/Linux"\nVERSION_ID="13"\n'
            "PRETTY_NAME=Debian 13\n",
        )
        info = _read_os_release(p)
        assert info == {"name": "Debian GNU/Linux", "version": "13"}

    def test_pretty_name_fallback_when_no_name(self, tmp_path):
        p = _write(tmp_path / "os-release", 'PRETTY_NAME="Alpine v3.20"\n')
        info = _read_os_release(p)
        assert info == {"name": "Alpine v3.20", "version": UNAVAILABLE}

    def test_missing_file_reports_unavailable(self, tmp_path):
        info = _read_os_release(tmp_path / "nope")
        assert info == {"name": UNAVAILABLE, "version": UNAVAILABLE}


class TestMemorySpeed:
    def test_no_dmidecode_binary(self):
        assert _read_memory_speed(dmi_cmd=None) == UNAVAILABLE

    def test_filters_configured_and_unknown_lines(self, tmp_path):
        script = tmp_path / "fake-dmidecode"
        script.write_text(
            "#!/bin/sh\n"
            "echo 'Speed: 5600 MT/s'\n"
            "echo 'Configured Memory Speed: 4800 MT/s'\n"
            "echo 'Speed: Unknown'\n"
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        assert _read_memory_speed(dmi_cmd=str(script)) == "5600 MT/s"

    def test_nonzero_exit_is_unavailable(self, tmp_path):
        script = tmp_path / "fail-dmidecode"
        script.write_text("#!/bin/sh\nexit 1\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        assert _read_memory_speed(dmi_cmd=str(script)) == UNAVAILABLE


class TestGpuModelExtraction:
    def test_unavailable_when_collector_says_so(self):
        out = _gpu_model_from_payload({"available": False})
        assert out == {"available": False, "model": UNAVAILABLE}

    def test_single_gpu_name(self):
        payload = {"available": True, "gpus": [{"name": "RTX 2050"}]}
        out = _gpu_model_from_payload(payload)
        assert out == {"available": True, "model": "RTX 2050"}

    def test_multiple_gpu_names_kept_as_list(self):
        payload = {
            "available": True,
            "gpus": [{"name": "GPU A"}, {"name": "GPU B"}],
        }
        out = _gpu_model_from_payload(payload)
        assert out["model"] == ["GPU A", "GPU B"]

    def test_available_but_nameless(self):
        payload = {"available": True, "gpus": [{"index": 0}]}
        out = _gpu_model_from_payload(payload)
        assert out == {"available": True, "model": UNAVAILABLE}


MEM_FAKE_TOTAL = {"total": 34359738368}


def _fake_readers():
    return {
        "_read_cpu_model": lambda *a, **k: "Fake CPU",
        "_read_core_counts": lambda *a, **k: (8, 16),
        "_read_governor": lambda: "performance",
        "_read_memory_speed": lambda *a, **k: "5600 MT/s",
        "_read_disk_models": lambda *a, **k: ["Fake Disk"],
        "_read_os_release": lambda *a, **k: {"name": "Fake OS", "version": "1"},
        "_read_gpu_model": lambda: {"available": True, "model": "Fake GPU"},
    }


class TestCollectSystemSpec:
    def test_all_fields_present_with_fake_readers(self):
        with patch.multiple(
            "visage.collectors.system", **_fake_readers()
        ), patch(
            "visage.collectors.memory.collect", return_value=dict(MEM_FAKE_TOTAL)
        ):
            spec = collect_system_spec()
        assert spec["cpu"] == {
            "model": "Fake CPU",
            "cores_physical": 8,
            "cores_logical": 16,
            "governor": "performance",
        }
        assert spec["memory"] == {
            "total_bytes": 34359738368,
            "speed": "5600 MT/s",
        }
        assert spec["disk_models"] == ["Fake Disk"]
        assert spec["gpu"] == {"available": True, "model": "Fake GPU"}
        assert spec["os"] == {"name": "Fake OS", "version": "1"}
        assert isinstance(spec["kernel"], str) and spec["kernel"]
        assert isinstance(spec["captured_at_unix"], float)

    def test_captured_at_is_recent_epoch(self):
        with patch.multiple(
            "visage.collectors.system", **_fake_readers()
        ), patch(
            "visage.collectors.memory.collect", return_value=dict(MEM_FAKE_TOTAL)
        ):
            before = time.time()
            spec = collect_system_spec()
        assert before <= spec["captured_at_unix"] <= time.time() + 5

    def test_real_call_never_omits_keys(self):
        # No mocking: whatever the environment can read, the schema is fixed.
        spec = collect_system_spec()
        for key in (
            "cpu", "memory", "disk_models", "gpu", "os", "kernel",
            "captured_at_unix",
        ):
            assert key in spec
        for sub in ("model", "cores_physical", "cores_logical", "governor"):
            assert sub in spec["cpu"]
        assert "total_bytes" in spec["memory"] and "speed" in spec["memory"]

    def test_real_call_governor_matches_expected_shape(self):
        spec = collect_system_spec()
        gov = spec["cpu"]["governor"]
        assert isinstance(gov, str) and gov


class TestSummarizeSpec:
    def test_lines_are_key_value_pairs(self):
        with patch.multiple(
            "visage.collectors.system", **_fake_readers()
        ), patch(
            "visage.collectors.memory.collect", return_value=dict(MEM_FAKE_TOTAL)
        ):
            lines = summarize_spec(collect_system_spec())
        joined = "\n".join(lines)
        assert "Fake CPU" in joined
        assert "Governor: performance" in joined
        assert "Fake GPU" in joined
        assert all(": " in ln for ln in lines)


def _mock_summary() -> BenchmarkSummary:
    return BenchmarkSummary(
        iterations=2,
        returncodes=[0, 0],
        wall_times=[0.10, 0.10],
        cycles=[1000000, 1000000],
        instructions=[2000000, 2000000],
        cache_misses=[50, 50],
        ipc_values=[2.0, 2.0],
        ipc_mean=2.0,
        ipc_std=0.0,
        miss_mean=50.0,
        miss_std=0.0,
        time_mean=0.10,
        time_std=0.0,
        available=True,
        isolated=False,
        freq_locked=False,
        core_id=0,
        max_sigma_pct=2.0,
    )


SPEC = {
    "cpu": {
        "model": "Spec CPU",
        "cores_physical": 4,
        "cores_logical": 8,
        "governor": "powersave",
    },
    "memory": {"total_bytes": 17179869184, "speed": UNAVAILABLE},
    "disk_models": ["Spec Disk"],
    "gpu": {"available": False, "model": UNAVAILABLE},
    "os": {"name": "Spec OS", "version": "42"},
    "kernel": "6.6.0-test",
    "captured_at_unix": 1755000000.0,
}


class TestCiGateAttachment:
    def _cfg(self, tmp_path) -> CiGateConfig:
        return CiGateConfig(
            executable="/bin/true",
            iterations=2,
            output_md_path=str(tmp_path / "report.md"),
        )

    def test_markdown_report_contains_context_section(self, tmp_path):
        report = generate_markdown_report(
            self._cfg(tmp_path), _mock_summary(), [], None, system_spec=SPEC
        )
        assert "### System Context" in report
        assert "Spec CPU" in report
        assert "6.6.0-test" in report

    def test_run_ci_gate_attaches_spec_and_context(self, tmp_path):
        from visage.runners.ci import run_ci_gate

        out_json = str(tmp_path / "gate.json")
        out_md = str(tmp_path / "gate.md")
        cfg = CiGateConfig(
            executable="/bin/true",
            iterations=2,
            output_json_path=out_json,
            output_md_path=out_md,
        )
        with patch(
            "visage.runners.ci.run_benchmark", return_value=_mock_summary()
        ), patch(
            "visage.runners.ci.collect_system_spec", return_value=SPEC
        ), patch(
            "visage.runners.ci.collect_run_context",
            return_value={"psi": {}, "sensors": {}, "processes": []},
        ):
            res = run_ci_gate(cfg)

        payload = json.loads(Path(out_json).read_text())
        assert payload["system_spec"] == SPEC
        assert payload["context"] == {"psi": {}, "sensors": {}, "processes": []}
        assert "### System Context" in Path(out_md).read_text()
        assert "Spec CPU" in res.markdown_report

    def test_markdown_report_without_spec_omits_section(self, tmp_path):
        report = generate_markdown_report(
            self._cfg(tmp_path), _mock_summary(), [], None
        )
        assert "System Context" not in report


class TestRunContext:
    def test_shape_fixed_even_degraded(self):
        ctx = collect_run_context(top_n=3)
        assert set(ctx.keys()) == {"psi", "sensors", "processes"}
        assert isinstance(ctx["processes"], list) and len(ctx["processes"]) <= 3
