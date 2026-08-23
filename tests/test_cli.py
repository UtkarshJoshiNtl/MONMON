"""CLI routing tests — subcommand structure and legacy flag compatibility."""

import pytest

import visage.__main__ as cli


# --------------------------------------------------------------------------
# legacy argv translation
# --------------------------------------------------------------------------


def test_translate_passthrough_subcommand():
    assert cli._translate_legacy_argv(["watch"]) == ["watch"]
    assert cli._translate_legacy_argv(["benchmark", "cpu"]) == ["benchmark", "cpu"]


def test_translate_passthrough_help_version():
    for flag in ("-h", "--help", "--version"):
        assert cli._translate_legacy_argv([flag]) == [flag]


def test_translate_benchmark_flag():
    assert cli._translate_legacy_argv(["--benchmark"]) == ["benchmark"]
    assert cli._translate_legacy_argv(["--benchmark", "cpu"]) == ["benchmark", "cpu"]


def test_translate_remote_flag():
    argv = cli._translate_legacy_argv(["--remote", "--remote-port", "9090"])
    assert argv == ["serve", "--remote", "--remote-port", "9090"]


def test_translate_export_flags():
    assert cli._translate_legacy_argv(["--export"])[:1] == ["export"]
    assert cli._translate_legacy_argv(["--export-continuous"])[:1] == ["export"]


def test_translate_ci_test_moves_executable_to_positional():
    argv = cli._translate_legacy_argv(
        ["--ci-test", "./bin/app", "--test-args", "a", "b", "--core", "3"]
    )
    assert argv[0] == "ci-gate"
    assert argv[1] == "./bin/app"
    assert "--core" in argv
    assert "3" in argv
    assert "--test-args" not in argv
    assert "--ci-test" not in argv


def test_translate_ci_test_requires_value():
    with pytest.raises(SystemExit):
        cli._translate_legacy_argv(["--ci-test"])


def test_translate_config_implies_watch():
    assert cli._translate_legacy_argv(["--config", "x.json"]) == [
        "watch",
        "--config",
        "x.json",
    ]


def test_translate_unknown_left_alone():
    argv = ["frobnicate"]
    assert cli._translate_legacy_argv(argv) == argv


# --------------------------------------------------------------------------
# routing
# --------------------------------------------------------------------------


@pytest.fixture()
def handlers(monkeypatch):
    calls = {}

    def fake_benchmark(preset="all"):
        calls["benchmark"] = preset

    def fake_dashboard(config_path=None):
        calls["dashboard"] = config_path

    def fake_remote(host, port):
        calls["remote"] = (host, port)

    def fake_export(path, fmt):
        calls["export"] = (path, fmt)

    def fake_continuous(path, interval):
        calls["continuous"] = (path, interval)

    def fake_ci(args):
        calls["ci"] = args

    monkeypatch.setattr(cli, "_run_benchmark", fake_benchmark)
    monkeypatch.setattr(cli, "_run_dashboard", fake_dashboard)
    monkeypatch.setattr(cli, "_run_remote", fake_remote)
    monkeypatch.setattr(cli, "_run_export", fake_export)
    monkeypatch.setattr(cli, "_run_export_continuous", fake_continuous)
    monkeypatch.setattr(cli, "_run_ci_gate_cli", fake_ci)
    return calls


def test_no_args_runs_benchmark(handlers):
    cli.main([])
    assert handlers["benchmark"] == "all"


def test_benchmark_default_preset(handlers):
    cli.main(["benchmark"])
    assert handlers["benchmark"] == "all"


@pytest.mark.parametrize("preset", ["cpu", "memory", "disk"])
def test_benchmark_preset_routing(handlers, preset):
    cli.main(["benchmark", preset])
    assert handlers["benchmark"] == preset


def test_benchmark_rejects_unknown_preset():
    with pytest.raises(SystemExit):
        cli.main(["benchmark", "gpu"])


def test_watch_routes_with_config(handlers):
    cli.main(["watch", "--config", "/tmp/cfg.json"])
    assert handlers["dashboard"] == "/tmp/cfg.json"


def test_serve_defaults(handlers):
    cli.main(["serve"])
    assert handlers["remote"] == ("127.0.0.1", 8090)


