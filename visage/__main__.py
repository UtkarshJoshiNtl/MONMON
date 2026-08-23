"""Entry point for ``python -m visage`` and the ``visage`` console script.

Command structure
-----------------
    visage                        # Run benchmarks (default action)
    visage benchmark [preset]     # Run benchmarks: cpu | memory | disk | all
    visage watch                  # Launch the live TUI dashboard
    visage serve                  # Start the remote monitoring HTTP server
    visage export                 # Snapshot metrics to JSON / JSONL / CSV
    visage ci-gate EXECUTABLE     # Hardware-isolated CI performance gate

Legacy boolean flags from earlier releases (--benchmark, --remote, --export,
--export-continuous, --ci-test) are still accepted and mapped to the
corresponding subcommand automatically.
"""

import argparse
import signal
import sys
import time
from pathlib import Path

from visage import __version__ as _VISAGE_VERSION

_SUBCOMMANDS = ("benchmark", "watch", "serve", "export", "ci-gate")

_CI_GATE_FLAGS = {
    "--core", "--iterations", "--max-cv", "--min-ipc", "--max-time",
    "--max-ipc-drop", "--max-time-increase", "--max-miss-increase",
    "--baseline", "--save-baseline", "--output-md", "--output-json",
    "-h", "--help",
}


