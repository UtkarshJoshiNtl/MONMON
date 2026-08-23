"""Tests for visage collectors — parse logic and edge cases."""

from unittest.mock import patch, MagicMock, mock_open
import sys
import subprocess

from visage.collectors.cpu import _parse_jiffies, collect as collect_cpu
from visage.collectors.memory import collect as collect_memory
from visage.collectors.disk import collect as collect_disk
from visage.collectors.network import collect as collect_network
from visage.collectors.process import collect as collect_process
from visage.collectors.perf import collect as collect_perf, close as close_perf
from visage.collectors.sensors import collect as collect_sensors
from visage.collectors.cache import collect as collect_cache
from visage.collectors.battery import collect as collect_battery
from visage.collectors.psi import collect as collect_psi
from visage.collectors.docker import collect as collect_docker
from visage.collectors.gpu import EMPTY_RESULT, collect as collect_gpu, _find_spec, _compute_roofline


class TestCpuParseJiffies:
    def test_typical_line(self):
        line = "cpu  12345 0 6789 1000 500 0 0 0 0 0"
        total, idle = _parse_jiffies(line)
        assert total == 12345 + 0 + 6789 + 1000 + 500
        assert idle == 1000 + 500

    def test_all_zeros(self):
        line = "cpu  0 0 0 0 0 0 0 0 0 0"
        total, idle = _parse_jiffies(line)
        assert total == 0
        assert idle == 0

    def test_only_idle_nonzero(self):
        line = "cpu  0 0 0 100 200"
        total, idle = _parse_jiffies(line)
        assert total == 300
        assert idle == 300

    def test_no_idle(self):
        line = "cpu  100 200 300 0 0"
        total, idle = _parse_jiffies(line)
        assert total == 600
        assert idle == 0


class TestGpuFindSpec:
    def test_ada_pattern(self):
        spec = _find_spec("NVIDIA RTX 4090")
        assert spec["flops_fp32"] == 256
        assert spec["flops_fp16"] == 512
        assert spec["bus_width"] == 384

    def test_hopper_pattern(self):
        spec = _find_spec("NVIDIA H100 80GB HBM3")
        assert spec["flops_fp32"] == 256
        assert spec["bus_width"] == 5120

    def test_ampere_pattern(self):
        spec = _find_spec("NVIDIA A100 80GB")
        assert spec["flops_fp32"] == 128
        assert spec["bus_width"] == 5120

    def test_unknown_fallback(self):
        spec = _find_spec("Some Really Old GPU")
        assert spec == {"flops_fp32": 128, "flops_fp16": 256, "bus_width": 256}


class TestGpuRooflineMath:
    def test_a100_roofline(self):
        spec = {"flops_fp32": 128, "flops_fp16": 256, "bus_width": 5120}
        data = {
            "clock_core_mhz": 1410,
            "clock_mem_mhz": 1593,
            "sm_util": 80.0,
            "mem_util": 60.0,
            "sm_count": 108,
        }
        rl = _compute_roofline(data, spec)

        expected_fp32 = 108 * (1410 / 1000.0) * 128
        assert abs(rl["gflops_peak_fp32"] - expected_fp32) < 0.1

        bus_bytes = 5120 // 8
        expected_bw = 1593 * bus_bytes * 2 / 1000.0
        assert abs(rl["gbw_theoretical"] - expected_bw) < 0.1

        assert abs(rl["gflops_achieved"] - expected_fp32 * 0.80) < 0.1
        assert abs(rl["gbw_achieved"] - expected_bw * 0.60) < 0.1

        assert rl["arith_intensity"] > 0
        assert rl["ridge_point"] > 0
        assert rl["bound_by"] in ("Compute", "Memory")

    def test_idle_gpu(self):
        spec = {"flops_fp32": 128, "flops_fp16": 256, "bus_width": 256}
        data = {
            "clock_core_mhz": 210,
            "clock_mem_mhz": 405,
            "sm_util": 2.0,
            "mem_util": 3.0,
            "sm_count": 20,
        }
        rl = _compute_roofline(data, spec)
        assert rl["bound_by"] == "Idle"

    def test_zero_clocks(self):
        spec = {"flops_fp32": 128, "flops_fp16": 256, "bus_width": 256}
        data = {
            "clock_core_mhz": 0,
            "clock_mem_mhz": 0,
            "sm_util": 50.0,
            "mem_util": 50.0,
            "sm_count": 20,
        }
        rl = _compute_roofline(data, spec)
        assert rl["gflops_peak_fp32"] == 0.0
        assert rl["gbw_theoretical"] == 0.0
        assert rl["bound_by"] == "Idle"

    def test_no_gpu_fallback(self):
        with patch("visage.collectors.gpu._vendor", None), \
             patch("visage.collectors.gpu._ensure_gpu", return_value=False):
            result = collect_gpu()
            assert result["available"] is False
            assert result == EMPTY_RESULT