def test_serve_custom_port_and_host(handlers):
    cli.main(["serve", "--remote-port", "9090", "--remote-host", "0.0.0.0"])
    assert handlers["remote"] == ("0.0.0.0", 9090)


def test_serve_short_aliases(handlers):
    cli.main(["serve", "--port", "7000", "--host", "10.0.0.1"])
    assert handlers["remote"] == ("10.0.0.1", 7000)


def test_export_routes_json(handlers, tmp_path):
    out = tmp_path / "snap.json"
    cli.main(["export", "--output", str(out)])
    assert handlers["export"] == (str(out), "json")


def test_export_jsonl_format_alias(handlers, tmp_path):
    out = tmp_path / "snap.jsonl"
    cli.main(["export", "--export-format", "jsonl", "--output", str(out)])
    assert handlers["export"] == (str(out), "jsonl")


def test_export_continuous_routing(handlers, tmp_path):
    out = tmp_path / "m.csv"
    cli.main(["export", "--continuous", "--interval", "2.5", "--output", str(out)])
    assert handlers["continuous"] == (str(out), 2.5)


def test_legacy_export_flag_routes(handlers, tmp_path):
    out = tmp_path / "legacy.json"
    cli.main(["--export", "--output", str(out)])
    assert handlers["export"] == (str(out), "json")


def test_legacy_remote_flag_routes(handlers):
    cli.main(["--remote", "--remote-port", "8123"])
    assert handlers["remote"] == ("127.0.0.1", 8123)


def test_legacy_benchmark_flag_routes(handlers):
    cli.main(["--benchmark"])
    assert handlers["benchmark"] == "all"


def test_legacy_config_flag_routes_to_watch(handlers):
    cli.main(["--config", "/tmp/legacy.json"])
    assert handlers["dashboard"] == "/tmp/legacy.json"


def test_ci_gate_args_reach_handler(handlers):
    cli.main(
        [
            "ci-gate",
            "./bin/app",
            "--core", "3",
            "--iterations", "5",
            "--max-cv", "1.5",
            "--min-ipc", "0.9",
            "--max-time", "4.0",
            "--max-ipc-drop", "5",
            "--max-time-increase", "6",
            "--max-miss-increase", "7",
            "--baseline", "base.json",
            "--save-baseline", "new.json",
            "--output-md", "sum.md",
            "--output-json", "rep.json",
        ]
    )
    args = handlers["ci"]
    assert args.executable == "./bin/app"
    assert args.test_args == []
    assert args.core == 3
    assert args.iterations == 5
    assert args.max_cv == 1.5
    assert args.min_ipc == 0.9
    assert args.max_time == 4.0
    assert args.max_ipc_drop == 5
    assert args.max_time_increase == 6
    assert args.max_miss_increase == 7
    assert args.baseline == "base.json"
    assert args.save_baseline == "new.json"
    assert args.output_md == "sum.md"
    assert args.output_json == "rep.json"


def test_ci_gate_test_args_after_double_dash(handlers):
    cli.main(["ci-gate", "./bin/app", "--", "--mode", "fast", "x"])
    args = handlers["ci"]
    assert args.executable == "./bin/app"
    assert args.test_args == ["--mode", "fast", "x"]


def test_legacy_ci_test_end_to_end_routing(handlers):
    cli.main(
        ["--ci-test", "./bin/engine", "--test-args", "--threads", "2", "--core", "1"]
    )
    args = handlers["ci"]
    assert args.executable == "./bin/engine"
    assert args.core == 1


def test_legacy_ci_test_leading_dash_args_via_double_dash(handlers):
    """Leading-dash args need '--' (argparse limitation, same as the old CLI)."""
    cli.main(["ci-gate", "./bin/engine", "--core", "1", "--", "--threads", "2"])
    args = handlers["ci"]
    assert args.executable == "./bin/engine"
    assert args.test_args == ["--threads", "2"]
    assert args.core == 1


def test_unknown_command_errors():
    with pytest.raises(SystemExit):
        cli.main(["repl"])


def test_version_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert "visage" in capsys.readouterr().out


# --------------------------------------------------------------------------
# real handler smoke tests
# --------------------------------------------------------------------------


def test_run_benchmark_preset_cpu_smoke(capsys):
    """The real CPU benchmark path must run and print a table."""
    cli._run_benchmark("cpu")
    out = capsys.readouterr().out
    assert "CPU" in out
    assert "Score" in out
