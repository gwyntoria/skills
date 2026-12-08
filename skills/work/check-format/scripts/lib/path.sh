# shellcheck shell=bash

# Extend PATH for non-login, non-interactive shells on Linux/Ubuntu and macOS
# without overriding caller-supplied entries placed ahead of system directories.

_final_check_version_gt() {
    local a=${1#v} b=${2#v}
    local -a pa pb
    IFS=. read -ra pa <<<"$a"
    IFS=. read -ra pb <<<"$b"
    local i va vb
    for i in 0 1 2; do
        va=${pa[i]:-0}
        vb=${pb[i]:-0}
        va=${va%%[^0-9]*}
        vb=${vb%%[^0-9]*}
        va=${va:-0}
        vb=${vb:-0}
        if ((10#$va != 10#$vb)); then
            ((10#$va > 10#$vb))
            return
        fi
    done
    return 1
}

_final_check_npm_prefix_bin() {
    local prefix=${NPM_CONFIG_PREFIX:-${npm_config_prefix:-}}
    if [[ -z $prefix ]]; then
        local npmrc=${NPM_CONFIG_USERCONFIG:-${HOME:+$HOME/.npmrc}}
        if [[ -n $npmrc && -r $npmrc ]]; then
            local comment_pattern='^[[:space:]]*([#;]|$)'
            local prefix_pattern='^[[:space:]]*prefix[[:space:]]*=[[:space:]]*(.*)$'
            local line value
            while IFS= read -r line || [[ -n $line ]]; do
                line=${line%$'\r'}
                [[ $line =~ $comment_pattern ]] && continue
                if [[ $line =~ $prefix_pattern ]]; then
                    value=${BASH_REMATCH[1]}
                    value=${value%"${value##*[![:space:]]}"}
                    if [[ ($value == \"*\" && ${#value} -ge 2) ||
                        ($value == \'*\' && ${#value} -ge 2) ]]; then
                        value=${value:1:${#value}-2}
                    fi
                    prefix=$value
                fi
            done <"$npmrc"
        fi
    fi

    [[ -n $prefix ]] || return 1
    if [[ -n ${HOME:-} ]]; then
        prefix=${prefix//\$\{HOME\}/$HOME}
        case $prefix in
        '~') prefix=$HOME ;;
        \~/*) prefix="$HOME/${prefix#\~/}" ;;
        esac
    fi
    prefix=${prefix%/}
    [[ -n $prefix ]] || return 1
    printf '%s/bin\n' "$prefix"
}

_final_check_nvm_node_bin() {
    local nvm_dir=${NVM_DIR:-${HOME:+$HOME/.nvm}}
    [[ -n $nvm_dir && -d $nvm_dir/versions/node ]] || return 1

    local target='' depth=0 alias_file
    if [[ -r $nvm_dir/alias/default ]]; then
        IFS= read -r target <"$nvm_dir/alias/default" || true
        target=${target%$'\r'}
        target=${target#"${target%%[![:space:]]*}"}
        target=${target%"${target##*[![:space:]]}"}
    fi
    while [[ -n $target && $depth -lt 8 ]]; do
        alias_file="$nvm_dir/alias/$target"
        if [[ -r $alias_file && -f $alias_file ]]; then
            IFS= read -r target <"$alias_file" || true
            target=${target%$'\r'}
            target=${target#"${target%%[![:space:]]*}"}
            target=${target%"${target##*[![:space:]]}"}
            depth=$((depth + 1))
        else
            break
        fi
    done

    case $target in
    '' | node | stable | default | system) target=v ;;
    [0-9]*) target="v$target" ;;
    esac

    if [[ $target != v && -d $nvm_dir/versions/node/$target/bin ]]; then
        printf '%s\n' "$nvm_dir/versions/node/$target/bin"
        return 0
    fi

    local had_nullglob=0
    shopt -q nullglob && had_nullglob=1
    shopt -s nullglob

    local best_ver='' best_bin='' dir ver
    for dir in "$nvm_dir/versions/node/$target"*/bin; do
        [[ -d $dir ]] || continue
        ver=${dir%/bin}
        ver=${ver##*/}
        if [[ $target != v && $ver != "$target" && $ver != "$target".* ]]; then
            continue
        fi
        if [[ -z $best_ver ]] || _final_check_version_gt "$ver" "$best_ver"; then
            best_ver=$ver
            best_bin=$dir
        fi
    done

    if [[ -z $best_bin && $target != v ]]; then
        for dir in "$nvm_dir/versions/node"/v*/bin; do
            [[ -d $dir ]] || continue
            ver=${dir%/bin}
            ver=${ver##*/}
            if [[ -z $best_ver ]] || _final_check_version_gt "$ver" "$best_ver"; then
                best_ver=$ver
                best_bin=$dir
            fi
        done
    fi

    ((had_nullglob)) || shopt -u nullglob

    [[ -n $best_bin ]] || return 1
    printf '%s\n' "$best_bin"
}

final_check_extend_path() {
    local -a prefix_entries=() system_and_after=()
    local seen_paths=:
    local seen_system=0

    if [[ -n ${PATH:-} ]]; then
        local remaining=$PATH entry normalized has_more=1
        while ((has_more)); do
            if [[ $remaining == *:* ]]; then
                entry=${remaining%%:*}
                remaining=${remaining#*:}
            else
                entry=$remaining
                has_more=0
            fi
            normalized=${entry%/}
            [[ -n $normalized || -z $entry ]] || normalized=/
            if [[ -n $normalized && $seen_paths != *":$normalized:"* ]]; then
                seen_paths+="$normalized:"
            fi
            if ((! seen_system)); then
                case $normalized in
                /usr/local/sbin | /usr/local/bin | /usr/sbin | /usr/bin | /sbin | /bin)
                    seen_system=1
                    ;;
                esac
            fi
            if ((seen_system)); then
                system_and_after+=("$entry")
            else
                prefix_entries+=("$entry")
            fi
        done
    fi

    local -a candidates=() fallback_candidates=()
    local npm_bin nvm_bin gopath_dir gopath_rest gopath_entry has_more_go

    if [[ -n ${XDG_BIN_HOME:-} ]]; then
        candidates+=("$XDG_BIN_HOME")
    fi
    if [[ -n ${HOME:-} ]]; then
        candidates+=(
            "$HOME/.local/bin"
            "$HOME/bin"
        )
    fi
    if [[ -n ${UV_TOOL_BIN_DIR:-} ]]; then
        candidates+=("$UV_TOOL_BIN_DIR")
    fi
    if [[ -n ${PIPX_BIN_DIR:-} ]]; then
        candidates+=("$PIPX_BIN_DIR")
    fi

    if npm_bin=$(_final_check_npm_prefix_bin); then
        candidates+=("$npm_bin")
    fi
    if [[ -n ${HOME:-} ]]; then
        candidates+=(
            "$HOME/.npm-global/bin"
            "${VOLTA_HOME:-$HOME/.volta}/bin"
            "${XDG_DATA_HOME:-$HOME/.local/share}/mise/shims"
            "${ASDF_DATA_DIR:-$HOME/.asdf}/shims"
        )
        if [[ -n ${FNM_DIR:-} ]]; then
            candidates+=("$FNM_DIR/aliases/default/bin")
        elif [[ $OSTYPE == darwin* ]]; then
            candidates+=(
                "$HOME/Library/Application Support/fnm/aliases/default/bin"
                "${XDG_DATA_HOME:-$HOME/.local/share}/fnm/aliases/default/bin"
            )
        else
            candidates+=("${XDG_DATA_HOME:-$HOME/.local/share}/fnm/aliases/default/bin")
        fi
    else
        [[ -n ${VOLTA_HOME:-} ]] && candidates+=("$VOLTA_HOME/bin")
        [[ -n ${ASDF_DATA_DIR:-} ]] && candidates+=("$ASDF_DATA_DIR/shims")
        [[ -n ${FNM_DIR:-} ]] && candidates+=("$FNM_DIR/aliases/default/bin")
    fi

    if nvm_bin=$(_final_check_nvm_node_bin); then
        candidates+=("$nvm_bin")
    fi

    if [[ -n ${PNPM_HOME:-} ]]; then
        candidates+=("$PNPM_HOME")
    elif [[ -n ${HOME:-} ]]; then
        if [[ $OSTYPE == darwin* ]]; then
            candidates+=("$HOME/Library/pnpm")
        else
            candidates+=("${XDG_DATA_HOME:-$HOME/.local/share}/pnpm")
        fi
    fi

    if [[ -n ${HOME:-} ]]; then
        candidates+=(
            "$HOME/.yarn/bin"
            "$HOME/.config/yarn/global/node_modules/.bin"
            "${CARGO_HOME:-$HOME/.cargo}/bin"
        )
    elif [[ -n ${CARGO_HOME:-} ]]; then
        candidates+=("$CARGO_HOME/bin")
    fi

    if [[ -n ${GOBIN:-} ]]; then
        candidates+=("$GOBIN")
    fi
    gopath_dir=${GOPATH:-${HOME:+$HOME/go}}
    if [[ -n $gopath_dir ]]; then
        gopath_rest=$gopath_dir
        has_more_go=1
        while ((has_more_go)); do
            if [[ $gopath_rest == *:* ]]; then
                gopath_entry=${gopath_rest%%:*}
                gopath_rest=${gopath_rest#*:}
            else
                gopath_entry=$gopath_rest
                has_more_go=0
            fi
            [[ -n $gopath_entry ]] && candidates+=("${gopath_entry%/}/bin")
        done
    fi

    if [[ -n ${HOMEBREW_PREFIX:-} ]]; then
        candidates+=("${HOMEBREW_PREFIX%/}/bin")
    fi
    if [[ $OSTYPE == darwin* ]]; then
        candidates+=(
            "/opt/homebrew/bin"
            "/usr/local/bin"
        )
    else
        candidates+=(
            "/home/linuxbrew/.linuxbrew/bin"
            "/usr/local/bin"
        )
        fallback_candidates+=("/snap/bin")
    fi

    local -a added_before_system=() added_after_system=()
    local dir
    for dir in "${candidates[@]}"; do
        [[ -n $dir && -d $dir ]] || continue
        normalized=${dir%/}
        [[ -n $normalized ]] || normalized=/
        if [[ $seen_paths != *":$normalized:"* ]]; then
            seen_paths+="$normalized:"
            added_before_system+=("$normalized")
        fi
    done

    if ((${#fallback_candidates[@]})); then
        for dir in "${fallback_candidates[@]}"; do
            [[ -n $dir && -d $dir ]] || continue
            normalized=${dir%/}
            [[ -n $normalized ]] || normalized=/
            if [[ $seen_paths != *":$normalized:"* ]]; then
                seen_paths+="$normalized:"
                added_after_system+=("$normalized")
            fi
        done
    fi

    if ((${#added_before_system[@]} == 0 && ${#added_after_system[@]} == 0)); then
        return 0
    fi

    local -a final_entries=()
    ((${#prefix_entries[@]})) && final_entries+=("${prefix_entries[@]}")
    ((${#added_before_system[@]})) && final_entries+=("${added_before_system[@]}")
    ((${#system_and_after[@]})) && final_entries+=("${system_and_after[@]}")
    ((${#added_after_system[@]})) && final_entries+=("${added_after_system[@]}")

    local IFS=:
    PATH="${final_entries[*]}"
    export PATH
}
