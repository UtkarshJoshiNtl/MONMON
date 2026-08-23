# Bash completion for visage
_visage_completion() {
    local cur prev commands
    COMPREPLY=()
    cur="${COMP_WORDS[COMP_CWORD]}"
    prev="${COMP_WORDS[COMP_CWORD-1]}"
    commands="benchmark watch serve export ci-gate"

    # Subcommand-specific flags
    if [[ "${COMP_WORDS[1]}" == "serve" ]]; then
        case "${prev}" in
            --remote-host|--host|--remote-port|--port) COMPREPLY=(); return 0 ;;
        esac
        if [[ "${cur}" == -* ]]; then
            COMPREPLY=( $(compgen -W "--remote-host --host --remote-port --port --help" -- "${cur}") )
            return 0
        fi
    fi

    if [[ "${COMP_WORDS[1]}" == "export" ]]; then
        case "${prev}" in
            --output|-o|--interval|--export-interval) COMPREPLY=(); return 0 ;;
            --format|--export-format)
                COMPREPLY=( $(compgen -W "json jsonl" -- "${cur}") )
                return 0
                ;;
        esac
        if [[ "${cur}" == -* ]]; then
            COMPREPLY=( $(compgen -W "--output -o --format --export-format --continuous --export-continuous --interval --export-interval --help" -- "${cur}") )
            return 0
        fi
    fi

    if [[ "${COMP_WORDS[1]}" == "watch" ]]; then
        case "${prev}" in
            --config) COMPREPLY=( $(compgen -f -- "${cur}") ); return 0 ;;
        esac
        if [[ "${cur}" == -* ]]; then
            COMPREPLY=( $(compgen -W "--config --help" -- "${cur}") )
            return 0
        fi
    fi

    if [[ "${COMP_WORDS[1]}" == "ci-gate" ]]; then
        case "${prev}" in
            --core|--iterations|--max-cv|--min-ipc|--max-time|--max-ipc-drop|--max-time-increase|--max-miss-increase|--baseline|--save-baseline|--output-md|--output-json)
                COMPREPLY=()
                return 0
                ;;
            --baseline|--save-baseline|--output-md|--output-json)
                COMPREPLY=( $(compgen -f -- "${cur}") )
                return 0
                ;;
        esac
        if [[ "${cur}" == -* ]]; then
            COMPREPLY=( $(compgen -W "--core --iterations --max-cv --min-ipc --max-time --max-ipc-drop --max-time-increase --max-miss-increase --baseline --save-baseline --output-md --output-json --help" -- "${cur}") )
            return 0
        fi
        # Complete executable for the first positional argument
        if [[ ${#COMP_WORDS[@]} -eq 3 || ( ${#COMP_WORDS[@]} -eq 2 ) ]]; then
            COMPREPLY=( $(compgen -f -- "${cur}") )
            return 0
        fi
        return 0
    fi

    # Top level: subcommands, presets after benchmark, legacy flags
    case "${prev}" in
        benchmark)
            COMPREPLY=( $(compgen -W "cpu memory disk all" -- "${cur}") )
            return 0
            ;;
        --ci-test)
            COMPREPLY=( $(compgen -f -- "${cur}") )
            return 0
            ;;
        --config|--output)
            COMPREPLY=( $(compgen -f -- "${cur}") )
            return 0
            ;;
        --export-format)
            COMPREPLY=( $(compgen -W "json jsonl" -- "${cur}") )
            return 0
            ;;
    esac

    if [[ "${cur}" == -* ]]; then
        COMPREPLY=( $(compgen -W "--benchmark --remote --remote-host --remote-port --export --export-continuous --export-interval --export-format --output --config --ci-test --test-args --version --help" -- "${cur}") )
        return 0
    fi

    if [[ ${#COMP_WORDS[@]} -eq 2 && " ${commands} " != *" ${prev} "* ]]; then
        COMPREPLY=( $(compgen -W "${commands}" -- "${cur}") )
    elif [[ "${COMP_WORDS[1]}" == "benchmark" ]]; then
        COMPREPLY=( $(compgen -W "cpu memory disk all" -- "${cur}") )
    fi
}

complete -F _visage_completion visage