def _translate_legacy_argv(argv: list[str]) -> list[str]:
    """Map pre-subcommand boolean flags onto their new subcommands.

    Keeps one-command workflows working: ``visage --benchmark`` becomes
    ``visage benchmark``, ``visage --ci-test X --test-args ...`` becomes
    ``visage ci-gate X ...``, and so on.
    """
    if not argv:
        return argv

    first = argv[0]
    if first in ("-h", "--help", "--version") or first in _SUBCOMMANDS:
        return argv

    tokens = list(argv)

    if "--ci-test" in tokens:
        idx = tokens.index("--ci-test")
        if idx + 1 >= len(tokens):
            raise SystemExit(
                "visage: error: --ci-test requires an EXECUTABLE argument"
            )
        executable = tokens[idx + 1]
        del tokens[idx : idx + 2]

        pre: list[str] = []
        test_arg_values: list[str] = []
        rest: list[str] = []
        if "--test-args" in tokens:
            t_idx = tokens.index("--test-args")
            pre = tokens[:t_idx]
            rest = tokens[t_idx + 1 :]
            while rest and rest[0] not in _CI_GATE_FLAGS:
                test_arg_values.append(rest.pop(0))
        else:
            pre = tokens

        # Gate flags must come BEFORE the '--' separator: argparse sends
        # everything after '--' to positionals.
        return [
            "ci-gate",
            executable,
            *pre,
            *rest,
            *(["--"] if test_arg_values else []),
            *test_arg_values,
        ]

    if "--remote" in tokens:
        return ["serve", *tokens]

    if "--export" in tokens or "--export-continuous" in tokens:
        return ["export", *tokens]

    if "--benchmark" in tokens:
        tokens.remove("--benchmark")
        return ["benchmark", *tokens]

    if "--config" in tokens:
        return ["watch", *tokens]

    return tokens


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="visage",
        description=(
            "Reproducible, hardware-isolated benchmarking for Linux, "
            "with full system context attached to every result."
        ),
        epilog=(
            "command structure:\n"
            "  visage                    run the benchmark suite (default)\n"
            "  visage benchmark [preset] run cpu | memory | disk | all\n"
            "  visage watch              live TUI dashboard\n"
            "  visage serve              remote monitoring HTTP API\n"
            "  visage export             snapshot metrics to JSON/JSONL/CSV\n"
            "  visage ci-gate EXECUTABLE hardware-isolated CI performance gate\n"
            "\n"
            "legacy flags (--benchmark, --remote, --export, --export-continuous,\n"
            "--ci-test) are still accepted and routed to their new subcommand."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"visage {_VISAGE_VERSION}",
    )
    parser.set_defaults(command=None)

    subs = parser.add_subparsers(dest="command", metavar="COMMAND")

    p_bench = subs.add_parser(
        "benchmark",
        help="run the benchmark suite (default command)",
        description=(
            "Run CPU, memory, and disk benchmarks inline and print scored "
            "results. This is the default action when no command is given."
        ),
    )
    p_bench.add_argument(
        "preset",
        nargs="?",
        default="all",
        choices=["cpu", "memory", "disk", "all"],
        help="which benchmark(s) to run (default: all)",
    )

    p_watch = subs.add_parser(
        "watch",
        help="launch the live TUI dashboard",
        description=(
            "Launch the interactive terminal dashboard (previously the "
            "default behavior of bare 'visage')."
        ),
    )
    p_watch.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to config JSON",
    )

    p_serve = subs.add_parser(
        "serve",
        help="start the remote monitoring HTTP API server",
        description="Start the remote monitoring HTTP/WebSocket server.",
    )
    p_serve.add_argument(
        "--remote",
        action="store_true",
        dest="remote_legacy",
        default=False,
        help=argparse.SUPPRESS,  # legacy no-op flag absorbed by 'serve'
    )
    p_serve.add_argument(
        "--remote-host",
        "--host",
        type=str,
        dest="remote_host",
        default="127.0.0.1",
        help="Server bind address (default: 127.0.0.1)",
    )
    p_serve.add_argument(
        "--remote-port",
        "--port",
        type=int,
        dest="remote_port",
        default=8090,
        help="Server port (default: 8090)",
    )

    p_export = subs.add_parser(
        "export",
        help="snapshot metrics to JSON, JSON Lines, or CSV",
        description=(
            "Write a metrics snapshot to a file. One-shot JSON/JSONL by "
            "default; pass --continuous for interval CSV output."
        ),
    )
    p_export.add_argument(
        "--export",
        action="store_true",
        dest="export_legacy",
        default=False,
        help=argparse.SUPPRESS,  # legacy no-op flag absorbed by 'export'
    )
    p_export.add_argument(
        "--output",
        "-o",
        type=str,
        default=str(Path.home() / "visage_snapshot.json"),
        help="Output path (default: ~/visage_snapshot.json)",
    )
    p_export.add_argument(
        "--format",
        "--export-format",
        type=str,
        dest="format",
        choices=["json", "jsonl"],
        default="json",
        help="Snapshot format: json (single file) or jsonl (one object per line)",
    )
    p_export.add_argument(
        "--continuous",
        "--export-continuous",
        action="store_true",
        dest="continuous",
        help="Continuously append CSV rows instead of writing one snapshot",
    )
    p_export.add_argument(
        "--interval",
        "--export-interval",
        type=float,
        dest="interval",
        default=5.0,
        help="Interval in seconds for --continuous export (default: 5.0)",
    )

    p_ci = subs.add_parser(
        "ci-gate",
        help="hardware-isolated CI performance gate on EXECUTABLE",
        description=(
            "Run EXECUTABLE repeatedly on an isolated core with PMU counters, "
            "then assert noise/statistical/regression thresholds. Exits 0 on "
            "pass, 1 on regression. Arguments after '--' are passed to "
            "EXECUTABLE."
        ),
    )
    p_ci.add_argument(
        "executable",
        type=str,
        metavar="EXECUTABLE",
        help="Executable to benchmark",
    )
    p_ci.add_argument(
        "test_args",
        nargs="*",
        default=[],
        help="Arguments passed to EXECUTABLE (use '--' to lead with flags)",
    )
    p_ci.add_argument(
        "--core",
        type=int,
        default=0,
        help="Target CPU core index for isolated benchmarking (default: 0)",
    )
    p_ci.add_argument(
        "--iterations",
        type=int,
        default=10,
        help="Number of iterations for benchmarking (default: 10)",
    )
    p_ci.add_argument(
        "--max-cv",
        type=float,
        default=2.0,
        help="Max allowable noise CV percentage (default: 2.0%%)",
    )
    p_ci.add_argument(
        "--min-ipc",
        type=float,
        default=None,
        help="Minimum required IPC assertion",
    )
    p_ci.add_argument(
        "--max-time",
        type=float,
        default=None,
        help="Maximum allowed mean wall time in seconds",
    )
    p_ci.add_argument(
        "--max-ipc-drop",
        type=float,
        default=None,
        help="Max allowed IPC drop percentage under baseline",
    )
    p_ci.add_argument(
        "--max-time-increase",
        type=float,
        default=None,
        help="Max allowed wall time increase percentage over baseline",
    )
    p_ci.add_argument(
        "--max-miss-increase",
        type=float,
        default=None,
        help="Max allowed cache miss increase percentage over baseline",
    )
    p_ci.add_argument(
        "--baseline",
        type=str,
        default=None,
        help="Path to baseline benchmark JSON file",
    )
    p_ci.add_argument(
        "--save-baseline",
        type=str,
        default=None,
        help="Path to save current run as baseline JSON",
    )
    p_ci.add_argument(
        "--output-md",
        type=str,
        default=None,
        help="Path to write GitHub Actions markdown summary report",
    )
    p_ci.add_argument(
        "--output-json",
        type=str,
        default=None,
        help="Path to write JSON benchmark summary report",
    )

    return parser


