#compdef visage

_visage() {
    local -a commands
    commands=(
        'benchmark:run the benchmark suite (default command)'
        'watch:launch the live TUI dashboard'
        'serve:start the remote monitoring HTTP API server'
        'export:snapshot metrics to JSON, JSONL, or CSV'
        'ci-gate:hardware-isolated CI performance gate on an executable'
    )

    _arguments -C \
        '--version[Show version]' \
        '1:command:->cmd' \
        '*::arg:->args'

    case "$state" in
        cmd)
            _describe -t commands 'visage command' commands
            ;;
        args)
            case $words[1] in
                benchmark)
                    _values 'preset' cpu memory disk all
                    ;;
                watch)
                    _arguments \
                        '--config[Path to config JSON]:path:_files' \
                        '--help[Show help]'
                    ;;
                serve)
                    _arguments \
                        '(--remote-host --host)'{--remote-host,--host}'[Server bind address]:host:' \
                        '(--remote-port --port)'{--remote-port,--port}'[Server port]:port:' \
                        '--help[Show help]'
                    ;;
                export)
                    _arguments \
                        '(--output -o)'{--output,-o}'[Output path]:path:_files' \
                        '(--format --export-format)'{--format,--export-format}'[Snapshot format]:format:(json jsonl)' \
                        '(--continuous --export-continuous)'{--continuous,--export-continuous}'[Continuous CSV export]' \
                        '(--interval --export-interval)'{--interval,--export-interval}'[Interval in seconds for continuous export]:seconds:' \
                        '--help[Show help]'
                    ;;
                ci-gate)
                    _arguments \
                        '1:executable:_files' \
                        '*:test argument:' \
                        '--core[Target CPU core index]:core:' \
                        '--iterations[Number of iterations]:iterations:' \
                        '--max-cv[Max allowable noise CV percentage]:pct:' \
                        '--min-ipc[Minimum required IPC assertion]:ipc:' \
                        '--max-time[Maximum allowed mean wall time in seconds]:seconds:' \
                        '--max-ipc-drop[Max allowed IPC drop percentage under baseline]:pct:' \
                        '--max-time-increase[Max allowed wall time increase percentage over baseline]:pct:' \
                        '--max-miss-increase[Max allowed cache miss increase percentage over baseline]:pct:' \
                        '--baseline[Path to baseline benchmark JSON]:path:_files' \
                        '--save-baseline[Path to save current run as baseline JSON]:path:_files' \
                        '--output-md[Path to write GitHub Actions markdown summary]:path:_files' \
                        '--output-json[Path to write JSON benchmark summary report]:path:_files' \
                        '--help[Show help]'
                    ;;
            esac
            ;;
    esac
}

_compdef visage
