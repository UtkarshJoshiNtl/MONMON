# Fish completion for visage

# Disable file completions by default; opt in per-argument below.
complete -c visage -f

# Top-level commands
complete -c visage -n '__fish_use_subcommand' -a benchmark -d 'Run the benchmark suite (default command)'
complete -c visage -n '__fish_use_subcommand' -a watch -d 'Launch the live TUI dashboard'
complete -c visage -n '__fish_use_subcommand' -a serve -d 'Start the remote monitoring HTTP API server'
complete -c visage -n '__fish_use_subcommand' -a export -d 'Snapshot metrics to JSON, JSONL, or CSV'
complete -c visage -n '__fish_use_subcommand' -a ci-gate -d 'Hardware-isolated CI performance gate'

# Global
complete -c visage -l version -d 'Show version'
complete -c visage -l help -d 'Show help message'

# benchmark [preset]
complete -c visage -n '__fish_seen_subcommand_from benchmark; and not __fish_seen_subcommand_from cpu memory disk all' -a 'cpu memory disk all' -d 'Preset'

# watch
complete -c visage -n '__fish_seen_subcommand_from watch' -l config -d 'Path to config JSON' -rF

# serve
complete -c visage -n '__fish_seen_subcommand_from serve' -l remote-host -d 'Server bind address (default: 127.0.0.1)' -r
complete -c visage -n '__fish_seen_subcommand_from serve' -l host -d 'Alias for --remote-host' -r
complete -c visage -n '__fish_seen_subcommand_from serve' -l remote-port -d 'Server port (default: 8090)' -r
complete -c visage -n '__fish_seen_subcommand_from serve' -l port -d 'Alias for --remote-port' -r

# export
complete -c visage -n '__fish_seen_subcommand_from export' -l output -s o -d 'Output path (default: ~/visage_snapshot.json)' -rF
complete -c visage -n '__fish_seen_subcommand_from export' -l format -d 'Snapshot format' -r -a 'json jsonl'
complete -c visage -n '__fish_seen_subcommand_from export' -l export-format -d 'Alias for --format' -r -a 'json jsonl'
complete -c visage -n '__fish_seen_subcommand_from export' -l continuous -d 'Continuous CSV export'
complete -c visage -n '__fish_seen_subcommand_from export' -l export-continuous -d 'Alias for --continuous'
complete -c visage -n '__fish_seen_subcommand_from export' -l interval -d 'Interval in seconds for continuous export' -r
complete -c visage -n '__fish_seen_subcommand_from export' -l export-interval -d 'Alias for --interval' -r

# ci-gate
complete -c visage -n '__fish_seen_subcommand_from ci-gate; and not __fish_seen_any_argument' -a '(__fish_complete_command)' -d 'Executable to benchmark'
set -l gate_opts core iterations max-cv min-ipc max-time max-ipc-drop max-time-increase max-miss-increase baseline save-baseline output-md output-json
for opt in $gate_opts
    switch $opt
        case baseline save-baseline output-md output-json
            complete -c visage -n "__fish_seen_subcommand_from ci-gate" -l $opt -rF
        case '*'
            complete -c visage -n "__fish_seen_subcommand_from ci-gate" -l $opt -r
    end
end