def main(argv: list[str] | None = None) -> None:
    raw = list(sys.argv[1:]) if argv is None else list(argv)
    args = _build_parser().parse_args(_translate_legacy_argv(raw))

    if args.command is None:
        # Default action per project scope: running visage runs a benchmark.
        _run_benchmark("all")
    elif args.command == "benchmark":
        _run_benchmark(args.preset)
    elif args.command == "watch":
        _run_dashboard(args.config)
    elif args.command == "serve":
        _run_remote(args.remote_host, args.remote_port)
    elif args.command == "export":
        if args.continuous:
            _run_export_continuous(args.output, args.interval)
        else:
            _run_export(args.output, args.format)
    elif args.command == "ci-gate":
        _run_ci_gate_cli(args)


def _run_ci_gate_cli(args: argparse.Namespace) -> None:
    from rich.console import Console
    from visage.runners.ci import CiGateConfig, run_ci_gate

    console = Console()
    cfg = CiGateConfig(
        executable=args.executable,
        args=args.test_args,
        core_id=args.core,
        iterations=args.iterations,
        max_cv_pct=args.max_cv,
        min_ipc=args.min_ipc,
        max_time_s=args.max_time,
        max_ipc_drop_pct=args.max_ipc_drop,
        max_time_increase_pct=args.max_time_increase,
        max_miss_increase_pct=args.max_miss_increase,
        baseline_path=args.baseline,
        save_baseline_path=args.save_baseline,
        output_md_path=args.output_md,
        output_json_path=args.output_json,
    )

    console.print(f"[bold cyan]Visage CI Gate[/] Running [bold]{cfg.executable}[/] ({cfg.iterations} iterations on core {cfg.core_id})...")
    result = run_ci_gate(cfg)

    if result.passed:
        console.print("[bold green]\u2705 CI Performance Gate Passed![/]")
        console.print(f"Wall Time: [yellow]{result.summary.time_mean:.4f}s[/] (\u03c3={result.summary.time_std:.4f})  IPC: [yellow]{result.summary.ipc_mean:.3f}[/]")
        sys.exit(0)
    else:
        console.print("[bold red]\u274c CI Performance Gate FAILED![/]")
        for v in result.violations:
            console.print(f"  [red]\u2022 {v}[/]")
        sys.exit(1)


def _run_dashboard(config_path: str | None = None) -> None:
    from visage.app import VisageApp

    app = VisageApp(config_path=config_path)
    sys.exit(app.run())