class TestCpuCollector:
    def test_normal_collection(self):
        """Test CPU collection returns expected structure."""
        result = collect_cpu()
        assert "percent" in result
        assert "per_cpu" in result
        assert "count" in result
        assert "freq_current" in result
        assert "uptime" in result
        assert isinstance(result["percent"], float)
        assert isinstance(result["per_cpu"], list)
        assert isinstance(result["count"], int)

    def test_unprivileged_degradation(self):
        """Test CPU collector degrades gracefully when /proc/stat unavailable."""
        with patch("visage.collectors.cpu._get_fd", return_value=None):
            result = collect_cpu()
            assert result["percent"] == 0.0
            assert result["per_cpu"] == []
            assert result["count"] == 0
            assert result["freq_current"] == 0.0

    def test_fd_recovery(self):
        """Test FD recovery when seek fails."""
        with patch("visage.collectors.cpu._fd", MagicMock(side_effect=OSError("Bad FD"))), \
             patch("visage.collectors.cpu.open", MagicMock(side_effect=OSError("Cannot open"))):
            result = collect_cpu()
            # Should return zeros when FD cannot be recovered
            assert result["percent"] == 0.0


class TestMemoryCollector:
    def test_normal_collection(self):
        """Test memory collection returns expected structure."""
        result = collect_memory()
        assert "total" in result
        assert "used" in result
        assert "percent" in result
        assert "swap_total" in result
        assert "swap_used" in result
        assert isinstance(result["total"], int)
        assert isinstance(result["used"], int)
        assert isinstance(result["percent"], float)

    def test_unprivileged_degradation(self):
        """Test memory collector degrades gracefully when /proc/meminfo unavailable."""
        with patch("visage.collectors.memory._get_fd", return_value=None):
            result = collect_memory()
            assert result["total"] == 0
            assert result["used"] == 0
            assert result["percent"] == 0.0
            assert result["swap_total"] == 0

    def test_fd_recovery(self):
        """Test FD recovery when seek fails."""
        with patch("visage.collectors.memory._fd", MagicMock(side_effect=OSError("Bad FD"))), \
             patch("visage.collectors.memory.open", MagicMock(side_effect=OSError("Cannot open"))):
            result = collect_memory()
            assert result["total"] == 0


class TestDiskCollector:
    def test_normal_collection(self):
        """Test disk collection returns expected structure."""
        result = collect_disk()
        assert "total" in result
        assert "perdisk" in result
        assert "partitions" in result
        assert isinstance(result["total"], dict)
        assert isinstance(result["perdisk"], dict)
        assert isinstance(result["partitions"], list)

    def test_permission_error_handling(self):
        """Test disk collector handles permission errors gracefully."""
        with patch("psutil.disk_io_counters", side_effect=PermissionError("Access denied")):
            result = collect_disk()
            # Should return empty structures rather than crashing
            assert result["total"] == {}
            assert result["perdisk"] == {}


class TestNetworkCollector:
    def test_normal_collection(self):
        """Test network collection returns expected structure."""
        result = collect_network()
        assert "total" in result
        assert "pernic" in result
        assert isinstance(result["total"], dict)
        assert isinstance(result["pernic"], dict)

    def test_permission_error_handling(self):
        """Test network collector handles permission errors gracefully."""
        with patch("psutil.net_io_counters", side_effect=PermissionError("Access denied")):
            result = collect_network()
            # Should return empty structures rather than crashing
            assert result["total"] == {}
            assert result["pernic"] == {}

    def test_non_linux_platform(self):
        """Test network collector on non-Linux platform."""
        with patch("visage.collectors.network.sys.platform", "win32"):
            result = collect_network()
            # Should return empty structures on non-Linux
            assert isinstance(result["total"], dict)
            assert isinstance(result["pernic"], dict)


class TestProcessCollector:
    def test_normal_collection(self):
        """Test process collection returns expected structure."""
        result = collect_process(top_n=5)
        assert isinstance(result, list)
        assert len(result) <= 5
        if result:
            assert "pid" in result[0]
            assert "name" in result[0]
            assert "cpu" in result[0]
            assert "memory" in result[0]

    def test_filter_functionality(self):
        """Test process filtering by name."""
        result = collect_process(top_n=10, filter_str="python")
        assert isinstance(result, list)
        # All results should match filter
        for proc in result:
            assert "python" in proc["name"].lower() or "python" in proc["cmdline"].lower()

    def test_aggregate_mode(self):
        """Test aggregate mode groups processes by name."""
        result = collect_process(top_n=5, aggregate_mode=True)
        assert isinstance(result, list)
        if result:
            assert "count" in result[0]
            assert "pids" in result[0]

    def test_tree_mode(self):
        """Test tree mode builds parent-child hierarchy."""
        result = collect_process(top_n=5, tree_mode=True)
        assert isinstance(result, list)
        if result:
            assert "depth" in result[0]
            assert "tree_prefix" in result[0]


