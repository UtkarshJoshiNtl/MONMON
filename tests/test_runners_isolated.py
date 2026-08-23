"""Tests for visage benchmark runners — isolation, cleanup, and noise filtering."""

import pytest
from unittest.mock import patch, MagicMock, PropertyMock
from visage.runners.isolated import run_isolated, run_benchmark, CpuCage, CpufreqLock, BenchmarkResult, BenchmarkSummary


class TestCpufreqLock:
    def test_unlock_when_not_locked(self):
        """Test unlock is safe when not locked."""
        lock = CpufreqLock(0, 3000000)
        lock.unlock()  # Should not crash

    def test_locked_property(self):
        """Test locked property reflects state."""
        lock = CpufreqLock(0, 3000000)
        assert not lock.locked


class TestCpuCage:
    def test_setup_and_teardown(self):
        """Test cgroup setup and teardown."""
        with patch("visage.runners.isolated.os.path.isdir", return_value=True), \
             patch("visage.runners.isolated.os.access", return_value=True), \
             patch("visage.runners.isolated.os.makedirs"), \
             patch("builtins.open", MagicMock()), \
             patch("visage.runners.isolated.os.rmdir"):

            cage = CpuCage(0)
            cage.setup()
            cage.teardown()
            # Should not crash

    def test_context_manager(self):
        """Test CpuCage as context manager."""
        with patch("visage.runners.isolated.os.path.isdir", return_value=True), \
             patch("visage.runners.isolated.os.access", return_value=True), \
             patch("visage.runners.isolated.os.makedirs"), \
             patch("builtins.open", MagicMock()), \
             patch("visage.runners.isolated.os.rmdir"):

            with CpuCage(0) as cage:
                assert cage is not None
            # Teardown should run automatically

    def test_isolated_flag(self):
        """Test isolated flag reflects cgroup success."""
        with patch("visage.runners.isolated.os.path.isdir", return_value=False):
            cage = CpuCage(0)
            cage.setup()
            assert not cage.isolated


class TestBenchmarkResult:
    def test_ipc_calculation(self):
        """Test IPC is calculated correctly."""
        result = BenchmarkResult(
            returncode=0,
            wall_time=1.0,
            cycles=1000000,
            instructions=2000000,
        )
        assert result.ipc == 2.0

    def test_ipc_zero_cycles(self):
        """Test IPC is 0 when cycles is 0."""
        result = BenchmarkResult(
            returncode=0,
            wall_time=1.0,
            cycles=0,
            instructions=1000000,
        )
        assert result.ipc == 0.0

    def test_rates_calculation(self):
        """Test rates are calculated correctly."""
        result = BenchmarkResult(
            returncode=0,
            wall_time=1.0,
            cycles=1000000,
            instructions=2000000,
            cache_misses=1000,
        )
        assert result.cycles_per_sec == 1000000.0
        assert result.inst_per_sec == 2000000.0
        assert result.miss_per_sec == 1000.0


class TestBenchmarkSummary:
    def test_noise_detection(self):
        """Test noise flag when CV exceeds threshold."""
        summary = BenchmarkSummary(
            iterations=10,
            ipc_values=[1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 5.0],  # High variance
            ipc_mean=1.4,
            ipc_std=1.2,
            time_mean=1.0,
            time_std=0.1,
            max_sigma_pct=50.0,  # 50% threshold
        )
        # CV = 1.2 / 1.4 * 100 = 85.7% > 50%
        assert summary.noisy is True

    def test_no_noise_when_stable(self):
        """Test noise flag is False when metrics are stable."""
        summary = BenchmarkSummary(
            iterations=10,
            ipc_values=[1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
            ipc_mean=1.0,
            ipc_std=0.0,
            time_mean=1.0,
            time_std=0.0,
            max_sigma_pct=1.0,
        )
        assert summary.noisy is False

    def test_zero_mean_handling(self):
        """Test zero mean doesn't cause division by zero."""
        summary = BenchmarkSummary(
            iterations=10,
            ipc_values=[0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            ipc_mean=0.0,
            ipc_std=0.0,
            time_mean=1.0,
            time_std=0.1,
            max_sigma_pct=1.0,
        )
        # Zero mean is skipped in noise calculation, so noisy depends on time_std
        # CV for time = 0.1 / 1.0 * 100 = 10% > 1%
        assert summary.noisy is True


class TestRunIsolated:
    def test_unprivileged_fallback(self):
        """Test fallback when counters unavailable."""
        with patch("visage.runners.isolated.HardwareCounter", side_effect=OSError("No permission")), \
             patch("visage.runners.isolated.CpuCage") as mock_cage, \
             patch("visage.runners.isolated.subprocess.Popen") as mock_popen, \
             patch("visage.runners.isolated.shutil.which", return_value="/bin/sleep"):

            mock_proc = MagicMock()
            mock_proc.wait.return_value = 0
            mock_proc.pid = 1234
            mock_popen.return_value = mock_proc

            mock_cage_instance = MagicMock()
            mock_cage.return_value.__enter__.return_value = mock_cage_instance

            result = run_isolated("sleep", args=["0.1"], core_id=0)

            assert result.available is False
            assert result.cycles == 0


class TestRunBenchmark:
    def test_unprivileged_fallback(self):
        """Test fallback when counters unavailable."""
        with patch("visage.runners.isolated.HardwareCounter", side_effect=OSError("No permission")), \
             patch("visage.runners.isolated.CpuCage") as mock_cage, \
             patch("visage.runners.isolated.subprocess.Popen") as mock_popen, \
             patch("visage.runners.isolated.shutil.which", return_value="/bin/sleep"):

            mock_proc = MagicMock()
            mock_proc.wait.return_value = 0
            mock_proc.pid = 1234
            mock_popen.return_value = mock_proc

            mock_cage_instance = MagicMock()
            mock_cage.return_value.__enter__.return_value = mock_cage_instance

            summary = run_benchmark("sleep", args=["0.1"], core_id=0, iterations=3)

            assert summary.available is False
            assert summary.cycles == [0, 0, 0]