def _print_system_spec_header(console) -> None:
    """Print the one-time-per-run system-spec header for benchmark output."""
    from rich.table import Table

    from visage.collectors.system import collect_system_spec, summarize_spec

    try:
        spec = collect_system_spec()
    except Exception:
        return
    table = Table(title="System Context", box=None, show_header=False)
    table.add_column(style="dim")
    table.add_column()
    for line in summarize_spec(spec):
        key, _, val = line.partition(": ")
        table.add_row(key, val)
    console.print(table)
    console.print()


def _run_benchmark(preset: str = "all") -> None:
    from rich.console import Console
    from rich.table import Table

    from visage.benchmark.runner import BenchmarkRunner

    console = Console()
    runner = BenchmarkRunner()

    suites = {
        "cpu": ("CPU", runner.cpu),
        "memory": ("Memory", runner.memory),
        "disk": ("Disk", runner.disk),
    }
    selected = list(suites.values()) if preset == "all" else [suites[preset]]

    label = preset.upper() if preset != "all" else "Benchmark Suite"
    console.print(f"[bold]Visage {label}[/]\n")
    _print_system_spec_header(console)

    for name, method in selected:
        with console.status(f"Running {name.lower()} benchmark..."):
            result = method()
        table = Table(title=name, box=None)
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="yellow")
        for key, val in result.items():
            if key == "score":
                table.add_row("Score", str(val))
            elif "bandwidth" in key and isinstance(val, (int, float)):
                from visage.util import format_rate
                table.add_row(key.replace("_", " ").title(), format_rate(val))
            elif isinstance(val, float):
                table.add_row(key.replace("_", " ").title(), f"{val:.2f}")
            else:
                table.add_row(key.replace("_", " ").title(), str(val))
        console.print(table)
        console.print()


def _run_remote(host: str = "127.0.0.1", port: int = 8090) -> None:
    from visage.remote.server import serve

    print(f"Starting Visage remote monitoring on {host}:{port}...")
    serve(host=host, port=port)


def _run_export(path: str, fmt: str = "json") -> None:
    from visage.collectors import cpu, disk, gpu, memory, network, process
    from visage.collectors.sensors import collect as collect_sensors
    from visage.collectors.battery import collect as collect_battery
    from visage.export.exporter import export_json, export_json_lines

    snapshot = {
        "cpu": cpu.collect(),
        "memory": memory.collect(),
        "disk": disk.collect(),
        "network": network.collect(),
        "gpu": gpu.collect(),
        "processes": process.collect(top_n=20),
        "sensors": collect_sensors(),
        "battery": collect_battery(),
    }

    if fmt == "jsonl":
        result = export_json_lines(path, snapshot)
    else:
        result = export_json(snapshot, path)
    print(f"Snapshot written to {result}")


def _run_export_continuous(path: str, interval: float) -> None:
    from visage.collectors import cpu, disk, memory, network
    from visage.export.exporter import export_csv

    print(f"Continuous export to {path} every {interval}s (Ctrl+C to stop)...")
    running = True

    def _stop(sig, frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    while running:
        cpu_data = cpu.collect()
        mem_data = memory.collect()
        disk_data = disk.collect()
        net_data = network.collect()
        snapshot = {
            "timestamp": time.time(),
            "cpu_percent": cpu_data.get("percent", 0),
            "mem_percent": mem_data.get("percent", 0),
            "mem_used": mem_data.get("used", 0),
            "disk_read": disk_data.get("total", {}).get("read_bytes", 0),
            "disk_write": disk_data.get("total", {}).get("write_bytes", 0),
            "net_recv": net_data.get("total", {}).get("bytes_recv", 0),
            "net_sent": net_data.get("total", {}).get("bytes_sent", 0),
        }
        export_csv([snapshot], path)
        time.sleep(interval)

    print(f"\nExport stopped. Data written to {path}")


if __name__ == "__main__":
    main()