class TestPerfCollector:
    def test_normal_collection(self):
        """Test perf collection returns expected structure."""
        result = collect_perf()
        assert "available" in result
        assert "cycles" in result
        assert "instructions" in result
        assert "cache_misses" in result
        assert "ipc" in result
        assert isinstance(result["available"], bool)

    def test_unprivileged_fallback(self):
        """Test perf collector degrades gracefully without permissions."""
        with patch("visage.collectors.perf._ensure_counters", return_value=False):
            result = collect_perf()
            assert result["available"] is False
            assert result["cycles"] == 0
            assert result["instructions"] == 0

    def test_close_cleanup(self):
        """Test perf collector cleanup closes counters."""
        collect_perf()  # Initialize counters
        close_perf()  # Should close all counters
        # Verify cleanup doesn't crash


class TestSensorsCollector:
    def test_normal_collection(self):
        """Test sensors collection returns expected structure."""
        result = collect_sensors()
        assert "temperatures" in result
        assert "fans" in result
        assert "power" in result
        assert isinstance(result["temperatures"], dict)
        assert isinstance(result["fans"], dict)
        assert isinstance(result["power"], dict)

    def test_temperature_unavailable(self):
        """Test temperature collector when sensors unavailable."""
        with patch("psutil.sensors_temperatures", return_value=None):
            result = collect_sensors()
            assert result["temperatures"]["available"] is False

    def test_fan_hwmon_missing(self):
        """Test fan collector when hwmon sysfs missing."""
        with patch("visage.collectors.sensors.Path.exists", return_value=False):
            result = collect_sensors()
            assert result["fans"]["available"] is False

    def test_power_rapl_missing(self):
        """Test power collector when RAPL sysfs missing."""
        with patch("visage.collectors.sensors.Path.exists", return_value=False):
            result = collect_sensors()
            assert result["power"]["available"] is False


class TestCacheCollector:
    def test_normal_collection(self):
        """Test cache collection returns expected structure."""
        result = collect_cache()
        assert "sizes" in result
        assert "l1d" in result
        assert isinstance(result["sizes"], list)
        assert isinstance(result["l1d"], str)

    def test_cpuinfo_unavailable(self):
        """Test cache collector when /proc/cpuinfo unavailable."""
        with patch("visage.collectors.cache.Path.read_text", side_effect=OSError("Cannot read")):
            result = collect_cache()
            assert result["sizes"] == []
            assert result["l1d"] == "unknown"


class TestBatteryCollector:
    def test_normal_collection(self):
        """Test battery collection returns expected structure."""
        result = collect_battery()
        assert "available" in result
        assert "batteries" in result
        assert "percent" in result
        assert "status" in result
        assert isinstance(result["available"], bool)
        assert isinstance(result["batteries"], list)

    def test_no_batteries(self):
        """Test battery collector when no batteries present."""
        with patch("visage.collectors.battery.Path.exists", return_value=False):
            result = collect_battery()
            assert result["available"] is False
            assert result["batteries"] == []

    def test_non_linux_platform(self):
        """Test battery collector on non-Linux platform."""
        with patch("visage.collectors.battery.sys.platform", "win32"):
            result = collect_battery()
            assert result["available"] is False
            assert result["batteries"] == []


class TestPsiCollector:
    def test_normal_collection(self):
        """Test PSI collection returns expected structure."""
        result = collect_psi()
        assert "available" in result
        assert "cpu" in result
        assert "memory" in result
        assert "io" in result
        assert isinstance(result["available"], bool)

    def test_psi_files_unavailable(self):
        """Test PSI collector when /proc/pressure files unavailable."""
        with patch("visage.collectors.psi.sys.platform", "linux"), \
             patch("builtins.open", side_effect=OSError("Cannot open")):
            result = collect_psi()
            # Should return empty dicts for each resource
            assert isinstance(result["cpu"], dict)
            assert isinstance(result["memory"], dict)
            assert isinstance(result["io"], dict)

    def test_non_linux_platform(self):
        """Test PSI collector on non-Linux platform."""
        with patch("visage.collectors.psi.sys.platform", "win32"):
            result = collect_psi()
            assert result["available"] is False


class TestDockerCollector:
    def test_normal_collection(self):
        """Test Docker collection returns expected structure."""
        result = collect_docker()
        assert "available" in result
        assert "containers" in result
        assert isinstance(result["available"], bool)
        assert isinstance(result["containers"], list)

    def test_docker_not_available(self):
        """Test Docker collector when docker command unavailable."""
        with patch("visage.collectors.docker.subprocess.run", side_effect=FileNotFoundError("docker not found")):
            result = collect_docker()
            assert result["available"] is False
            assert result["containers"] == []

    def test_docker_timeout(self):
        """Test Docker collector handles timeout gracefully."""
        with patch("visage.collectors.docker.subprocess.run", side_effect=subprocess.TimeoutExpired("docker", 5)):
            result = collect_docker()
            assert result["available"] is False

    def test_non_linux_platform(self):
        """Test Docker collector on non-Linux platform."""
        with patch("visage.collectors.docker.sys.platform", "win32"):
            result = collect_docker()
            assert result["available"] is False
