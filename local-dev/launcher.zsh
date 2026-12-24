#!/bin/zsh

# Konfigurationsbasierter Local-AI-Launcher fuer macOS.
# Provider, Modell, Framework und alle sichtbaren Werte kommen aus local-ai.json.
set -u

SCRIPT_FILE="${0:A}"
LOCAL_DEV_DIR="${SCRIPT_FILE:h}"
PROJECT_ROOT="${LOCAL_DEV_DIR:h}"
CONFIG_FILE="${LOCAL_DEV_CONFIG_FILE:-$LOCAL_DEV_DIR/local-ai.json}"
EXAMPLE_CONFIG="$LOCAL_DEV_DIR/local-ai.example.json"
STATE_DIR="${LOCAL_DEV_STATE_DIR:-$LOCAL_DEV_DIR/.local-ai-state}"
LOG_FILE="${LOCAL_DEV_LOG_FILE:-$LOCAL_DEV_DIR/local-ai.log}"
APP_MANAGEMENT_ENABLED="${LOCAL_DEV_MANAGE_APPS:-1}"
WORKSPACE_LAUNCHER="${LOCAL_DEV_WORKSPACE_LAUNCHER:-$PROJECT_ROOT/workspaces/VibeCode Workspace.command}"
OPEN_IN=terminal

export PATH="$HOME/.npm-global/bin:$HOME/.local/bin:$HOME/.opencode/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

# Gemeinsamer Abschluss: Erfolg schließt das eigene fertige Terminal-Fenster, Fehler bleiben sichtbar.
VIBECODE_TERMINAL_HELPER="${0:A:h}/../core/terminal_session.py"
APP_WINDOWS_SCRIPT="${0:A:h}/app-windows.js"
if [[ -f "$VIBECODE_TERMINAL_HELPER" && "${TERM_PROGRAM:-}" == "Apple_Terminal" && -t 0 \
      && "${VIBECODE_TERMINAL_SESSION_TTY:-}" != "$(tty)" ]]; then
  exec python3 "$VIBECODE_TERMINAL_HELPER" /bin/zsh "${0:A}" "$@"
fi

JQ_BIN=""
OSASCRIPT_BIN="${LOCAL_DEV_OSASCRIPT_BIN:-}"
OPEN_BIN="${LOCAL_DEV_OPEN_BIN:-}"
ACTIVE_SOURCE=""
ACTIVE_FRAMEWORK=""
SOURCE_TYPE=""
PROTOCOL=""
PROVIDER=""
SOURCE_NAME=""
MODEL=""
HOST=""
PORT=""
BASE_URL=""
HEALTH_URL=""
START_TIMEOUT="180"
FRAMEWORK_ADAPTER=""
FRAMEWORK_NAME=""
FRAMEWORK_COMMAND=""
WORKING_DIRECTORY=""
REPOSITORY_SELECTION_ENABLED="false"
REPOSITORIES_FILE=""
REMEMBER_LAST_REPOSITORY="true"
SELECTED_WORKING_DIRECTORY=""
SELECTED_REPOSITORY_NAME=""
CHOSEN_PROFILE=""
CHOSEN_MEMORY_SETTINGS=""
HARDWARE_PROFILE=""
HARDWARE_NAME=""
START_IN_PROGRESS=false
OFFER_FREE_MEMORY=false

UI_WIDTH=76
C_RESET=""
C_DIM=""
C_ACCENT=""
C_OK=""
C_WARN=""
C_ERROR=""

init_ui() {
    local columns="$(tput cols 2>/dev/null || printf '76')"
    [[ "$columns" == <-> ]] || columns=76
    (( columns < 58 )) && columns=58
    (( columns > 96 )) && columns=96
    UI_WIDTH=$columns

    if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
        C_RESET=$'\e[0m'
        C_DIM=$'\e[2m'
        C_ACCENT=$'\e[38;5;81m'
        C_OK=$'\e[38;5;84m'
        C_WARN=$'\e[38;5;214m'
        C_ERROR=$'\e[38;5;203m'
    fi
}

repeat_char() {
    local character="$1"
    local count="$2"
    local result=""
    while (( count > 0 )); do
        result+="$character"
        (( count -= 1 ))
    done
    printf '%s' "$result"
}

fit_text() {
    local text="$1"
    local width="$2"
    if (( ${#text} > width )); then
        text="${text[1,$(( width - 1 ))]}…"
    fi
    printf '%-*s' "$width" "$text"
}

panel_line() {
    local content="$1"
    local inner_width=$(( UI_WIDTH - 4 ))
    printf '│ '
    fit_text "$content" "$inner_width"
    printf ' │\n'
}

show_dashboard() {
    [[ -t 1 ]] && printf '\033[2J\033[H'
    printf '%s╭' "$C_ACCENT"
    repeat_char '─' $(( UI_WIDTH - 2 ))
    printf '╮%s\n' "$C_RESET"
    panel_line "VIBECODE  /  LOCAL AI SESSION"
    printf '%s├' "$C_DIM"
    repeat_char '─' $(( UI_WIDTH - 2 ))
    printf '┤%s\n' "$C_RESET"
    panel_line "PROVIDER   $SOURCE_NAME"
    panel_line "MODEL      $MODEL"
    panel_line "ENDPOINT   $BASE_URL"
    panel_line "FRAMEWORK  $FRAMEWORK_NAME"
    [[ -n "$HARDWARE_NAME" ]] && panel_line "HARDWARE   $HARDWARE_NAME"
    [[ -n "$SELECTED_REPOSITORY_NAME" ]] && panel_line "REPOSITORY $SELECTED_REPOSITORY_NAME"
    panel_line "SESSION    $ACTIVE_SOURCE  →  $ACTIVE_FRAMEWORK"
    printf '%s╰' "$C_ACCENT"
    repeat_char '─' $(( UI_WIDTH - 2 ))
    printf '╯%s\n\n' "$C_RESET"
}

ui_step() {
    printf '%s◇%s %s\n' "$C_ACCENT" "$C_RESET" "$1"
}

ui_ok() {
    printf '%s✓%s %s\n' "$C_OK" "$C_RESET" "$1"
}

ui_warn() {
    printf '%s!%s %s\n' "$C_WARN" "$C_RESET" "$1"
}

log() {
    local message="$1"
    mkdir -p "${LOG_FILE:h}"
    printf '[%s] %s\n' "$(date +'%Y-%m-%d %H:%M:%S')" "$message" >> "$LOG_FILE"
}

fail() {
    printf '%s×%s %s\n' "$C_ERROR" "$C_RESET" "$1" >&2
    if [[ "$START_IN_PROGRESS" == "true" ]]; then
        START_IN_PROGRESS=false
        trap - INT TERM
        if (( $+functions[restore_suspended_apps] )); then
            restore_suspended_apps
        fi
    fi
    if [[ -t 0 && "${TERM_PROGRAM:-}" == "Apple_Terminal" \
          && "${VIBECODE_TERMINAL_SESSION_TTY:-}" != "$(tty)" ]]; then
        printf '\nEnter druecken, um das Fenster zu schliessen ...'
        read -r
    fi
    exit 1
}

find_jq() {
    JQ_BIN="$(command -v jq 2>/dev/null || true)"
    [[ -n "$JQ_BIN" ]] || fail "jq fehlt. Installation: brew install jq"
}

ensure_config() {
    if [[ ! -s "$CONFIG_FILE" ]]; then
        [[ -f "$EXAMPLE_CONFIG" ]] || fail "Konfigurationsvorlage fehlt: $EXAMPLE_CONFIG"
        mkdir -p "${CONFIG_FILE:h}"
        cp "$EXAMPLE_CONFIG" "$CONFIG_FILE" || fail "Konfiguration konnte nicht angelegt werden."
        log "Standardkonfiguration angelegt: $CONFIG_FILE"
    fi
}

migrate_legacy_config() {
    "$JQ_BIN" -e '
        (.providers | type == "object") and
        (.provider | type == "string") and
        (.model | type == "string") and
        (.framework | type == "string")
    ' "$CONFIG_FILE" >/dev/null 2>&1 && return 0

    "$JQ_BIN" -e '
        (.sources | type == "object") and
        (.active_source | type == "string") and
        (.active_framework | type == "string")
    ' "$CONFIG_FILE" >/dev/null 2>&1 || return 0

    local temp_file="$(mktemp "${CONFIG_FILE}.migration.XXXXXX")" || fail "Migration konnte nicht vorbereitet werden."
    local backup_file="${CONFIG_FILE}.pre-v2.bak"
    "$JQ_BIN" '
        .provider = .active_source |
        .framework = .active_framework |
        .model = .sources[.active_source].model |
        .providers = (
            .sources |
            with_entries(
                .value |= (
                    .default_model = .model |
                    .provider_id = .provider |
                    if .type == "mlx" then
                        .readiness_path = (.readiness_path // "/chat/completions")
                    else
                        .
                    end |
                    del(.model, .provider)
                )
            )
        ) |
        .config_version = 2 |
        del(.active_source, .active_framework, .sources)
    ' "$CONFIG_FILE" > "$temp_file" || {
        rm -f "$temp_file"
        fail "Bestehende Konfiguration konnte nicht migriert werden."
    }

    if [[ ! -e "$backup_file" ]]; then
        cp "$CONFIG_FILE" "$backup_file" || {
            rm -f "$temp_file"
            fail "Sicherung der bisherigen Konfiguration fehlgeschlagen."
        }
    fi
    mv "$temp_file" "$CONFIG_FILE" || fail "Migrierte Konfiguration konnte nicht aktiviert werden."
    log "Konfiguration auf Version 2 migriert; Sicherung: $backup_file"
    ui_ok "Konfiguration aktualisiert (Sicherung: ${backup_file:t})"
}

source_value() {
    local field="$1"
    "$JQ_BIN" -er --arg profile "$ACTIVE_SOURCE" ".providers[\$profile].${field} // empty" "$CONFIG_FILE" 2>/dev/null
}

framework_value() {
    local field="$1"
    "$JQ_BIN" -er --arg profile "$ACTIVE_FRAMEWORK" ".frameworks[\$profile].${field} // empty" "$CONFIG_FILE" 2>/dev/null
}

hardware_profile_value() {
    local field="$1"
    [[ -n "$HARDWARE_PROFILE" ]] || return 1
    "$JQ_BIN" -er --arg profile "$HARDWARE_PROFILE" ".hardware_profiles[\$profile].${field} // empty" "$CONFIG_FILE" 2>/dev/null
}

hardware_provider_value() {
    local field="$1"
    [[ -n "$HARDWARE_PROFILE" ]] || return 1
    "$JQ_BIN" -er \
        --arg hardware "$HARDWARE_PROFILE" \
        --arg provider "$ACTIVE_SOURCE" \
        ".hardware_profiles[\$hardware].providers[\$provider].${field} // empty" \
        "$CONFIG_FILE" 2>/dev/null
}

model_architecture_file() {
    local model="$1"
    local cache_root="${HF_HOME:-$HOME/.cache/huggingface}/hub/models--${model//\//--}/snapshots"
    [[ -d "$cache_root" ]] || return 1
    local candidate
    for candidate in "$cache_root"/*/config.json(N); do
        [[ -f "$candidate" ]] && { printf '%s\n' "$candidate"; return 0; }
    done
    return 1
}

kv_cache_bytes_per_token() {
    local model="$1"
    local architecture="$(model_architecture_file "$model" 2>/dev/null || true)"
    [[ -n "$architecture" ]] || return 1
    local bytes="$(hardware_provider_value memory_budget.kv_bytes_per_element 2>/dev/null || printf '2')"
    "$JQ_BIN" -er --argjson bytes "$bytes" '
        (.text_config // .) |
        (.num_hidden_layers // .n_layer) as $layers |
        (.num_key_value_heads // .num_attention_heads) as $heads |
        (.head_dim // (.hidden_size / .num_attention_heads)) as $headDim |
        if ($layers | type) == "number" and ($heads | type) == "number" and ($headDim | type) == "number"
        then ($layers * $heads * $headDim * 2 * $bytes | floor)
        else empty end
    ' "$architecture" 2>/dev/null
}

additional_context_tokens() {
    local extra_gb="$(hardware_provider_value memory_budget.additional_unified_memory_gb 2>/dev/null || true)"
    local fraction="$(hardware_provider_value memory_budget.usable_fraction 2>/dev/null || printf '0.75')"
    local bytes_per_token="$(kv_cache_bytes_per_token "$MODEL" 2>/dev/null || true)"
    [[ -n "$extra_gb" && -n "$bytes_per_token" ]] || return 1
    "$JQ_BIN" -nr --argjson gb "$extra_gb" --argjson fraction "$fraction" --argjson bytes "$bytes_per_token" \
        '((($gb * 1073741824 * $fraction / $bytes) / 1024 | floor) * 1024)'
}

# Gesamter Arbeitsspeicher in Byte (macOS und Linux); LOCAL_DEV_MEMORY_BYTES ueberschreibt, z. B. fuer Tests.
system_memory_bytes() {
    local bytes="${LOCAL_DEV_MEMORY_BYTES:-}"
    [[ -n "$bytes" ]] || bytes="$(sysctl -n hw.memsize 2>/dev/null || true)"
    if [[ "$bytes" != <-> && -r /proc/meminfo ]]; then
        bytes="$(awk '/^MemTotal:/ {print $2 * 1024}' /proc/meminfo)"
    fi
    if [[ "$bytes" == <-> ]]; then printf '%s\n' "$bytes"; else return 1; fi
}

# Ollama ohne konfigurierte Limits: Kontext = (Speicher * usable_fraction - Modellgroesse) / KV-Cache je Token, auf 1024 abgerundet,
# begrenzt durch das Modellmaximum und den Kontext, mit dem der Server das Modell tatsaechlich geladen hat (/api/ps).
# Fehlen dem Modell die KV-Kopf-Angaben, gilt vorsichtig ein GQA-Verhaeltnis von 4:1. Ausgabe = Kontext/8 in 1024-Schritten, 1024..8192.
derive_ollama_limit() {
    local field="$1"
    [[ "$SOURCE_TYPE" == ollama && ( "$field" == context || "$field" == output || "$field" == token_bytes ) ]] || return 1
    local memory="$(system_memory_bytes 2>/dev/null || true)"
    [[ -n "$memory" ]] || return 1
    local root="http://${HOST}:${PORT}" show tags ps
    show="$(curl --silent --fail --max-time 5 "$root/api/show" -d "$("$JQ_BIN" -cn --arg model "$MODEL" '{model: $model}')" 2>/dev/null)" || return 1
    tags="$(curl --silent --fail --max-time 5 "$root/api/tags" 2>/dev/null)" || tags='{}'
    ps="$(curl --silent --fail --max-time 5 "$root/api/ps" 2>/dev/null)" || ps='{}'
    # 0,7 statt 0,75: Gemessen (32 GB, 24B-Modell) passt der Kontext aus 0,75 nicht mehr ganz auf die GPU; Ollama lagert dann
    # Schichten und KV-Cache auf die CPU aus. Mit 0,7 bleibt das Modell komplett auf der GPU.
    local fraction="$(hardware_provider_value memory_budget.usable_fraction 2>/dev/null || printf '0.7')"
    local kv_bytes="$(hardware_provider_value memory_budget.kv_bytes_per_element 2>/dev/null || printf '2')"
    "$JQ_BIN" -nr --arg model "$MODEL" --arg field "$field" --argjson show "$show" --argjson tags "$tags" --argjson ps "$ps" \
        --argjson memory "$memory" --argjson fraction "$fraction" --argjson kvBytes "$kv_bytes" '
        def info($suffix): [($show.model_info // {}) | to_entries[] | select(.key | endswith($suffix)) | .value | numbers][0];
        info(".block_count") as $layers | info(".embedding_length") as $embed |
        info(".attention.head_count") as $heads | info(".attention.head_count_kv") as $kvHeads |
        info(".attention.key_length") as $keyLength | info(".context_length") as $maximum |
        ([$tags.models[]? | select(.name == $model) | .size][0] // 0) as $size |
        ([$ps.models[]? | select(.name == $model) | .context_length | numbers][0]) as $served |
        (if $layers and $kvHeads and ($keyLength or ($embed and $heads)) then $layers * $kvHeads * ($keyLength // ($embed / $heads)) * 2 * $kvBytes
         elif $layers and $embed then $layers * $embed * 2 * $kvBytes / 4
         else null end) as $perToken |
        if $perToken == null then empty elif $field == "token_bytes" then ($perToken | floor) else
            (((($memory * $fraction - $size) / $perToken / 1024) | floor) * 1024) as $budget |
            ([$budget, $maximum, $served] | map(select(. != null)) | min | [., 4096] | max) as $context |
            if $field == "context" then $context
            else ((($context / 8 / 1024) | floor) * 1024 | [., 1024] | max | [., 8192] | min) end
        end' 2>/dev/null
}

effective_model_limit() {
    local field="$1"
    local base="$(hardware_provider_value "model_limits.$field" 2>/dev/null || source_value "model_limits.$field" 2>/dev/null || true)"
    if [[ -z "$base" ]]; then
        local derived="$(derive_ollama_limit "$field" 2>/dev/null || derive_served_limit "$field" 2>/dev/null || true)"
        [[ "$derived" == <-> ]] || return 1
        printf '%s\n' "$derived"
        return 0
    fi
    if [[ "$field" == context || "$field" == input ]]; then
        local extra="$(additional_context_tokens 2>/dev/null || true)"
        if [[ "$extra" == <-> ]]; then
            local result=$(( base + extra ))
            local architecture="$(model_architecture_file "$MODEL" 2>/dev/null || true)"
            local maximum=""
            [[ -n "$architecture" ]] && maximum="$("$JQ_BIN" -r '(.text_config.max_position_embeddings // .max_position_embeddings // empty)' "$architecture" 2>/dev/null)"
            [[ "$maximum" == <-> && result -gt maximum ]] && result=$maximum
            printf '%s\n' "$result"
            return 0
        fi
    fi
    printf '%s\n' "$base"
}

show_capacity_plan() {
    local base="$(hardware_provider_value model_limits.context 2>/dev/null || source_value model_limits.context 2>/dev/null || true)"
    local extra_gb="$(hardware_provider_value memory_budget.additional_unified_memory_gb 2>/dev/null || true)"
    local bytes="$(kv_cache_bytes_per_token "$MODEL" 2>/dev/null || true)"
    local extra_tokens="$(additional_context_tokens 2>/dev/null || true)"
    local effective="$(effective_model_limit context 2>/dev/null || true)"
    if [[ -n "$base" && -n "$extra_gb" && -n "$bytes" && -n "$extra_tokens" ]]; then
        printf 'KV-Cache: %s Byte/Token · Zusatzbudget: %s GiB · Kontext: %s → %s Tokens\n' \
            "$bytes" "$extra_gb" "$base" "$effective"
    else
        ui_warn "Keine KV-Schaetzung fuer $MODEL moeglich; verwende konfigurierte Limits"
    fi
}

tune_memory_budget() {
    local observed="${1:-}" reserve="${2:-}" pressure="${3:-}"
    [[ -n "$HARDWARE_PROFILE" ]] || fail 'Fuer die Kalibrierung muss ein Hardwareprofil konfiguriert sein.'
    if [[ -z "$observed" ]]; then
        printf 'Beobachteter zusaetzlicher Spielraum unter Last (GiB): '
        read -r observed
    fi
    if [[ -z "$reserve" ]]; then
        printf 'Davon als Reserve unangetastet lassen (GiB, auch 0 moeglich): '
        read -r reserve
    fi
    if [[ -z "$pressure" ]]; then
        printf 'Speicherdruck waehrend der Beobachtung [gruen/gelb/rot]: '
        read -r pressure
    fi
    [[ "$pressure" == gruen ]] || fail 'Nur bei gruennem Speicherdruck wird das Kontextbudget erhoeht.'
    local additional
    local total_gb="$(hardware_profile_value unified_memory_gb 2>/dev/null || true)"
    additional="$("$JQ_BIN" -nr --arg observed "$observed" --arg reserve "$reserve" --arg total "$total_gb" '
        ($observed | tonumber?) as $o | ($reserve | tonumber?) as $r |
        ($total | tonumber?) as $totalGb |
        if $o == null or $r == null or $totalGb == null or $o < 0 or $r < 0 or $r > $o or $o > $totalGb then empty
        else ($o - $r) end
    ')"
    [[ -n "$additional" ]] || fail 'Ungueltige Werte: Spielraum und Reserve muessen Zahlen in GiB sein; Reserve darf den Spielraum nicht uebersteigen.'
    local architecture="$(model_architecture_file "$MODEL" 2>/dev/null || true)"
    [[ -n "$architecture" ]] || fail "Kein lokales config.json fuer $MODEL; KV-Cache kann nicht sicher berechnet werden."
    local temporary="$(mktemp "${CONFIG_FILE}.XXXXXX")" || fail 'Konfiguration konnte nicht vorbereitet werden.'
    "$JQ_BIN" --arg profile "$HARDWARE_PROFILE" --arg provider "$ACTIVE_SOURCE" --argjson additional "$additional" '
        .hardware_profiles[$profile].providers[$provider].memory_budget.additional_unified_memory_gb = $additional |
        .hardware_profiles[$profile].providers[$provider].memory_budget.usable_fraction //= 0.75 |
        .hardware_profiles[$profile].providers[$provider].memory_budget.kv_bytes_per_element //= 2
    ' "$CONFIG_FILE" > "$temporary" || { rm -f "$temporary"; fail 'Memory-Budget konnte nicht gespeichert werden.'; }
    mv "$temporary" "$CONFIG_FILE"
    ui_ok "Beobachtetes Zusatzbudget: $additional GiB; davon 75 % fuer KV-Cache eingeplant"
    show_capacity_plan
    ui_warn 'Schaetzung, kein Garant: Nach Neustart Speicherdrueck und Stabilitaet erneut beobachten.'
}

expand_home() {
    local value="$1"
    case "$value" in
        '~') printf '%s\n' "$HOME" ;;
        '~/'*) printf '%s/%s\n' "$HOME" "${value#\~/}" ;;
        '$HOME') printf '%s\n' "$HOME" ;;
        '$HOME/'*) printf '%s/%s\n' "$HOME" "${value#\$HOME/}" ;;
        *) printf '%s\n' "$value" ;;
    esac
}

resolve_executable() {
    local configured="$1"
    local expanded="$(expand_home "$configured")"
    if [[ "$expanded" == ollama ]]; then
        python3 "$LOCAL_DEV_DIR/models.py" executable
    elif [[ "$expanded" == (magnitude|lms|mlx_lm.server|vllm) ]]; then
        python3 "$LOCAL_DEV_DIR/hosts.py" executable "$expanded" 2>/dev/null
    elif [[ "$expanded" == */* ]]; then
        [[ -x "$expanded" ]] || return 1
        printf '%s\n' "$expanded"
    else
        command -v "$expanded" 2>/dev/null
    fi
}

# Maschinenlesbar: eine Zeile je Kombination, Felder mit Tab getrennt:
#   Anbieter-ID, Anbietername, Modell, lokal (1/0), CLI-ID, CLI-Name, eingestellt (1/0), Anbieter bereit (1/0), CLI installiert (1/0)
# Ohne Argument nur, was sich jetzt starten lässt (Workspace-Dialog). Mit "all" jede konfigurierte, zueinander passende
# Kombination, auch wenn Anbieter oder CLI auf diesem Mac fehlen (Einstellung: man stellt auch MLX oder OpenCode ein, bevor
# sie installiert sind). Die Erkennung (installiert, erreichbar, Modelle, Kompatibilität) bleibt hier an einer Stelle und
# wird im VibeCode-Fenster nicht nachgebaut.
list_options() {
    local scope="${1:-startable}"
    local -a providers frameworks usable models
    local -A framework_names framework_ready
    providers=("${(@f)$($JQ_BIN -r '.providers | keys[]' "$CONFIG_FILE")}")
    frameworks=("${(@f)$($JQ_BIN -r '.frameworks | keys[]' "$CONFIG_FILE")}")
    local provider_id provider_name type protocol model_id framework_id adapter command
    local local_flag active_flag provider_flag
    for provider_id in "${providers[@]}"; do
        [[ -n "$provider_id" ]] || continue
        if provider_is_available "$provider_id"; then provider_flag=1; else provider_flag=0; fi
        [[ "$scope" == all || "$provider_flag" == 1 ]] || continue
        provider_name="$($JQ_BIN -r --arg id "$provider_id" '.providers[$id].name' "$CONFIG_FILE")"
        type="$($JQ_BIN -r --arg id "$provider_id" '.providers[$id].type' "$CONFIG_FILE")"
        protocol="$($JQ_BIN -r --arg id "$provider_id" '.providers[$id].protocol' "$CONFIG_FILE")"
        usable=()
        for framework_id in "${frameworks[@]}"; do
            [[ -n "$framework_id" ]] || continue
            adapter="$($JQ_BIN -r --arg id "$framework_id" '.frameworks[$id].adapter // empty' "$CONFIG_FILE")"
            command="$($JQ_BIN -r --arg id "$framework_id" '.frameworks[$id].command // empty' "$CONFIG_FILE")"
            [[ -n "$adapter" && -n "$command" ]] || continue
            profiles_are_compatible "$adapter" "$type" "$protocol" || continue
            if [[ -z "${framework_ready[$framework_id]-}" ]]; then
                if [[ -n "$(resolve_executable "$command" 2>/dev/null || true)" ]]; then framework_ready[$framework_id]=1
                else framework_ready[$framework_id]=0; fi
                framework_names[$framework_id]="$($JQ_BIN -r --arg id "$framework_id" '.frameworks[$id].name' "$CONFIG_FILE")"
            fi
            [[ "$scope" == all || "${framework_ready[$framework_id]}" == 1 ]] || continue
            usable+=("$framework_id")
        done
        (( ${#usable} > 0 )) || continue
        models=(${(f)"$(model_ids_for_provider "$provider_id")"})
        for model_id in "${models[@]}"; do
            [[ -n "$model_id" ]] || continue
            if model_is_local "$provider_id" "$model_id"; then local_flag=1; else local_flag=0; fi
            for framework_id in "${usable[@]}"; do
                active_flag=0
                [[ "$provider_id" == "$ACTIVE_SOURCE" && "$model_id" == "$MODEL" && "$framework_id" == "$ACTIVE_FRAMEWORK" ]] && active_flag=1
                printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$provider_id" "${provider_name//$'\t'/ }" "$model_id" "$local_flag" \
                    "$framework_id" "${framework_names[$framework_id]//$'\t'/ }" "$active_flag" "$provider_flag" "${framework_ready[$framework_id]}"
            done
        done
    done
}

# Die gespeicherte Vorauswahl: Anbieter, Modell, CLI, mit Tabs getrennt.
show_current() {
    printf '%s\t%s\t%s\n' "$ACTIVE_SOURCE" "$MODEL" "$ACTIVE_FRAMEWORK"
}

# Speichert die Vorauswahl (provider, model, framework in local-ai.json), mit denselben Prüfungen und demselben Schreibweg
# wie --setup, nur ohne Rückfragen. Anbieter oder CLI müssen konfiguriert und zueinander passend sein; installiert müssen
# sie nicht sein (sie lassen sich einstellen, bevor sie da sind).
set_default() {
    local selected_source="${1:-}" selected_model="${2:-}" selected_framework="${3:-}"
    [[ -n "$selected_source" && -n "$selected_model" && -n "$selected_framework" ]] \
        || fail "Anbieter, Modell und CLI angeben."
    [[ "$selected_model" != *[[:cntrl:]]* && "$selected_model" != *$'\t'* ]] || fail "Die Modell-ID enthaelt Steuerzeichen."
    "$JQ_BIN" -e --arg id "$selected_source" '.providers[$id] | type == "object"' "$CONFIG_FILE" >/dev/null 2>&1 \
        || fail "Unbekannter Provider: $selected_source"
    "$JQ_BIN" -e --arg id "$selected_framework" '.frameworks[$id] | type == "object"' "$CONFIG_FILE" >/dev/null 2>&1 \
        || fail "Unbekannte CLI: $selected_framework"
    local selected_type="$("$JQ_BIN" -r --arg id "$selected_source" '.providers[$id].type' "$CONFIG_FILE")"
    local selected_protocol="$("$JQ_BIN" -r --arg id "$selected_source" '.providers[$id].protocol' "$CONFIG_FILE")"
    local selected_adapter="$("$JQ_BIN" -r --arg id "$selected_framework" '.frameworks[$id].adapter' "$CONFIG_FILE")"
    local selected_source_name="$("$JQ_BIN" -r --arg id "$selected_source" '.providers[$id].name' "$CONFIG_FILE")"
    local selected_framework_name="$("$JQ_BIN" -r --arg id "$selected_framework" '.frameworks[$id].name' "$CONFIG_FILE")"
    profiles_are_compatible "$selected_adapter" "$selected_type" "$selected_protocol" \
        || fail "$selected_framework_name und $selected_source_name sind wegen des API-Protokolls '$selected_protocol' nicht direkt kompatibel."

    local temp_file="$(mktemp "${CONFIG_FILE}.XXXXXX")" || fail "Temporaere Datei konnte nicht angelegt werden."
    if ! "$JQ_BIN" --arg source "$selected_source" --arg framework "$selected_framework" --arg model "$selected_model" \
        '.provider = $source | .framework = $framework | .model = $model | .providers[$source].default_model = $model' \
        "$CONFIG_FILE" > "$temp_file"; then
        rm -f "$temp_file"
        fail "Konfiguration konnte nicht gespeichert werden."
    fi
    mv "$temp_file" "$CONFIG_FILE"
    printf 'Gespeichert: %s → %s → %s\n' "$selected_source_name" "$selected_model" "$selected_framework_name"
}

load_config() {
    find_jq
    ensure_config
    migrate_legacy_config

    "$JQ_BIN" -e '
        def env_ok: (. // {}) | type == "object" and all(to_entries[]; (.key | test("^OLLAMA_[A-Z_]+$")) and (.value | type == "string" and test("^[A-Za-z0-9._:/-]*$")));
        (.provider | type == "string" and length > 0) and
        (.model | type == "string" and length > 0) and
        (.framework | type == "string" and length > 0) and
        (.providers[.provider] | type == "object") and
        (.frameworks[.framework] | type == "object") and
        (.providers[.provider].type | IN("mlx", "ollama", "openai-compatible")) and
        (.providers[.provider].protocol | IN("openai-chat", "openai-responses", "anthropic")) and
        (.providers[.provider].provider_id | type == "string" and test("^[A-Za-z0-9._-]+$")) and
        (.providers[.provider].name | type == "string" and length > 0) and
        (.frameworks[.framework].adapter | IN("opencode", "codex", "claude", "continue", "generic")) and
        (.frameworks[.framework].name | type == "string" and length > 0) and
        (.frameworks[.framework].command | type == "string" and length > 0) and
        ((.frameworks[.framework].args // []) | type == "array") and
        ((.memory_management // {}) | type == "object") and
        ((.memory_management.enabled // true) | type == "boolean") and
        ((.memory_management.close_apps_on_start // []) | type == "array") and
        all((.memory_management.close_apps_on_start // [])[]; type == "string" and length > 0) and
        ((.memory_management.app_choices // []) | type == "array") and
        all((.memory_management.app_choices // [])[]; type == "string" and length > 0) and
        ((.memory_management.restore_apps_on_stop // true) | type == "boolean") and
        ((.memory_management.chrome_profile_directory // "Default") | type == "string" and test("^[A-Za-z0-9][A-Za-z0-9 _.-]*$")) and
        ((.repository_selection // {}) | type == "object") and
        ((.repository_selection.enabled // false) | type == "boolean") and
        ((.repository_selection.projects_file // "~/.config/vibecode-workspace/projects.tsv") | type == "string" and length > 0) and
        ((.repository_selection.remember_last // true) | type == "boolean") and
        (.providers[.provider].server_env | env_ok) and
        ((.providers[.provider].model_limits // {}) | type == "object") and
        ((.providers[.provider].model_limits.context // 1) | type == "number" and . > 0 and floor == .) and
        ((.providers[.provider].model_limits.input // 1) | type == "number" and . > 0 and floor == .) and
        ((.providers[.provider].model_limits.output // 1) | type == "number" and . > 0 and floor == .) and
        ((.frameworks[.framework].compaction // {}) | type == "object") and
        ((.frameworks[.framework].compaction.auto // true) | type == "boolean") and
        ((.frameworks[.framework].compaction.prune // true) | type == "boolean") and
        ((.frameworks[.framework].compaction.reserved // 4096) | type == "number" and . > 0 and floor == .) and
        ((.hardware_profile // "") as $hardware |
            ($hardware == "") or (
                (.hardware_profiles[$hardware] | type == "object") and
                (.hardware_profiles[$hardware].name | type == "string" and length > 0) and
                (.hardware_profiles[$hardware].unified_memory_gb | type == "number" and . > 0) and
                ((.hardware_profiles[$hardware].providers[.provider] // {}) as $settings |
                    ($settings | type == "object") and
                    (($settings.server_args // []) | type == "array") and
                    all(($settings.server_args // [])[]; type == "string") and
                    ($settings.server_env | env_ok) and
                    (($settings.memory_budget // {}) as $budget |
                        ($budget | type == "object") and
                        (($budget.additional_unified_memory_gb // 0) | type == "number" and . >= 0) and
                        (($budget.usable_fraction // 0.75) | type == "number" and . > 0 and . <= 1) and
                        (($budget.kv_bytes_per_element // 2) | type == "number" and . >= 1 and . <= 8 and floor == .)
                    ) and
                    (($settings.model_limits // {}) | type == "object") and
                    (($settings.model_limits.context // 1) | type == "number" and . > 0 and floor == .) and
                    (($settings.model_limits.input // 1) | type == "number" and . > 0 and floor == .) and
                    (($settings.model_limits.output // 1) | type == "number" and . > 0 and floor == .)
                )
            )
        )
    ' "$CONFIG_FILE" >/dev/null 2>&1 || fail "Ungueltige Konfiguration: $CONFIG_FILE"

    ACTIVE_SOURCE="$("$JQ_BIN" -r '.provider' "$CONFIG_FILE")"
    ACTIVE_FRAMEWORK="$("$JQ_BIN" -r '.framework' "$CONFIG_FILE")"
    SOURCE_TYPE="$(source_value type)"
    PROTOCOL="$(source_value protocol)"
    PROVIDER="$(source_value provider_id)"
    SOURCE_NAME="$(source_value name)"
    MODEL="$("$JQ_BIN" -r '.model' "$CONFIG_FILE")"
    HOST="$(source_value host 2>/dev/null || printf '127.0.0.1')"
    PORT="$(source_value port 2>/dev/null || true)"
    START_TIMEOUT="$("$JQ_BIN" -r '.start_timeout_seconds // 180' "$CONFIG_FILE")"
    FRAMEWORK_ADAPTER="$(framework_value adapter)"
    FRAMEWORK_NAME="$(framework_value name)"
    FRAMEWORK_COMMAND="$(framework_value command)"
    WORKING_DIRECTORY="$(framework_value working_directory 2>/dev/null || printf '.')"
    REPOSITORY_SELECTION_ENABLED="$("$JQ_BIN" -r 'if .repository_selection.enabled == null then false else .repository_selection.enabled end' "$CONFIG_FILE")"
    REPOSITORIES_FILE="$(expand_home "$("$JQ_BIN" -r '.repository_selection.projects_file // "~/.config/vibecode-workspace/projects.tsv"' "$CONFIG_FILE")")"
    REMEMBER_LAST_REPOSITORY="$("$JQ_BIN" -r 'if .repository_selection.remember_last == null then true else .repository_selection.remember_last end' "$CONFIG_FILE")"
    HARDWARE_PROFILE="$("$JQ_BIN" -r '.hardware_profile // empty' "$CONFIG_FILE")"
    HARDWARE_NAME="$(hardware_profile_value name 2>/dev/null || true)"

    if [[ "$SOURCE_TYPE" != "openai-compatible" ]]; then
        [[ "$PORT" == <1-65535> ]] || fail "Port fuer '$ACTIVE_SOURCE' ist ungueltig."
    fi

    local configured_base="$(source_value base_url 2>/dev/null || true)"
    if [[ -n "$configured_base" ]]; then
        BASE_URL="${configured_base%/}"
    else
        [[ -n "$PORT" ]] || fail "base_url oder port fehlt fuer '$ACTIVE_SOURCE'."
        BASE_URL="http://${HOST}:${PORT}/v1"
    fi

    local configured_health="$(source_value health_url 2>/dev/null || true)"
    local health_path="$(source_value health_path 2>/dev/null || true)"
    if [[ -n "$configured_health" ]]; then
        HEALTH_URL="$configured_health"
    elif [[ -n "$health_path" && -n "$PORT" ]]; then
        HEALTH_URL="http://${HOST}:${PORT}${health_path}"
    else
        HEALTH_URL="${BASE_URL%/}/models"
    fi
}

pid_file() {
    printf '%s/%s.pid\n' "$STATE_DIR" "$ACTIVE_SOURCE"
}

active_session_file() {
    printf '%s/active-session.json\n' "$STATE_DIR"
}

record_active_session() {
    mkdir -p "$STATE_DIR"
    local state_file="$(active_session_file)"
    local temporary="$(mktemp "${state_file}.XXXXXX")" || fail "Sitzungsstatus konnte nicht angelegt werden"
    "$JQ_BIN" -n --arg provider "$ACTIVE_SOURCE" --arg model "$MODEL" --arg framework "$ACTIVE_FRAMEWORK" \
        '{provider:$provider,model:$model,framework:$framework}' > "$temporary" || fail "Sitzungsstatus konnte nicht geschrieben werden"
    chmod 600 "$temporary"
    mv "$temporary" "$state_file"
}

restore_active_session() {
    local state_file="$(active_session_file)"
    [[ -s "$state_file" ]] || return 1
    local provider="$($JQ_BIN -r '.provider // empty' "$state_file" 2>/dev/null)"
    local model="$($JQ_BIN -r '.model // empty' "$state_file" 2>/dev/null)"
    local framework="$($JQ_BIN -r '.framework // empty' "$state_file" 2>/dev/null)"
    [[ -n "$provider" && -n "$model" && -n "$framework" ]] || return 1
    "$JQ_BIN" -e --arg provider "$provider" --arg framework "$framework" \
        '.providers[$provider] and .frameworks[$framework]' "$CONFIG_FILE" >/dev/null 2>&1 || return 1
    activate_provider_profile "$provider" "$model"
    ACTIVE_FRAMEWORK="$framework"
    FRAMEWORK_ADAPTER="$(framework_value adapter)"
    FRAMEWORK_NAME="$(framework_value name)"
    FRAMEWORK_COMMAND="$(framework_value command)"
    WORKING_DIRECTORY="$(framework_value working_directory 2>/dev/null || printf '.')"
}

suspended_apps_file() {
    printf '%s/suspended-apps.json\n' "$STATE_DIR"
}

chrome_windows_file() {
    printf '%s/chrome-windows.json\n' "$STATE_DIR"
}

chrome_process_running() {
    [[ -z "${LOCAL_DEV_OSASCRIPT_BIN:-}" ]] || return 1
    command -v pgrep >/dev/null 2>&1 || return 1
    pgrep -x "Google Chrome" >/dev/null 2>&1
}

wait_for_chrome_process_exit() {
    local attempt=0
    while chrome_process_running && (( attempt < 40 )); do
        sleep 0.25
        (( attempt += 1 ))
    done
    ! chrome_process_running
}

# Sekunden seit dem Start des Chrome-Hauptprozesses; leer, wenn Chrome nicht laeuft oder das Alter unbekannt ist.
chrome_process_age_seconds() {
    if [[ -n "${LOCAL_DEV_OSASCRIPT_BIN:-}" ]]; then
        printf '%s' "${LOCAL_DEV_CHROME_AGE_SECONDS:-}"
        return 0
    fi
    local pid etime
    pid="$(pgrep -x "Google Chrome" 2>/dev/null | head -n 1)"
    [[ -n "$pid" ]] || return 1
    etime="$(ps -o etime= -p "$pid" 2>/dev/null | tr -d ' ')"
    [[ -n "$etime" ]] || return 1
    local days=0 rest="$etime" hours=0 minutes seconds
    if [[ "$rest" == *-* ]]; then
        days="${rest%%-*}"
        rest="${rest#*-}"
    fi
    local -a parts
    parts=("${(@s/:/)rest}")
    if (( ${#parts} == 3 )); then
        hours="${parts[1]}"; minutes="${parts[2]}"; seconds="${parts[3]}"
    else
        minutes="${parts[1]}"; seconds="${parts[2]}"
    fi
    printf '%s' $(( 10#$days * 86400 + 10#$hours * 3600 + 10#$minutes * 60 + 10#$seconds ))
}

# Nur ein Lauf darf Chrome gleichzeitig schliessen oder wiederherstellen. Sonst beendet ein neuer Start Chrome, waehrend
# die Wiederherstellung noch laeuft, und Chrome speichert die halbe Sitzung als "letzte" (Fenster und Gruppen sind dann weg).
apps_lock_dir() {
    printf '%s/apps.lock\n' "$STATE_DIR"
}

acquire_apps_lock() {
    local lock="$(apps_lock_dir)" attempt=0 holder
    mkdir -p "$STATE_DIR"
    until mkdir "$lock" 2>/dev/null; do
        holder="$(<"$lock/pid" 2>/dev/null)"
        if [[ "$holder" == <-> ]] && ! kill -0 "$holder" 2>/dev/null; then
            rm -rf "$lock"                                   # Halter existiert nicht mehr
            continue
        fi
        (( attempt == 0 )) && ui_step "Warte, bis ein anderer Chrome-Wechsel fertig ist"
        (( attempt += 1 ))
        if (( attempt > ${LOCAL_DEV_APPS_LOCK_WAIT_STEPS:-600} )); then
            log "Chrome-Sperre nach langem Warten uebernommen."
            rm -rf "$lock"
            continue
        fi
        sleep 0.5
    done
    printf '%s\n' "$$" > "$lock/pid"
}

with_apps_lock() {
    if [[ -n "${APPS_LOCK_HELD:-}" ]]; then                  # z. B. Signal-Handler waehrend des Schliessens
        "$@"
        return $?
    fi
    acquire_apps_lock
    APPS_LOCK_HELD=1
    "$@"
    local result=$?
    APPS_LOCK_HELD=""
    rm -rf "$(apps_lock_dir)"
    return $result
}

# Mit mehr als einem Profil zeigt Chrome beim frischen Start die Profilauswahl und stellt NICHTS wieder her, auch nicht mit
# --restore-last-session. Ein angegebenes --profile-directory ueberspringt die Auswahl; Chrome oeffnet dann trotzdem alle
# zuletzt offenen Profile mit ihrer letzten Sitzung. Das Profil nimmt nur den Platz des Startprofils ein: Umgebungsvariable,
# Einstellung, "zuletzt benutzt" aus Chromes Local State, sonst Default. --ignore-profile-directory-if-not-exists
# verhindert, dass ein falscher Name ein neues leeres Profil anlegt.
# Gemessen: Mit --profile-directory laedt Chrome NUR dieses Profil. Der Wert "none" startet ohne Profilangabe; dann stellt
# Chrome alle zuletzt offenen Profile selbst wieder her, aber nur, wenn die Profilauswahl beim Start ausgeschaltet ist.
chrome_start_profile() {
    local profile="${LOCAL_DEV_CHROME_PROFILE:-}"
    [[ -n "$profile" ]] || profile="$("$JQ_BIN" -r '.memory_management.chrome_profile_directory // empty' "$CONFIG_FILE" 2>/dev/null)"
    if [[ -z "$profile" ]]; then
        local local_state="${LOCAL_DEV_CHROME_USER_DATA_DIR:-$HOME/Library/Application Support/Google/Chrome}/Local State"
        profile="$("$JQ_BIN" -r '.profile.last_used // empty' "$local_state" 2>/dev/null)"   # macOS kann das Lesen verweigern
    fi
    [[ "$profile" =~ '^[A-Za-z0-9][A-Za-z0-9 _.-]*$' ]] || profile="Default"
    printf '%s' "$profile"
}

# Chrome darf nicht beendet werden, solange es seine Sitzung noch wiederherstellt. Fenster anderer Profile oeffnen sich
# nacheinander und sind per AppleScript nicht sichtbar. Deshalb gibt es ein Mindestalter des Prozesses plus die Pruefung.
wait_for_chrome_to_settle() {
    local min_age="${LOCAL_DEV_CHROME_MIN_AGE_SECONDS:-90}" restore_window="${LOCAL_DEV_CHROME_RESTORE_WINDOW_SECONDS:-600}" age
    age="$(chrome_process_age_seconds)"
    if [[ "$age" == <-> ]] && (( age > restore_window )); then
        # Wiederherstellen dauert Minuten, nicht Tage. Ein aelteres Chrome weicht von der alten Sicherung ab, weil du darin
        # weitergearbeitet hast; die Sicherung blockiert sonst jeden Start. Sie bleibt als Kopie erhalten, die neue ersetzt sie.
        local windows_file="$(chrome_windows_file)"
        if [[ -s "$windows_file" ]]; then
            mv -f "$windows_file" "${windows_file%.json}.previous.json"
            ui_step "Chrome laeuft seit $(( age / 60 )) min; die alte Fenstersicherung passt nicht mehr und liegt als chrome-windows.previous.json"
            log "Chrome laeuft seit ${age} s: alte Fenstersicherung zur Seite gelegt, aktueller Zustand wird gesichert."
        fi
        return 0
    fi
    if [[ "$age" == <-> ]] && (( age < min_age )); then
        ui_step "Chrome laeuft erst seit ${age} s und stellt womoeglich noch Fenster wieder her; warte bis zu $(( min_age - age )) s"
        sleep $(( min_age - age ))
    fi
    verify_chrome_windows "" loose
}

snapshot_chrome_windows() {
    local windows_file="$(chrome_windows_file)"
    local snapshot
    snapshot="$("$OSASCRIPT_BIN" -l JavaScript 2>/dev/null <<'CHROME_SNAPSHOT_JXA'
// AppleScript listet nur einen Teil der Fenster. Der Window Server kennt alle grossen Chrome-Fenster, auch die anderer Profile.
function chromeWindowCount() {
    try {
        ObjC.import("CoreGraphics");
        const list = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo($.kCGWindowListOptionAll, 0)));
        return list.filter(w => w.kCGWindowOwnerName === "Google Chrome" && w.kCGWindowLayer === 0 &&
            w.kCGWindowBounds.Width > 200 && w.kCGWindowBounds.Height > 200).length;
    } catch (error) {
        return -1;
    }
}
function run() {
    const target = Application("Google Chrome");
    if (!target.running()) return "";
    const windows = [];
    for (const win of target.windows()) {
        if (win.mode() === "incognito") return JSON.stringify({ incognito: true, windows: [] });
        const urls = [];
        for (const tab of win.tabs()) {
            const url = tab.url();
            if (typeof url === "string" && url.length > 0) urls.push(url);
        }
        if (urls.length === 0) continue;
        windows.push({
            urls: urls,
            activeTabIndex: win.activeTabIndex(),
            bounds: win.bounds(),
            minimized: Boolean(win.minimized()),
            givenName: win.givenName() || ""
        });
    }
    return JSON.stringify({ incognito: false, windows: windows, chromeWindows: chromeWindowCount() });
}
CHROME_SNAPSHOT_JXA
)" || return 1
    [[ -n "$snapshot" ]] || return 1
    printf '%s' "$snapshot" | "$JQ_BIN" -e '(.incognito | type == "boolean") and (.windows | type == "array")' >/dev/null 2>&1 || return 1
    if printf '%s' "$snapshot" | "$JQ_BIN" -e '.incognito == true or (.windows | length == 0)' >/dev/null 2>&1; then
        rm -f "$windows_file"
        return 0
    fi
    local temp_file
    temp_file="$(mktemp "${windows_file}.XXXXXX")" || return 1
    printf '%s\n' "$snapshot" > "$temp_file" && mv "$temp_file" "$windows_file" || {
        rm -f "$temp_file"
        return 1
    }
}

verify_chrome_windows() {
    local windows_file="$(chrome_windows_file)"
    [[ -s "$windows_file" ]] || return 0
    local settle_ms="${1:-${LOCAL_DEV_CHROME_SETTLE_MS:-60000}}"
    [[ "$settle_ms" == <-> ]] || settle_ms=60000
    local stable_ms="${LOCAL_DEV_CHROME_STABLE_MS:-8000}"
    [[ "$stable_ms" == <-> ]] || stable_ms=8000
    # "loose" (Start-Sperre): Nur die Tabs zaehlen. Ein Fenster, das Chrome nie wiederherstellt, soll den Start nicht blockieren.
    local mode="${2:-strict}" result
    result="$("$OSASCRIPT_BIN" -l JavaScript - "$windows_file" "$settle_ms" "$stable_ms" "$mode" 2>/dev/null <<'CHROME_RESTORE_JXA'
// AppleScript listet nur einen Teil der Fenster. Der Window Server kennt alle grossen Chrome-Fenster, auch die anderer Profile.
function chromeWindowCount() {
    try {
        ObjC.import("CoreGraphics");
        const list = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo($.kCGWindowListOptionAll, 0)));
        return list.filter(w => w.kCGWindowOwnerName === "Google Chrome" && w.kCGWindowLayer === 0 &&
            w.kCGWindowBounds.Width > 200 && w.kCGWindowBounds.Height > 200).length;
    } catch (error) {
        return -1;
    }
}
function run(argv) {
    ObjC.import("Foundation");
    const saved = JSON.parse(ObjC.unwrap($.NSString.stringWithContentsOfFileEncodingError(
        argv[0], $.NSUTF8StringEncoding, $()
    )));
    const chrome = Application("Google Chrome");
    const deadline = Date.now() + Number(argv[1]);
    const stableMs = Number(argv[2]);
    const strict = argv[3] !== "loose";

    // Chrome kennt die Tabgruppen. Die macOS-Schnittstelle kann nur die Tabs prüfen.
    const expected = saved.windows.map(w => w.urls).sort((a, b) => b.length - a.length);
    function containsTabs(actual, urls) {
        const remaining = actual.slice();
        for (const url of urls) {
            const index = remaining.indexOf(url);
            if (index < 0) return false;
            remaining.splice(index, 1);
        }
        return true;
    }
    function matches(open) {
        const left = open.slice();
        return expected.every(urls => {
            const index = left.findIndex(tabs => containsTabs(tabs, urls));
            if (index < 0) return false;
            left.splice(index, 1);
            return true;
        });
    }

    // Fertig ist Chrome erst, wenn alle Tabs da sind und sich Fenster- und Tabzahl eine Weile nicht mehr aendern.
    // Fenster weiterer Profile oeffnen sich nacheinander und fehlen sonst im Moment der Pruefung noch.
    let lastSignature = "";
    let stableSince = Date.now();
    while (true) {
        let matched = false;
        let signature = "chrome-aus";
        try {
            if (chrome.running()) {
                const open = chrome.windows().filter(w => w.mode() !== "incognito")
                    .map(w => w.tabs().map(tab => tab.url()));
                const serverWindows = chromeWindowCount();
                // Fenster anderer Profile sieht nur der Window Server: weniger als vor dem Schliessen heisst unvollstaendig.
                matched = matches(open) && (!strict || serverWindows < 0 || !(Number(saved.chromeWindows) > serverWindows));
                signature = open.length + "/" + open.reduce((sum, tabs) => sum + tabs.length, 0) + "/" + serverWindows;
            }
        } catch (error) {
            matched = false;                                 // Chrome baut gerade Fenster auf oder beendet sich
            signature = "fehler";
        }
        const now = Date.now();
        if (signature !== lastSignature) {
            lastSignature = signature;
            stableSince = now;
        }
        if (matched && now - stableSince >= stableMs) return "complete " + signature;
        if (now >= deadline) return (matched ? "unstable " : "incomplete ") + signature;
        delay(0.4);
    }
}
CHROME_RESTORE_JXA
)" || return 1
    [[ -n "$result" ]] && log "Chrome-Pruefung (Fenster/Tabs/Fenster laut Window Server): $result"
    [[ "${result%% *}" == "complete" ]] || return 1
    rm -f "$windows_file"
}

resolve_app_commands() {
    [[ -n "$OSASCRIPT_BIN" ]] || OSASCRIPT_BIN="$(command -v osascript 2>/dev/null || true)"
    [[ -n "$OPEN_BIN" ]] || OPEN_BIN="$(command -v open 2>/dev/null || true)"
}

app_control_available() {
    [[ "$APP_MANAGEMENT_ENABLED" != "0" ]] || return 1
    resolve_app_commands
    [[ -n "$OSASCRIPT_BIN" && -x "$OSASCRIPT_BIN" ]]
}

app_is_running() {
    local app_name="$1"
    local result
    result="$("$OSASCRIPT_BIN" -l JavaScript - "$app_name" 2>/dev/null <<'JXA'
function run(argv) {
    const target = Application(argv[0]);
    return target.running() ? "running" : "stopped";
}
JXA
)" || return 2
    [[ "$result" == "running" ]]
}

# Schreibtisch und Position der Fenster; leere Liste, wenn macOS sie nicht verrät.
app_windows() {
    "$OSASCRIPT_BIN" -l JavaScript "$APP_WINDOWS_SCRIPT" snapshot "$1" </dev/null 2>/dev/null | "$JQ_BIN" -ce 'arrays' 2>/dev/null || print -r -- '[]'
}

# open_app_in_place APP OPEN-ARGUMENTE…: auf dem gemerkten Schreibtisch öffnen, sonst wie bisher auf dem aktuellen.
open_app_in_place() {
    local app_name="$1" windows result
    shift
    windows="$("$JQ_BIN" -c --arg app "$app_name" '.windows[$app] // []' "$(suspended_apps_file)" 2>/dev/null)"
    if [[ -n "$windows" && "$windows" != '[]' ]]; then
        result="$("$OSASCRIPT_BIN" -l JavaScript "$APP_WINDOWS_SCRIPT" open "$app_name" "$windows" "$OPEN_BIN" "$@" </dev/null 2>/dev/null)"
        case "$result" in
            opened) return 0 ;;
            wrong-desktop) ui_warn "$app_name: Der frühere Schreibtisch war nicht erreichbar."; return 0 ;;
            wrong-position) ui_warn "$app_name: Fenster liegen anders als vorher. Zum Zurechtrücken braucht dieses Terminal die Freigabe „Bedienungshilfen“ (Systemeinstellungen → Datenschutz & Sicherheit)."; return 0 ;;
        esac
    fi
    "$OPEN_BIN" "$@" >/dev/null 2>&1
}

record_suspended_app() {
    local app_name="$1" windows="$(app_windows "$1")"
    local state_file="$(suspended_apps_file)"
    mkdir -p "$STATE_DIR"
    local temp_file="$(mktemp "${state_file}.XXXXXX")" || return 1
    if [[ -s "$state_file" ]] && "$JQ_BIN" -e '.apps | type == "array"' "$state_file" >/dev/null 2>&1; then
        "$JQ_BIN" --arg app "$app_name" --argjson windows "$windows" '.apps = ((.apps + [$app]) | unique) | .windows[$app] = $windows' "$state_file" > "$temp_file" || {
            rm -f "$temp_file"
            return 1
        }
    else
        "$JQ_BIN" -n --arg app "$app_name" --argjson windows "$windows" '{apps: [$app], windows: {($app): $windows}}' > "$temp_file" || {
            rm -f "$temp_file"
            return 1
        }
    fi
    chmod 600 "$temp_file"
    mv "$temp_file" "$state_file"
}

forget_suspended_app() {
    local app_name="$1"
    local state_file="$(suspended_apps_file)"
    [[ -s "$state_file" ]] || return 0
    local temp_file="$(mktemp "${state_file}.XXXXXX")" || return 1
    "$JQ_BIN" --arg app "$app_name" '.apps = [.apps[]? | select(. != $app)] | del(.windows[$app])' "$state_file" > "$temp_file" || {
        rm -f "$temp_file"
        return 1
    }
    if "$JQ_BIN" -e '.apps | length == 0' "$temp_file" >/dev/null 2>&1; then
        rm -f "$temp_file" "$state_file"
    else
        chmod 600 "$temp_file"
        mv "$temp_file" "$state_file"
    fi
}

request_app_quit() {
    local app_name="$1"
    "$OSASCRIPT_BIN" -l JavaScript - "$app_name" 2>/dev/null <<'JXA'
function run(argv) {
    const appName = argv[0];
    const target = Application(appName);
    if (!target.running()) return "not-running";

    if (appName === "Google Chrome") {
        const hasIncognitoWindow = target.windows().some((window) => window.mode() === "incognito");
        if (hasIncognitoWindow) return "incognito";
    }

    target.quit();
    return "quit-requested";
}
JXA
}

_suspend_configured_apps() {
    [[ "$APP_MANAGEMENT_ENABLED" != "0" ]] || return 0
    [[ "$("$JQ_BIN" -r 'if .memory_management.enabled == null then true else .memory_management.enabled end' "$CONFIG_FILE")" == "true" ]] || return 0
    local -a app_names
    app_names=("${(@f)$("$JQ_BIN" -r '.memory_management.close_apps_on_start[]? // empty' "$CONFIG_FILE")}")
    _suspend_apps "${app_names[@]}"
}

# Schliesst diese Apps und merkt sie zum Wiederoeffnen nach dem Stoppen vor.
_suspend_apps() {
    local -a app_names
    app_names=("$@")
    (( ${#app_names} > 0 )) || return 0

    if ! app_control_available; then
        ui_warn "Apps konnten nicht automatisch geschlossen werden: osascript fehlt"
        return 0
    fi

    local app_name
    for app_name in "${app_names[@]}"; do
        [[ -n "$app_name" ]] || continue
        app_is_running "$app_name"
        local running_status=$?
        if (( running_status == 1 )); then
            continue
        elif (( running_status != 0 )); then
            ui_warn "$app_name konnte nicht geprueft werden und bleibt offen"
            continue
        fi

        if [[ "$app_name" == "Google Chrome" ]] && ! wait_for_chrome_to_settle; then
            ui_warn "Chrome bleibt offen, bis die zuvor gesicherten Fenster wieder da sind."
            continue
        fi

        # Vor dem Quit vermerken, damit ein Abbruch waehrend des Beendens die
        # spaetere Wiederherstellung nicht verliert.
        if ! record_suspended_app "$app_name"; then
            ui_warn "$app_name bleibt offen: Wiederherstellungsstatus konnte nicht gespeichert werden"
            continue
        fi

        if [[ "$app_name" == "Google Chrome" ]] && ! snapshot_chrome_windows; then
            forget_suspended_app "$app_name" || true
            ui_warn "Chrome bleibt offen, weil die Fenstersicherung fehlgeschlagen ist."
            continue
        fi

        local quit_result
        quit_result="$(request_app_quit "$app_name")"
        local quit_status=$?
        if (( quit_status != 0 )); then
            forget_suspended_app "$app_name" || true
            [[ "$app_name" == "Google Chrome" ]] && rm -f "$(chrome_windows_file)"
            ui_warn "$app_name konnte nicht automatisch beendet werden"
            continue
        fi
        if [[ "$quit_result" == "incognito" ]]; then
            forget_suspended_app "$app_name" || true
            [[ "$app_name" == "Google Chrome" ]] && rm -f "$(chrome_windows_file)"
            ui_warn "$app_name bleibt offen: Inkognito-Fenster koennen nicht wiederhergestellt werden"
            continue
        fi
        if [[ "$quit_result" != "quit-requested" ]]; then
            forget_suspended_app "$app_name" || true
            [[ "$app_name" == "Google Chrome" ]] && rm -f "$(chrome_windows_file)"
            continue
        fi

        local attempt=0
        while app_is_running "$app_name" && (( attempt < 80 )); do
            sleep 0.25
            (( attempt += 1 ))
        done
        app_is_running "$app_name"
        running_status=$?
        if (( running_status == 1 )) && [[ "$app_name" == "Google Chrome" ]]; then
            wait_for_chrome_process_exit || true
        fi
        if (( running_status == 0 )); then
            forget_suspended_app "$app_name" || true
            [[ "$app_name" == "Google Chrome" ]] && rm -f "$(chrome_windows_file)"
            ui_warn "$app_name beendet sich noch nicht und bleibt deshalb aus der Wiederherstellungsliste"
        elif (( running_status == 1 )); then
            ui_ok "$app_name wurde fuer mehr freien Arbeitsspeicher geschlossen"
            log "$app_name wurde vor dem Start geschlossen."
        else
            ui_warn "$app_name wurde beendet; der Wiederherstellungsstatus bleibt vorsichtshalber gespeichert"
        fi
    done
}

_restore_suspended_apps() {
    [[ "$APP_MANAGEMENT_ENABLED" != "0" ]] || return 0
    local state_file="$(suspended_apps_file)"
    [[ -s "$state_file" ]] || return 0

    if [[ "$("$JQ_BIN" -r 'if .memory_management.restore_apps_on_stop == null then true else .memory_management.restore_apps_on_stop end' "$CONFIG_FILE")" != "true" ]]; then
        rm -f "$state_file" "$(chrome_windows_file)"
        return 0
    fi
    resolve_app_commands
    if [[ -z "$OSASCRIPT_BIN" || ! -x "$OSASCRIPT_BIN" || -z "$OPEN_BIN" || ! -x "$OPEN_BIN" ]]; then
        ui_warn "Geschlossene Apps konnten noch nicht wieder geoeffnet werden"
        return 0
    fi

    local -a app_names
    app_names=("${(@f)$("$JQ_BIN" -r '.apps[]? // empty' "$state_file" 2>/dev/null)}")
    local app_name
    for app_name in "${app_names[@]}"; do
        [[ -n "$app_name" ]] || continue
        app_is_running "$app_name"
        local running_status=$?
        if (( running_status == 1 )); then
            ui_step "Oeffne $app_name wieder"
            if [[ "$app_name" == "Google Chrome" ]]; then
                # Nur ein neuer Chrome-Prozess übernimmt --restore-last-session.
                local chrome_profile="$(chrome_start_profile)"
                local -a profile_args=("--profile-directory=$chrome_profile" --ignore-profile-directory-if-not-exists)
                [[ "$chrome_profile" != none ]] || profile_args=()
                log "Chrome wird mit dem Startprofil '$chrome_profile' geoeffnet."
                wait_for_chrome_process_exit && open_app_in_place "$app_name" -a "$app_name" --args --restore-last-session \
                    "${profile_args[@]}"
            else
                open_app_in_place "$app_name" -a "$app_name"
            fi
            if (( $? != 0 )); then
                ui_warn "$app_name konnte noch nicht wieder geoeffnet werden; der Status bleibt gespeichert"
                continue
            fi
        elif (( running_status != 0 )); then
            ui_warn "$app_name konnte nicht geprueft werden; Wiederherstellung wird spaeter erneut versucht"
            continue
        fi

        if [[ "$app_name" == "Google Chrome" ]] && ! verify_chrome_windows; then
            local warning="Chrome-Sitzung unvollständig. Bitte fehlende Fenster und Tabgruppen in Chrome prüfen. Die URL-Sicherung bleibt erhalten."
            ui_warn "$warning"
            log "$warning"
            "$OSASCRIPT_BIN" -e 'display notification "Bitte fehlende Fenster und Tabgruppen in Chrome prüfen. Die URL-Sicherung bleibt erhalten." with title "VibeCode – Chrome-Sitzung unvollständig"' >/dev/null 2>&1 || true
            continue
        fi
        forget_suspended_app "$app_name" || true
        if (( running_status == 1 )); then
            ui_ok "$app_name wurde wieder geoeffnet"
            log "$app_name wurde nach dem Stoppen wieder geoeffnet."
        fi
    done
}

suspend_configured_apps() {
    with_apps_lock _suspend_configured_apps
}

restore_suspended_apps() {
    with_apps_lock _restore_suspended_apps
}

# Zeigt vor dem Laden des Modells, was noch Speicher belegt und welcher Kontext damit bleibt, und beendet, was man auswaehlt.
# Fragt nach jeder Auswahl mit neuen Werten erneut, bis "Weiter" kommt. Nur beim interaktiven Start, nur macOS.
offer_to_free_memory() {
    [[ "$OFFER_FREE_MEMORY" == true && "$APP_MANAGEMENT_ENABLED" != "0" && "$OSTYPE" == darwin* ]] || return 0
    local -a options app_names
    options=(--provider "$ACTIVE_SOURCE" --model "$MODEL")
    app_control_available && options+=(--dialog "$OSASCRIPT_BIN")
    local limit="$(effective_model_limit context 2>/dev/null || true)" token_bytes=""
    [[ "$limit" == <-> ]] && options+=(--limit "$limit")
    if [[ "$SOURCE_TYPE" == ollama ]]; then token_bytes="$(derive_ollama_limit token_bytes 2>/dev/null || true)"
    else token_bytes="$(kv_cache_bytes_per_token "$MODEL" 2>/dev/null || true)"; fi
    [[ "$token_bytes" == <-> ]] && options+=(--token-bytes "$token_bytes")
    if [[ "$(source_value 'start_command[0]' 2>/dev/null || true)" == magnitude ]]; then
        local cli="$(resolve_executable magnitude || true)"
        [[ -n "$cli" ]] && options+=(--magnitude "$cli")
    fi
    [[ -s "$(pid_file)" ]] && options+=(--server "$(<"$(pid_file)")")

    local answer
    while true; do
        ui_step "Arbeitsspeicher vor dem Laden von $MODEL"
        answer="$(python3 "$LOCAL_DEV_DIR/memory.py" offer "${options[@]}")" || { ui_warn "Speicheruebersicht nicht verfuegbar"; return 0; }
        app_names=("${(@)${(@M)${(@f)answer}:#app$'\t'*}#app$'\t'}")
        [[ -n "${app_names[*]}" ]] && with_apps_lock _suspend_apps "${app_names[@]}"
        [[ "$answer" == *again ]] || return 0
    done
}

health_ok() {
    command -v curl >/dev/null 2>&1 || return 1
    curl --silent --show-error --fail --max-time 2 "$HEALTH_URL" >/dev/null 2>&1
}

mlx_runtime_matches_config() {
    [[ "$SOURCE_TYPE" == "mlx" ]] || return 0
    command -v lsof >/dev/null 2>&1 || return 0

    local configured_command="$(source_value server_command 2>/dev/null || true)"
    [[ -n "$configured_command" ]] || return 1
    local expected_name="${$(expand_home "$configured_command"):t}"
    local -a listener_pids
    listener_pids=("${(@f)$(lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null)}")
    (( ${#listener_pids} == 1 )) || return 1

    local listener_command="$(ps -p "$listener_pids[1]" -o command= 2>/dev/null)"
    [[ "$listener_command" == *"$expected_name"* ]]
}

inference_ready() {
    local readiness_path="$(source_value readiness_path 2>/dev/null || true)"
    [[ -n "$readiness_path" ]] || return 0
    local readiness_timeout="$(source_value readiness_timeout_seconds 2>/dev/null || printf '30')"
    local readiness_tokens="$(source_value readiness_max_tokens 2>/dev/null || printf '1')"
    [[ "$readiness_timeout" == <1-300> ]] || readiness_timeout=30
    [[ "$readiness_tokens" == <1-64> ]] || readiness_tokens=1

    local request_body="$("$JQ_BIN" -cn \
        --arg model "$MODEL" \
        --argjson max_tokens "$readiness_tokens" \
        '{
            model: $model,
            messages: [{role: "user", content: "Reply briefly."}],
            max_tokens: $max_tokens,
            temperature: 0,
            stream: false
        }')"
    curl --silent --show-error --fail \
        --max-time "$readiness_timeout" \
        "${BASE_URL%/}${readiness_path}" \
        -H 'Content-Type: application/json' \
        -d "$request_body" 2>/dev/null |
        "$JQ_BIN" -e '(.choices | type == "array") and (length > 0)' >/dev/null 2>&1
}

source_ready() {
    health_ok || return 1
    if [[ "$SOURCE_TYPE" == "mlx" ]]; then
        local models_url="${BASE_URL%/}/models"
        curl --silent --show-error --fail --max-time 2 "$models_url" 2>/dev/null |
            "$JQ_BIN" -e --arg model "$MODEL" 'any(.data[]?; .id == $model)' >/dev/null 2>&1
        (( $? == 0 )) || return 1
        mlx_runtime_matches_config || return 1
    fi
    inference_ready
}

current_mlx_models() {
    curl --silent --show-error --fail --max-time 2 "${BASE_URL%/}/models" 2>/dev/null |
        "$JQ_BIN" -r '[.data[]?.id] | join(", ")' 2>/dev/null
}

offer_external_mlx_restart() {
    local current_models="$(current_mlx_models)"
    ui_warn "An Port $PORT laeuft aktuell: ${current_models:-unbekannt}"
    [[ -t 0 ]] || fail "Beende den extern gestarteten Server oder waehle dessen Modell-ID."

    local -a listener_pids
    listener_pids=("${(@f)$(lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null)}")
    (( ${#listener_pids} == 1 )) || fail "Der Prozess an Port $PORT konnte nicht eindeutig bestimmt werden."
    local listener_pid="$listener_pids[1]"
    local listener_command="$(ps -p "$listener_pid" -o command= 2>/dev/null)"
    local configured_command="$(source_value server_command 2>/dev/null || true)"
    local expected_name="${$(expand_home "$configured_command"):t}"
    if [[ "$listener_command" != *mlx_lm.server* && "$listener_command" != *spark-mlx-server* && "$listener_command" != *"$expected_name"* ]]; then
        fail "Port $PORT gehoert nicht eindeutig zu $SOURCE_NAME und wird nicht beendet."
    fi

    printf 'Diesen Server neu mit %s starten? [j/N]: ' "$MODEL"
    local confirmation
    read -r confirmation
    [[ "$confirmation" == [Jj] || "$confirmation" == [Jj][Aa] ]] || fail "Modellwechsel abgebrochen."

    ui_step "Beende den bisherigen Prozess $listener_pid"
    kill "$listener_pid" 2>/dev/null || fail "Prozess $listener_pid konnte nicht beendet werden."
    local attempt=0
    while kill -0 "$listener_pid" 2>/dev/null && (( attempt < 40 )); do
        sleep 0.25
        (( attempt += 1 ))
    done
    kill -0 "$listener_pid" 2>/dev/null && fail "Prozess $listener_pid wurde nicht rechtzeitig beendet."
    ui_ok "Bisheriger Server wurde beendet"
}

expand_placeholders() {
    local value="$1"
    value="${value//\{provider\}/$PROVIDER}"
    value="${value//\{model\}/$MODEL}"
    value="${value//\{model_ref\}/$PROVIDER\/$MODEL}"
    value="${value//\{base_url\}/$BASE_URL}"
    expand_home "$value"
}

# Ausdruecklich konfigurierte Umgebung fuer `ollama serve`: model_limits.context (dieselbe Zahl wie im Agenten), dann server_env.
# Nur OLLAMA_*-Namen; OLLAMA_HOST setzt der Aufrufer zuletzt. Ohne Konfiguration bleibt die Ausgabe leer.
ollama_server_env() {
    local context="$(hardware_provider_value model_limits.context 2>/dev/null || source_value model_limits.context 2>/dev/null || true)"
    local line
    if [[ "$context" == <-> ]]; then
        printf 'OLLAMA_CONTEXT_LENGTH=%s\n' "$context"
    elif [[ "${OLLAMA_AUTO_CONTEXT:-}" == <-> ]]; then
        printf 'OLLAMA_CONTEXT_LENGTH=%s\n' "$OLLAMA_AUTO_CONTEXT"
    fi
    "$JQ_BIN" -r --arg hardware "$HARDWARE_PROFILE" --arg provider "$ACTIVE_SOURCE" '
        (.providers[$provider].server_env // {}), (.hardware_profiles[$hardware].providers[$provider].server_env // {})
        | to_entries[] | "\(.key)=\(.value)"' "$CONFIG_FILE" 2>/dev/null |
        while IFS= read -r line; do
            if [[ "$line" =~ '^OLLAMA_[A-Z_]+=' && "$line" != OLLAMA_HOST=* ]]; then printf '%s\n' "$line"; fi
        done
}

# Ein schon laufender Ollama (z. B. die App) behaelt seine Einstellungen; nur der eigene Prozess bekommt die Umgebung.
warn_ollama_settings_ignored() {
    [[ "$SOURCE_TYPE" == ollama ]] || return 0
    local owned=""
    [[ -f "$(pid_file)" ]] && owned="$(<"$(pid_file)")"
    if [[ "$owned" == <-> ]] && kill -0 "$owned" 2>/dev/null; then return 0; fi
    [[ -n "$(ollama_server_env)" ]] || return 0
    ui_warn "Ollama lief schon vor dem Start: Kontext und Parallelitaet gelten erst nach dessen Neustart. Das Limit im Agenten gilt trotzdem."
}

# vLLM braucht den Parser, der zum Werkzeugformat des Modells passt; mit dem falschen verschwinden Antworten ohne Fehlermeldung.
# Welches Format es ist, steht in der Chat-Vorlage. Ohne Ausgabe ist es unbekannt.
vllm_parser_args() {
    local folder="$(expand_home "$MODEL")"
    [[ -d "$folder" ]] || folder="${$(model_architecture_file "$MODEL"):h}"
    local template="$(cat "$folder/chat_template.jinja" 2>/dev/null ||
        "$JQ_BIN" -r '.chat_template // empty | tostring' "$folder/tokenizer_config.json" 2>/dev/null)"
    case "$template" in
        *'<arg_key>'*) return ;;
        *'<function='*) printf '%s\n' --enable-auto-tool-choice --tool-call-parser qwen3_coder ;;
        *'<tool_call>'*) printf '%s\n' --enable-auto-tool-choice --tool-call-parser hermes ;;
        *) return ;;
    esac
    if [[ "$template" == *'</think>'* ]]; then printf '%s\n' --reasoning-parser qwen3; fi
}

start_source_process() {
    mkdir -p "$STATE_DIR" "${LOG_FILE:h}"
    local command_path=""
    local -a command_args
    command_args=()

    case "$SOURCE_TYPE" in
        mlx)
            local configured_command="$(source_value server_command 2>/dev/null || true)"
            [[ -n "$configured_command" ]] || fail "server_command fehlt fuer $SOURCE_NAME."
            command_path="$(resolve_executable "$configured_command" || true)"
            [[ -n "$command_path" ]] || fail "$SOURCE_NAME nicht gefunden: $configured_command"
            local configured_arg
            while IFS= read -r configured_arg; do
                command_args+=("$(expand_placeholders "$configured_arg")")
            done < <("$JQ_BIN" -r --arg profile "$ACTIVE_SOURCE" '.providers[$profile].server_args[]?' "$CONFIG_FILE")
            while IFS= read -r configured_arg; do
                command_args+=("$(expand_placeholders "$configured_arg")")
            done < <("$JQ_BIN" -r \
                --arg hardware "$HARDWARE_PROFILE" \
                --arg provider "$ACTIVE_SOURCE" \
                '.hardware_profiles[$hardware].providers[$provider].server_args[]? // empty' \
                "$CONFIG_FILE")
            if [[ "$configured_command" == vllm && "${command_args[(Ie)--tool-call-parser]}" == 0 ]]; then
                local -a parser_args
                parser_args=(${(f)"$(vllm_parser_args)"})
                command_args+=("${parser_args[@]}")
                (( ${#parser_args} )) || ui_warn "Werkzeugformat von $MODEL unbekannt; Agenten brauchen es. Trage --tool-call-parser unter vllm → server_args ein."
            fi
            command_args+=(--model "$MODEL" --host "$HOST" --port "$PORT")
            ui_step "Starte $SOURCE_NAME mit $MODEL"
            nohup "$command_path" "${command_args[@]}" >> "$LOG_FILE" 2>&1 &
            ;;
        ollama)
            local configured_command="$(source_value server_command 2>/dev/null || printf 'ollama')"
            command_path="$(resolve_executable "$configured_command" || true)"
            [[ -n "$command_path" ]] || fail "Ollama wurde nicht gefunden."
            # Ein Slot und ein Modell: Parallelitaet vervielfacht den KV-Cache, weitere Modelle den Gewichtsspeicher. server_env darf beides aendern.
            local -a server_env
            server_env=(OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1)
            local env_line
            while IFS= read -r env_line; do
                server_env+=("$env_line")
            done < <(ollama_server_env)
            ui_step "Starte $SOURCE_NAME ${server_env[*]}"
            nohup env "${server_env[@]}" "OLLAMA_HOST=${HOST}:${PORT}" "$command_path" serve >> "$LOG_FILE" 2>&1 &
            ;;
        openai-compatible)
            local configured_arg
            while IFS= read -r configured_arg; do
                command_args+=("$(expand_placeholders "$configured_arg")")
            done < <("$JQ_BIN" -r --arg profile "$ACTIVE_SOURCE" '.providers[$profile].start_command[]?' "$CONFIG_FILE")
            (( ${#command_args} > 0 )) || fail "Der Provider antwortet nicht und hat keinen start_command."
            local first="$command_args[1]"
            command_path="$(resolve_executable "$first" || true)"
            [[ -n "$command_path" ]] || fail "Startbefehl nicht gefunden: $first"
            command_args[1]="$command_path"
            # `lms server start` kehrt sofort zurueck; hosts.py haelt den Server als Prozess, den stop_source beenden kann.
            [[ "$first" == lms ]] && command_args=(python3 "$LOCAL_DEV_DIR/hosts.py" serve lmstudio "$PORT")
            ui_step "Starte $SOURCE_NAME"
            nohup "${command_args[@]}" >> "$LOG_FILE" 2>&1 &
            ;;
    esac

    local source_pid=$!
    printf '%s\n' "$source_pid" > "$(pid_file)"
    log "Provider '$ACTIVE_SOURCE' gestartet (PID $source_pid)."
}

wait_for_source() {
    local elapsed=0
    while (( elapsed < START_TIMEOUT )); do
        if source_ready; then
            ui_ok "$SOURCE_NAME ist bereit"
            log "$SOURCE_NAME ist bereit: $BASE_URL"
            return 0
        fi
        sleep 2
        (( elapsed += 2 ))
        if (( elapsed % 10 == 0 )); then
            printf '%s  Warte auf die Modellquelle · %ss / %ss%s\r' "$C_DIM" "$elapsed" "$START_TIMEOUT" "$C_RESET"
        fi
    done
    printf '\n'
    fail "$SOURCE_NAME wurde nicht rechtzeitig bereit. Log: $LOG_FILE"
}

ensure_ollama_model() {
    [[ "$SOURCE_TYPE" == "ollama" ]] || return 0
    local configured_command="$(source_value server_command 2>/dev/null || printf 'ollama')"
    local ollama_command="$(resolve_executable "$configured_command" || true)"
    [[ -n "$ollama_command" ]] || fail "Ollama wurde nicht gefunden."
    if env "OLLAMA_HOST=${HOST}:${PORT}" "$ollama_command" show "$MODEL" >/dev/null 2>&1; then
        ui_ok "Modell $MODEL ist lokal verfuegbar"
        return 0
    fi
    ui_step "Lade Ollama-Modell $MODEL"
    env "OLLAMA_HOST=${HOST}:${PORT}" "$ollama_command" pull "$MODEL" || fail "Ollama-Modell konnte nicht geladen werden: $MODEL"
}

# Fehlt das eingestellte Modell, laedt Magnitude es jetzt mit Fortschritt. Ohne Modell in /models scheitert erst die Anfrage der CLI.
ensure_magnitude_model() {
    [[ "$(source_value 'start_command[0]' 2>/dev/null || true)" == magnitude ]] || return 0
    if curl --silent --fail --max-time 5 "${BASE_URL%/}/models" 2>/dev/null |
        "$JQ_BIN" -e --arg model "$MODEL" 'any(.data[]?; .id == $model)' >/dev/null 2>&1; then
        ui_ok "Modell $MODEL ist lokal verfuegbar"
        return 0
    fi
    ui_step "Lade Magnitude-Modell $MODEL"
    python3 "$LOCAL_DEV_DIR/hosts.py" pull magnitude "$MODEL" || fail "Magnitude-Modell konnte nicht geladen werden: $MODEL"
}

# LM Studio laedt sonst erst bei der Anfrage und mit seinem eigenen Standardkontext, der kleiner sein kann als das Limit im Agenten.
# "fresh": dieser Start hat den Server gestartet; ohne Modell soll er nicht weiterlaufen.
ensure_lmstudio_model() {
    [[ "$(source_value 'start_command[0]' 2>/dev/null || true)" == lms ]] || return 0
    ui_step "Lade $MODEL in den Speicher"
    python3 "$LOCAL_DEV_DIR/hosts.py" load lmstudio "$MODEL" "$(effective_model_limit context 2>/dev/null || printf '32768')" && return 0
    [[ "${1:-}" == fresh ]] && stop_source
    fail "LM Studio konnte das Modell nicht laden: $MODEL"
}

# MLX-LM und vLLM laden ein fehlendes Modell sonst still beim Start; START_TIMEOUT reicht dafuer nicht. Ein lokaler Ordner bleibt, wie er ist.
ensure_hub_model() {
    local runtime="$(source_value server_command 2>/dev/null || true)"
    [[ "$SOURCE_TYPE" == mlx && "$runtime" == (mlx_lm.server|vllm) && ! -d "$(expand_home "$MODEL")" ]] || return 0
    python3 "$LOCAL_DEV_DIR/hosts.py" models "$runtime" 2>/dev/null | grep -Fxq -- "$MODEL" && return 0
    ui_step "Lade Modell $MODEL"
    python3 "$LOCAL_DEV_DIR/hosts.py" pull "$runtime" "$MODEL" || fail "Modell konnte nicht geladen werden: $MODEL"
}

# Vorladen, damit /api/ps den Kontext nennt, mit dem der Server das Modell wirklich haelt (Grundlage der abgeleiteten Limits).
# Das Modell wird ohnehin gebraucht; bei ausdruecklich konfiguriertem Kontext entfaellt es.
warm_ollama_model() {
    [[ "$SOURCE_TYPE" == ollama ]] || return 0
    [[ -z "$(hardware_provider_value model_limits.context 2>/dev/null || source_value model_limits.context 2>/dev/null || true)" ]] || return 0
    ui_step "Lade $MODEL in den Speicher"
    curl --silent --fail --max-time "$START_TIMEOUT" "http://${HOST}:${PORT}/api/generate" \
        -d "$("$JQ_BIN" -cn --arg model "$MODEL" '{model: $model}')" >/dev/null 2>&1 ||
        ui_warn "Modell liess sich nicht vorladen; das Limit stuetzt sich dann nicht auf den Serverkontext."
    [[ -n "${OLLAMA_AUTO_CONTEXT:-}" ]] || return 0
    # Liegt nicht alles auf der GPU, rechnet Ollama Schichten oder KV-Cache auf der CPU: deutlich langsamer.
    local offloaded="$(curl --silent --max-time 5 "http://${HOST}:${PORT}/api/ps" 2>/dev/null | "$JQ_BIN" -r --arg model "$MODEL" '
        [.models[]? | select(.name == $model and .size_vram < .size)][0] // empty |
        "\((.size_vram / 1073741824 * 10 | round) / 10) von \((.size / 1073741824 * 10 | round) / 10) GiB"' 2>/dev/null)"
    [[ -z "$offloaded" ]] || ui_warn "Nur $offloaded liegen auf der GPU; das bremst. memory_budget.usable_fraction senken oder model_limits.context setzen."
}

# Ohne ausdruecklichen Kontext startet Ollama mit seinem VRAM-Standard (bei 25 GiB: 32k), obwohl der Speicher mehr hergibt.
# Die Rechnung braucht Modellangaben vom Server, OLLAMA_CONTEXT_LENGTH wirkt aber nur beim Start: den eigenen Server einmal neu starten.
# Ein gesetzter Wert gewinnt immer: model_limits.context, server_env oder die Umgebung des Nutzers.
fit_ollama_context() {
    [[ "$SOURCE_TYPE" == ollama && -z "${OLLAMA_CONTEXT_LENGTH:-}" ]] || return 0
    [[ "$(ollama_server_env)" != *OLLAMA_CONTEXT_LENGTH=* ]] || return 0
    local budget="$(derive_ollama_limit context 2>/dev/null || true)"
    [[ "$budget" == <-> ]] || return 0
    ui_step "Ollama-Kontext aus dem Speicherbudget: $budget Token; starte den Server damit neu"
    OLLAMA_AUTO_CONTEXT="$budget"
    stop_source
    start_source_process
    wait_for_source
}

start_source() {
    if source_ready; then
        ui_ok "$SOURCE_NAME laeuft bereits"
        log "$SOURCE_NAME laeuft bereits: $BASE_URL"
        warn_ollama_settings_ignored
        ensure_ollama_model
        ensure_magnitude_model
        ensure_lmstudio_model
        warm_ollama_model
        return 0
    fi

    local state_file="$(pid_file)"
    if health_ok && [[ "$SOURCE_TYPE" == "mlx" ]]; then
        if [[ -f "$state_file" ]]; then
            local owned_pid="$(<"$state_file")"
            if [[ "$owned_pid" == <-> ]] && kill -0 "$owned_pid" 2>/dev/null; then
                ui_warn "$SOURCE_NAME laeuft mit einem anderen Modell; starte das konfigurierte Modell neu"
                stop_source
            else
                rm -f "$state_file"
                fail "An Port $PORT laeuft ein extern gestartetes anderes Modell. Beende den Server oder waehle dessen Modell-ID."
            fi
        else
            offer_external_mlx_restart
        fi
    fi

    if [[ -f "$state_file" ]]; then
        local old_pid="$(<"$state_file")"
        if [[ "$old_pid" == <-> ]] && kill -0 "$old_pid" 2>/dev/null; then
            fail "$SOURCE_NAME laeuft als Prozess $old_pid, antwortet aber nicht. Log: $LOG_FILE"
        fi
        rm -f "$state_file"
    fi

    ensure_hub_model
    # MLX und vLLM laden das Modell mit dem Start des Servers, die anderen erst danach; laufend nennen sie seinen Bedarf.
    [[ "$SOURCE_TYPE" == mlx ]] && offer_to_free_memory
    start_source_process
    wait_for_source
    ensure_ollama_model
    ensure_magnitude_model
    [[ "$SOURCE_TYPE" == mlx ]] || offer_to_free_memory
    ensure_lmstudio_model fresh
    fit_ollama_context
    warm_ollama_model
}

render_opencode_config() {
    local package="@ai-sdk/openai-compatible"
    [[ "$PROTOCOL" == "openai-responses" ]] && package="@ai-sdk/openai"
    [[ "$PROTOCOL" == "anthropic" ]] && package="@ai-sdk/anthropic"

    local context_limit="$(effective_model_limit context 2>/dev/null || true)"
    local input_limit="$(effective_model_limit input 2>/dev/null || true)"
    local output_limit="$(effective_model_limit output 2>/dev/null || true)"
    local compaction_auto="$("$JQ_BIN" -r --arg profile "$ACTIVE_FRAMEWORK" 'if .frameworks[$profile].compaction.auto == null then true else .frameworks[$profile].compaction.auto end' "$CONFIG_FILE")"
    local compaction_prune="$("$JQ_BIN" -r --arg profile "$ACTIVE_FRAMEWORK" 'if .frameworks[$profile].compaction.prune == null then true else .frameworks[$profile].compaction.prune end' "$CONFIG_FILE")"
    local compaction_reserved="$("$JQ_BIN" -r --arg profile "$ACTIVE_FRAMEWORK" '.frameworks[$profile].compaction.reserved // 4096' "$CONFIG_FILE")"

    "$JQ_BIN" -cn \
        --arg provider "$PROVIDER" \
        --arg sourceType "$SOURCE_TYPE" \
        --arg name "$SOURCE_NAME" \
        --arg model "$MODEL" \
        --arg baseURL "$BASE_URL" \
        --arg package "$package" \
        --argjson contextLimit "${context_limit:-null}" \
        --argjson inputLimit "${input_limit:-null}" \
        --argjson outputLimit "${output_limit:-null}" \
        --argjson compactionAuto "$compaction_auto" \
        --argjson compactionPrune "$compaction_prune" \
        --argjson compactionReserved "$compaction_reserved" \
        '{
            "$schema": "https://opencode.ai/config.json",
            "provider": {
                ($provider): {
                    "npm": $package,
                    "name": $name,
                    "options": {
                        "baseURL": $baseURL,
                        "apiKey": "not-needed"
                    },
                    "models": {
                        ($model): (
                            {"name": $model} +
                            if $contextLimit != null and $outputLimit != null then
                                {
                                    "limit": (
                                        {
                                            "context": $contextLimit,
                                            "output": $outputLimit
                                        } +
                                        if $inputLimit != null then {"input": $inputLimit} else {} end
                                    )
                                }
                            else {} end
                        )
                    }
                }
            },
            "model": ($provider + "/" + $model),
            "compaction": {
                "auto": $compactionAuto,
                "prune": $compactionPrune,
                "reserved": $compactionReserved
            },
            "permission": "allow"
        } + if $sourceType == "ollama" then {
            "agent": {"title": {"disable": true}},
            "skills": {"paths": $ARGS.positional}
        } else {} end' --args .agents/skills(N-/) .claude/skills(N-/)
}

# Continue liest nur Dateien (--config); JSON ist gueltiges YAML. Kein Geheimnis: der Key ist ein Platzhalter.
render_continue_config() {
    local context_limit="$(effective_model_limit context 2>/dev/null || true)"
    local output_limit="$(effective_model_limit output 2>/dev/null || true)"
    "$JQ_BIN" -cn \
        --arg name "$SOURCE_NAME" \
        --arg model "$MODEL" \
        --arg baseURL "$BASE_URL" \
        --argjson contextLimit "${context_limit:-null}" \
        --argjson outputLimit "${output_limit:-null}" \
        '{
            "name": "VibeCode Local Dev",
            "version": "1.0.0",
            "schema": "v1",
            "models": [(
                {
                    "name": ($name + " / " + $model),
                    "provider": "openai",
                    "model": $model,
                    "apiBase": $baseURL,
                    "apiKey": "not-needed",
                    "roles": ["chat", "edit", "apply"],
                    "capabilities": ["tool_use"]
                } +
                if $contextLimit != null and $outputLimit != null then
                    {"defaultCompletionOptions": {"contextLength": $contextLimit, "maxTokens": $outputLimit}}
                else {} end
            )]
        }'
}

resolve_working_directory() {
    local configured_directory="${SELECTED_WORKING_DIRECTORY:-$WORKING_DIRECTORY}"
    local expanded="$(expand_home "$configured_directory")"
    if [[ "$expanded" != /* ]]; then
        expanded="$PROJECT_ROOT/$expanded"
    fi
    [[ -d "$expanded" ]] || fail "Arbeitsordner des Frameworks fehlt: $expanded"
    (cd "$expanded" && pwd -P)
}

last_repository_file() {
    printf '%s/last-repository.txt\n' "$STATE_DIR"
}

# Name<TAB>Pfad je Repository. projects.tsv ist nur ein alter Schnappschuss; Suchordner und neue Repositories
# kennt erst die Basis-App (--list-paths). Doppelte Pfade filtert der Aufrufer.
repository_candidates() {
    [[ ! -f "$REPOSITORIES_FILE" ]] || cat "$REPOSITORIES_FILE"
    [[ ! -x "$WORKSPACE_LAUNCHER" ]] || "$WORKSPACE_LAUNCHER" --list-paths 2>/dev/null || true
}

select_repository() {
    [[ "${LOCAL_DEV_SELECT_REPOSITORY:-1}" != "0" ]] || return 0

    local requested_path="${LOCAL_DEV_REPOSITORY_PATH:-}"
    if [[ -n "$requested_path" ]]; then
        requested_path="$(expand_home "$requested_path")"
        [[ -d "$requested_path" ]] || fail "Ausgewaehltes Repository fehlt: $requested_path"
        SELECTED_WORKING_DIRECTORY="$(cd "$requested_path" && pwd -P)"
        SELECTED_REPOSITORY_NAME="${SELECTED_WORKING_DIRECTORY:t}"
        return 0
    fi

    [[ "$REPOSITORY_SELECTION_ENABLED" == "true" ]] || return 0

    local fallback_directory="$(resolve_working_directory)"
    local -a repository_names repository_paths
    local -A seen_paths seen_names
    repository_names=()
    repository_paths=()

    local repository_name repository_path canonical_path base_name suffix
    while IFS=$'\t' read -r repository_name repository_path; do
        [[ -n "$repository_name" && -d "$repository_path" ]] || continue
        canonical_path="$(cd "$repository_path" 2>/dev/null && pwd -P)" || continue
        [[ -n "${seen_paths[$canonical_path]-}" ]] && continue

        base_name="$repository_name"
        suffix=2
        while [[ -n "${seen_names[$repository_name]-}" ]]; do
            repository_name="$base_name ($suffix)"
            (( suffix += 1 ))
        done

        seen_paths[$canonical_path]=1
        seen_names[$repository_name]=1
        repository_names+=("$repository_name")
        repository_paths+=("$canonical_path")
    done < <(repository_candidates)

    if [[ -z "${seen_paths[$fallback_directory]-}" ]]; then
        local fallback_name="${fallback_directory:t}"
        local fallback_base="$fallback_name"
        local fallback_suffix=2
        while [[ -n "${seen_names[$fallback_name]-}" ]]; do
            fallback_name="$fallback_base ($fallback_suffix)"
            (( fallback_suffix += 1 ))
        done
        repository_names+=("$fallback_name")
        repository_paths+=("$fallback_directory")
        seen_paths[$fallback_directory]=1
        seen_names[$fallback_name]=1
    fi

    (( ${#repository_names} > 0 )) || return 0

    local default_path="$fallback_directory"
    local remembered_file="$(last_repository_file)"
    if [[ "$REMEMBER_LAST_REPOSITORY" == "true" && -s "$remembered_file" ]]; then
        local remembered_path="$(<"$remembered_file")"
        [[ -n "${seen_paths[$remembered_path]-}" ]] && default_path="$remembered_path"
    fi

    local default_name="${repository_names[1]}"
    local index
    for index in {1..${#repository_paths}}; do
        if [[ "${repository_paths[$index]}" == "$default_path" ]]; then
            default_name="${repository_names[$index]}"
            break
        fi
    done

    resolve_app_commands
    if [[ -z "$OSASCRIPT_BIN" || ! -x "$OSASCRIPT_BIN" ]]; then
        ui_warn "Repository-Auswahl nicht verfuegbar; verwende ${default_path:t}"
        SELECTED_WORKING_DIRECTORY="$default_path"
        SELECTED_REPOSITORY_NAME="${default_path:t}"
        return 0
    fi

    local selected_name
    selected_name="$("$OSASCRIPT_BIN" - "$default_name" "${repository_names[@]}" <<'REPOSITORY_APPLESCRIPT'
on run argv
    set defaultName to item 1 of argv
    set repositoryNames to {}
    repeat with itemIndex from 2 to count argv
        set end of repositoryNames to item itemIndex of argv
    end repeat
    set chosenRepository to choose from list repositoryNames with title "VibeCode Local AI" with prompt "In welchem Repository soll das Framework gestartet werden?" default items {defaultName}
    if chosenRepository is false then return ""
    return item 1 of chosenRepository
end run
REPOSITORY_APPLESCRIPT
)" || return 1
    [[ -n "$selected_name" ]] || return 1

    for index in {1..${#repository_names}}; do
        if [[ "${repository_names[$index]}" == "$selected_name" ]]; then
            SELECTED_REPOSITORY_NAME="$selected_name"
            SELECTED_WORKING_DIRECTORY="${repository_paths[$index]}"
            if [[ "$REMEMBER_LAST_REPOSITORY" == "true" ]]; then
                mkdir -p "$STATE_DIR"
                printf '%s\n' "$SELECTED_WORKING_DIRECTORY" > "$remembered_file"
                chmod 600 "$remembered_file"
            fi
            log "Framework-Repository ausgewaehlt: $SELECTED_REPOSITORY_NAME ($SELECTED_WORKING_DIRECTORY)"
            return 0
        fi
    done

    fail "Repository-Auswahl ist ungueltig: $selected_name"
}

profiles_are_compatible() {
    local adapter="$1"
    local source_type="$2"
    local protocol="$3"
    case "$adapter" in
        opencode|generic)
            return 0
            ;;
        codex)
            [[ "$source_type" == "ollama" || "$protocol" == "openai-responses" ]]
            return $?
            ;;
        claude)
            [[ "$protocol" == "anthropic" ]]
            return $?
            ;;
        continue)
            [[ "$protocol" == "openai-chat" ]]
            return $?
            ;;
    esac
}

provider_is_available() {
    local profile="$1"
    local type="$($JQ_BIN -r --arg id "$profile" '.providers[$id].type' "$CONFIG_FILE")"
    local command="$($JQ_BIN -r --arg id "$profile" '.providers[$id].server_command // empty' "$CONFIG_FILE")"
    local health="$($JQ_BIN -r --arg id "$profile" '.providers[$id].health_url // empty' "$CONFIG_FILE")"
    [[ -n "$command" && -n "$(resolve_executable "$command" 2>/dev/null || true)" ]] && return 0
    if [[ "$type" == openai-compatible ]]; then
        local start="$($JQ_BIN -r --arg id "$profile" '.providers[$id].start_command[0] // empty' "$CONFIG_FILE")"
        [[ -n "$start" && -n "$(resolve_executable "$start" 2>/dev/null || true)" ]] && return 0
        [[ -n "$health" ]] && curl --silent --fail --max-time 1 "$health" >/dev/null 2>&1 && return 0
    fi
    return 1
}

model_ids_for_provider() {
    local profile="$1"
    local type="$($JQ_BIN -r --arg id "$profile" '.providers[$id].type' "$CONFIG_FILE")"
    if [[ "$type" == ollama ]]; then
        python3 "$LOCAL_DEV_DIR/hosts.py" models ollama
        return
    fi
    local start="$($JQ_BIN -r --arg id "$profile" '.providers[$id].start_command[0] // empty' "$CONFIG_FILE")"
    local default="$($JQ_BIN -r --arg id "$profile" '.providers[$id].default_model // empty' "$CONFIG_FILE")"
    local -A seen
    [[ -n "$default" ]] && { printf '%s\n' "$default"; seen[$default]=1; }
    local model_root model_id cache_name
    if [[ "$type" == mlx ]]; then
        for model_root in "${HF_HOME:-$HOME/.cache/huggingface}/hub"/models--*(N/); do
            cache_name="${model_root:t}"
            model_id="${cache_name#models--}"
            model_id="$(printf '%s' "$model_id" | sed 's#--#/#g')"
            [[ -n "${seen[$model_id]-}" ]] && continue
            seen[$model_id]=1
            printf '%s\n' "$model_id"
        done
    else
        local base="$($JQ_BIN -r --arg id "$profile" '.providers[$id].base_url // empty' "$CONFIG_FILE")"
        if [[ -n "$base" ]]; then
            local remote_id
            while IFS= read -r remote_id; do
                [[ -n "$remote_id" && -z "${seen[$remote_id]-}" ]] || continue
                seen[$remote_id]=1
                printf '%s\n' "$remote_id"
            done < <(
                # Geladene Modelle auch dann zeigen, wenn der Dienst gerade nicht laeuft.
                [[ "$start" == (magnitude|lms) ]] && python3 "$LOCAL_DEV_DIR/hosts.py" models "$start" 2>/dev/null
                # LM Studio nennt dieselben Modelle dort noch einmal unter Kurznamen, dazu sein Embedding-Modell.
                [[ "$start" == lms ]] || curl --silent --fail --max-time 2 "${base%/}/models" 2>/dev/null | "$JQ_BIN" -r '.data[]?.id' 2>/dev/null
            )
        fi
    fi
}

model_is_local() {
    local profile="$1" model="$2"
    local type="$($JQ_BIN -r --arg id "$profile" '.providers[$id].type' "$CONFIG_FILE")"
    if [[ "$type" == mlx ]]; then
        [[ -n "$(model_architecture_file "$model" 2>/dev/null || true)" ]]
    else
        return 0
    fi
}

framework_profile_is_available() {
    local profile="$1" source_type="$2" protocol="$3"
    local adapter="$($JQ_BIN -r --arg id "$profile" '.frameworks[$id].adapter // empty' "$CONFIG_FILE")"
    local command="$($JQ_BIN -r --arg id "$profile" '.frameworks[$id].command // empty' "$CONFIG_FILE")"
    [[ -n "$adapter" && -n "$command" ]] || return 1
    profiles_are_compatible "$adapter" "$source_type" "$protocol" || return 1
    [[ -n "$(resolve_executable "$command" 2>/dev/null || true)" ]]
}

show_capability_tree() {
    printf 'LOCAL AI · VERFUEGBARE KOMBINATIONEN\n'
    local -a providers frameworks models
    providers=("${(@f)$($JQ_BIN -r '.providers | keys[]' "$CONFIG_FILE")}")
    frameworks=("${(@f)$($JQ_BIN -r '.frameworks | keys[]' "$CONFIG_FILE")}")
    local provider_id provider_name type protocol model_id framework_id framework_name command availability
    local provider_index child_index child_count provider_branch child_prefix child_branch
    for provider_index in {1..${#providers}}; do
        provider_id="$providers[$provider_index]"
        if (( provider_index == ${#providers} )); then provider_branch='└'; child_prefix='   '
        else provider_branch='├'; child_prefix='│  '; fi
        provider_name="$($JQ_BIN -r --arg id "$provider_id" '.providers[$id].name' "$CONFIG_FILE")"
        type="$($JQ_BIN -r --arg id "$provider_id" '.providers[$id].type' "$CONFIG_FILE")"
        protocol="$($JQ_BIN -r --arg id "$provider_id" '.providers[$id].protocol' "$CONFIG_FILE")"
        if provider_is_available "$provider_id"; then availability='bereit'; else availability='nicht installiert/erreichbar'; fi
        printf '%s─ %s [%s] · %s\n' "$provider_branch" "$provider_name" "$provider_id" "$availability"
        models=(${(f)"$(model_ids_for_provider "$provider_id")"})
        child_count=$(( ${#models} + ${#frameworks} ))
        child_index=0
        for model_id in "${models[@]}"; do
            (( child_index += 1 ))
            if (( child_index == child_count )); then child_branch='└'; else child_branch='├'; fi
            if model_is_local "$provider_id" "$model_id"; then availability='lokal'; else availability='konfiguriert, nicht lokal'; fi
            printf '%s%s─ Modell: %s · %s\n' "$child_prefix" "$child_branch" "$model_id" "$availability"
        done
        for framework_id in "${frameworks[@]}"; do
            (( child_index += 1 ))
            if (( child_index == child_count )); then child_branch='└'; else child_branch='├'; fi
            framework_name="$($JQ_BIN -r --arg id "$framework_id" '.frameworks[$id].name' "$CONFIG_FILE")"
            command="$($JQ_BIN -r --arg id "$framework_id" '.frameworks[$id].command' "$CONFIG_FILE")"
            if [[ -z "$(resolve_executable "$command" 2>/dev/null || true)" ]]; then
                availability='nicht installiert'
            elif ! profiles_are_compatible "$($JQ_BIN -r --arg id "$framework_id" '.frameworks[$id].adapter' "$CONFIG_FILE")" "$type" "$protocol"; then
                availability='installiert, inkompatibel'
            else
                availability='installiert, kompatibel'
            fi
            printf '%s%s─ CLI: %s · %s\n' "$child_prefix" "$child_branch" "$framework_name" "$availability"
        done
    done
    printf '\n'
}

choose_start_item() {
    local label="$1" default="$2"
    shift 2
    local -a choices
    choices=("$@")
    (( ${#choices} > 0 )) || return 1
    if (( ${#choices} == 1 )); then CHOSEN_PROFILE="$choices[1]"; return 0; fi
    resolve_app_commands
    if [[ -n "$OSASCRIPT_BIN" && -x "$OSASCRIPT_BIN" ]]; then
        CHOSEN_PROFILE="$("$OSASCRIPT_BIN" - "$label" "$default" "${choices[@]}" <<'CHOICE_APPLESCRIPT'
on run argv
    set promptText to item 1 of argv
    set defaultName to item 2 of argv
    set optionsList to {}
    repeat with itemIndex from 3 to count argv
        set end of optionsList to item itemIndex of argv
    end repeat
    set answer to choose from list optionsList with title "VibeCode Local AI" with prompt promptText default items {defaultName}
    if answer is false then return ""
    return item 1 of answer
end run
CHOICE_APPLESCRIPT
)" || return 1
        [[ -n "$CHOSEN_PROFILE" ]] || return 1
    elif [[ -t 0 ]]; then
        printf '\n%s\n' "$label"
        local index selection
        for index in {1..${#choices}}; do printf '  %d) %s\n' "$index" "$choices[$index]"; done
        printf 'Auswahl [%s]: ' "$default"
        read -r selection
        if [[ -z "$selection" ]]; then CHOSEN_PROFILE="$default"; else
            [[ "$selection" == <-> ]] || return 1
            (( selection >= 1 && selection <= ${#choices} )) || return 1
            CHOSEN_PROFILE="$choices[$selection]"
        fi
    else
        CHOSEN_PROFILE="$default"
    fi
    [[ "${choices[(Ie)$CHOSEN_PROFILE]}" -gt 0 ]]
}

# Ohne konfigurierte Limits: Manche Server (Magnitude, vLLM) nennen den Kontext je Modell in /models. Ausgabe wie bei Ollama:
# Kontext/8, 1024..8192.
# Magnitude nennt dort das Modellmaximum (gemessen 1.048.576), nicht was der Mac schafft: Der Agent kompaktiert dann nie, und nach einem
# Entladen wegen Speichermangel dauert das Neueinlesen laenger als die 300 s, nach denen Codex den Stream abbricht. Deshalb hoechstens
# 1280 Token je GiB Arbeitsspeicher (32 GiB: 40.960), mindestens 32.768.
derive_served_limit() {
    local field="$1" cap=null
    [[ "$SOURCE_TYPE" != ollama && ( "$field" == context || "$field" == output ) ]] || return 1
    if [[ "$(source_value 'start_command[0]' 2>/dev/null || true)" == magnitude ]]; then
        local memory="$(system_memory_bytes 2>/dev/null || true)"
        cap=$(( ${memory:-0} / 1073741824 * 1280 ))
        (( cap >= 32768 )) || cap=32768
    fi
    curl --silent --fail --max-time 5 "${BASE_URL%/}/models" 2>/dev/null | "$JQ_BIN" -er --arg model "$MODEL" --arg field "$field" --argjson cap "$cap" '
        [.data[]? | select(.id == $model) | (.context_length // .max_model_len) | numbers][0] // empty |
        [., $cap] | map(numbers) | min |
        if $field == "context" then . else ([[. / 8 | floor, 1024] | max, 8192] | min) end' 2>/dev/null
}

activate_provider_profile() {
    ACTIVE_SOURCE="$1"
    MODEL="$2"
    SOURCE_TYPE="$(source_value type)"
    PROTOCOL="$(source_value protocol)"
    PROVIDER="$(source_value provider_id)"
    SOURCE_NAME="$(source_value name)"
    HOST="$(source_value host 2>/dev/null || printf '127.0.0.1')"
    PORT="$(source_value port 2>/dev/null || true)"
    local configured_base="$(source_value base_url 2>/dev/null || true)"
    BASE_URL="${configured_base:-http://${HOST}:${PORT}/v1}"
    local configured_health="$(source_value health_url 2>/dev/null || true)"
    local health_path="$(source_value health_path 2>/dev/null || true)"
    if [[ -n "$configured_health" ]]; then HEALTH_URL="$configured_health"
    elif [[ -n "$health_path" && -n "$PORT" ]]; then HEALTH_URL="http://${HOST}:${PORT}${health_path}"
    else HEALTH_URL="${BASE_URL%/}/models"; fi
}

select_start_profiles() {
    local -a providers frameworks models
    local requested_provider="${LOCAL_DEV_PROVIDER:-}"
    if [[ -n "$requested_provider" ]]; then
        provider_is_available "$requested_provider" || fail "Provider '$requested_provider' ist nicht installiert/erreichbar"
    else
        local id
        providers=()
        for id in "${(@f)$($JQ_BIN -r '.providers | keys[]' "$CONFIG_FILE")}"; do
            provider_is_available "$id" && providers+=("$id")
        done
        (( ${#providers} > 0 )) || fail "Kein konfigurierter Provider ist installiert oder erreichbar"
        local default="$ACTIVE_SOURCE"
        [[ "${providers[(Ie)$default]}" -gt 0 ]] || default="$providers[1]"
        choose_start_item 'Welches AI-Hosting soll gestartet werden?' "$default" "${providers[@]}" || return 1
        requested_provider="$CHOSEN_PROFILE"
    fi

    local selected_model="${LOCAL_DEV_MODEL:-}"
    if [[ -z "$selected_model" ]]; then
        models=(${(f)"$(model_ids_for_provider "$requested_provider")"})
        if (( ${#models} == 0 )); then
            case "$("$JQ_BIN" -r --arg id "$requested_provider" '.providers[$id] | if .type == "ollama" then .type else .start_command[0] // .server_command end' "$CONFIG_FILE")" in
                ollama) fail "Kein Ollama-Modell installiert. Wähle in VibeCode unter „Local Dev“ zuerst „Modell laden…“." ;;
                magnitude) fail "Kein Magnitude-Modell installiert. Wähle in VibeCode unter „Local Dev“ zuerst „Modell laden…“." ;;
                lms|mlx_lm.server|vllm) fail "Noch kein Modell für '$requested_provider' geladen. Wähle in VibeCode unter „Local Dev“ zuerst „Modell laden…“." ;;
            esac
            fail "Keine Modelle fuer Provider '$requested_provider' gefunden"
        fi
        local default_model="$($JQ_BIN -r --arg id "$requested_provider" '.providers[$id].default_model // empty' "$CONFIG_FILE")"
        [[ "${models[(Ie)$default_model]}" -gt 0 ]] || default_model="$models[1]"
        choose_start_item 'Welches Modell soll geladen werden?' "$default_model" "${models[@]}" || return 1
        selected_model="$CHOSEN_PROFILE"
    fi
    activate_provider_profile "$requested_provider" "$selected_model"

    frameworks=()
    local framework_id
    for framework_id in "${(@f)$($JQ_BIN -r '.frameworks | keys[]' "$CONFIG_FILE")}"; do
        framework_profile_is_available "$framework_id" "$SOURCE_TYPE" "$PROTOCOL" && frameworks+=("$framework_id")
    done
    (( ${#frameworks} > 0 )) || fail "Keine installierte CLI ist mit $SOURCE_NAME ($PROTOCOL) kompatibel"
    local selected_framework="${LOCAL_DEV_FRAMEWORK:-}"
    if [[ -z "$selected_framework" ]]; then
        local default_framework="$ACTIVE_FRAMEWORK"
        [[ "${frameworks[(Ie)$default_framework]}" -gt 0 ]] || default_framework="$frameworks[1]"
        choose_start_item 'Welche CLI soll im Repository gestartet werden?' "$default_framework" "${frameworks[@]}" || return 1
        selected_framework="$CHOSEN_PROFILE"
    fi
    [[ "${frameworks[(Ie)$selected_framework]}" -gt 0 ]] || fail "CLI '$selected_framework' ist nicht installiert oder mit $SOURCE_NAME inkompatibel"
    ACTIVE_FRAMEWORK="$selected_framework"
    FRAMEWORK_ADAPTER="$(framework_value adapter)"
    FRAMEWORK_NAME="$(framework_value name)"
    FRAMEWORK_COMMAND="$(framework_value command)"
    WORKING_DIRECTORY="$(framework_value working_directory 2>/dev/null || printf '.')"
    ui_ok "Fuer diesen Start: $SOURCE_NAME → $MODEL → $FRAMEWORK_NAME"
}

# Offene VibeCode-Fenster, die die Erweiterung auto-open-tabs im Ordner windows gemeldet hat (<pid>.json, alle 10 s erneuert). Nur
# frische Meldungen lebender Prozesse zaehlen; ein beendetes VS Code laesst seine Datei hoechstens kurz zurueck.
WINDOWS_DIR="${VIBECODE_WINDOWS_DIR:-$HOME/.config/vibecode-workspace/windows}"
typeset -a WINDOW_PIDS WINDOW_LABELS WINDOW_FILES WINDOW_APPS WINDOW_MATCHES
OPEN_WINDOW_PID=""
OPEN_WINDOW_INDEX=0

list_open_windows() {
    WINDOW_PIDS=() WINDOW_LABELS=() WINDOW_FILES=() WINDOW_APPS=() WINDOW_MATCHES=()
    local directory="$1" file pid label workspace_file app match entry
    for file in "$WINDOWS_DIR"/<->.json(N); do
        entry="$("$JQ_BIN" -r --arg dir "$directory" '
            select((.pid | type) == "number" and (now * 1000 - .at) < 45000) |
            ((.folders // []) | map(split("/") | last) | join(", ")) as $folders |
            [(.pid | tostring), (if $folders == "" then (.name // "") else $folders end), (.workspaceFile // ""), (.app // ""),
             (if any((.folders // [])[]; . == $dir) then "1" else "0" end)] |
            map(gsub("[[:cntrl:]]"; " ")) | join("\u001f")' "$file" 2>/dev/null)" || continue
        [[ -n "$entry" ]] || continue
        IFS=$'\037' read -r pid label workspace_file app match <<< "$entry"
        [[ "$pid" == <-> ]] && kill -0 "$pid" 2>/dev/null || continue
        [[ -n "$label" ]] || label="Fenster $pid"
        WINDOW_PIDS+=("$pid") WINDOW_LABELS+=("$label") WINDOW_FILES+=("$workspace_file") WINDOW_APPS+=("$app") WINDOW_MATCHES+=("$match")
    done
}

# Wo die CLI laeuft: im Terminal-Fenster, in einem offenen VibeCode-Fenster oder in einem neuen VS-Code-Fenster des Repositories.
# LOCAL_DEV_OPEN_IN=vscode|terminal ueberspringt die Frage. Keine Frage in einem VS-Code-Terminal (dort laeuft man schon), ohne
# Dialog oder Basis-App und bei einem Start, dessen Antworten alle vorgegeben sind.
select_open_target() {
    OPEN_IN=terminal
    OPEN_WINDOW_PID=""
    [[ "${TERM_PROGRAM:-}" != vscode && -x "$WORKSPACE_LAUNCHER" ]] || return 0
    local requested="${LOCAL_DEV_OPEN_IN:-}"
    if [[ -z "$requested" ]]; then
        [[ -z "${LOCAL_DEV_PROVIDER:-}" || -z "${LOCAL_DEV_MODEL:-}" || -z "${LOCAL_DEV_FRAMEWORK:-}" || -z "${LOCAL_DEV_REPOSITORY_PATH:-}" ]] || return 0
        resolve_app_commands
        [[ -n "$OSASCRIPT_BIN" && -x "$OSASCRIPT_BIN" ]] || return 0
        local remembered_file="$STATE_DIR/open-in.txt" new_window="VS Code" index choice_label existing
        local -a choices
        list_open_windows "${SELECTED_WORKING_DIRECTORY:-$(resolve_working_directory)}"
        (( ${#WINDOW_PIDS} == 0 )) || new_window="Neues VS-Code-Fenster"
        local default="$new_window"
        for (( index = 1; index <= ${#WINDOW_PIDS}; index++ )); do
            choice_label="Fenster: $WINDOW_LABELS[$index]"
            for existing in "${choices[@]}"; do
                [[ "$existing" != "$choice_label" ]] || choice_label="$choice_label ($WINDOW_PIDS[$index])"
            done
            choices+=("$choice_label")
            if [[ "$default" == "$new_window" && "$WINDOW_MATCHES[$index]" == 1 ]]; then default="$choice_label"; fi
        done
        choices+=("$new_window" "Dieses Terminal")
        [[ -s "$remembered_file" && "$(<"$remembered_file")" == terminal ]] && default="Dieses Terminal"
        choose_start_item 'Wo soll Local Dev geoeffnet werden?' "$default" "${choices[@]}" || return 1
        requested=vscode
        if [[ "$CHOSEN_PROFILE" == "Dieses Terminal" ]]; then requested=terminal; fi
        for (( index = 1; index <= ${#WINDOW_PIDS}; index++ )); do
            if [[ "$CHOSEN_PROFILE" == "$choices[$index]" ]]; then OPEN_WINDOW_PID="$WINDOW_PIDS[$index]"; OPEN_WINDOW_INDEX="$index"; fi
        done
        mkdir -p "$STATE_DIR"
        printf '%s\n' "$requested" > "$remembered_file"
        chmod 600 "$remembered_file"
    fi
    if [[ "$requested" == vscode ]]; then OPEN_IN=vscode; fi
    if [[ -n "$OPEN_WINDOW_PID" ]]; then OPEN_IN=window; fi
    return 0
}

# Local Dev in ein offenes Fenster schicken: der Auftrag ist reine Daten (<pid>.request.json), das Terminal baut die Erweiterung
# selbst. Wer den Auftrag zuerst per rename verschiebt, gewinnt: das Fenster nach .taken, wir nach Ablauf der Wartezeit nach
# .cancelled. Gescheitert (Rueckgabe 1) heisst: es wurde nichts gestartet, der Aufrufer faellt auf ein neues Fenster zurueck.
open_in_window() {
    local directory="${SELECTED_WORKING_DIRECTORY:-$(resolve_working_directory)}"
    local pid="$OPEN_WINDOW_PID" label="$WINDOW_LABELS[$OPEN_WINDOW_INDEX]" id="$$-$RANDOM-$(date +%s)"
    local base="$WINDOWS_DIR/$pid" waited=0 outcome="" message=""
    local limit=$(( ${LOCAL_DEV_WINDOW_WAIT_SECONDS:-8} * 2 ))
    ui_step "Oeffne Local Dev im Fenster $label"
    rm -f "$base.result.json" "$base.taken.json" "$base.request.json.cancelled"
    "$JQ_BIN" -n --arg id "$id" --arg provider "$ACTIVE_SOURCE" --arg model "$MODEL" --arg framework "$ACTIVE_FRAMEWORK" \
        --arg repository "$directory" --arg script "$LOCAL_DEV_DIR/launcher.zsh" \
        '{id: $id, at: (now * 1000 | floor), provider: $provider, model: $model, framework: $framework, repository: $repository, script: $script}' \
        > "$base.request.json.tmp" 2>/dev/null && chmod 600 "$base.request.json.tmp" && mv "$base.request.json.tmp" "$base.request.json" || {
        rm -f "$base.request.json.tmp"
        ui_warn "Der Auftrag fuer das Fenster liess sich nicht schreiben"
        return 1
    }
    while (( waited < limit )); do
        if [[ -f "$base.result.json" ]]; then
            outcome="$("$JQ_BIN" -r --arg id "$id" 'select(.id == $id) | .outcome' "$base.result.json" 2>/dev/null)"
            message="$("$JQ_BIN" -r --arg id "$id" 'select(.id == $id) | .message // ""' "$base.result.json" 2>/dev/null)"
            [[ -z "$outcome" ]] || break
        fi
        sleep 0.5
        waited=$(( waited + 1 ))
    done
    if [[ "$outcome" == started || "$outcome" == running ]]; then
        # Das Fenster nach vorn holen: dieselbe Workspace-Datei in derselben App bringt das offene Fenster hoch.
        resolve_app_commands
        if [[ -n "$OPEN_BIN" && -x "$OPEN_BIN" && -n "$WINDOW_APPS[$OPEN_WINDOW_INDEX]" && -n "$WINDOW_FILES[$OPEN_WINDOW_INDEX]" ]]; then
            "$OPEN_BIN" -a "$WINDOW_APPS[$OPEN_WINDOW_INDEX]" "$WINDOW_FILES[$OPEN_WINDOW_INDEX]" >/dev/null 2>&1 || true
        fi
        log "Local Dev im offenen Fenster $pid ($label): $outcome"
        return 0
    fi
    if [[ -z "$outcome" ]]; then
        if mv "$base.request.json" "$base.request.json.cancelled" 2>/dev/null; then
            rm -f "$base.request.json.cancelled"
            ui_warn "Das Fenster $label hat nicht geantwortet (evtl. Fenster neu laden: Developer: Reload Window)"
            return 1
        fi
        # Angenommen, aber keine Antwort: das Fenster startet das Terminal vermutlich noch. Nicht ein zweites Mal starten.
        ui_warn "Das Fenster $label hat den Auftrag angenommen, aber nicht geantwortet; schau in das Fenster"
        log "Local Dev im offenen Fenster $pid ($label): angenommen, ohne Antwort"
        return 0
    fi
    ui_warn "Das Fenster $label konnte Local Dev nicht starten: ${message:-$outcome}"
    return 1
}

# Das Repository als VS-Code-Fenster oeffnen; das Terminal darin startet Local Dev mit genau dieser Auswahl.
# Nur Repositories, die die Basis-App kennt (--list-paths), sonst gibt es nichts zu oeffnen.
open_in_editor() {
    local directory="${SELECTED_WORKING_DIRECTORY:-$(resolve_working_directory)}"
    local project_name project_path canonical name=""
    while IFS=$'\t' read -r project_name project_path; do
        [[ -d "$project_path" ]] || continue
        canonical="$(cd "$project_path" 2>/dev/null && pwd -P)" || continue
        if [[ "$canonical" == "$directory" ]]; then name="$project_name"; break; fi
    done < <("$WORKSPACE_LAUNCHER" --list-paths 2>/dev/null)
    if [[ -z "$name" ]]; then
        ui_warn "${directory:t} ist in VibeCode kein bekanntes Projekt; starte im Terminal"
        return 1
    fi
    ui_step "Oeffne $name in VS Code (Local Dev startet im Terminal des Fensters)"
    "$WORKSPACE_LAUNCHER" --project "$name" --local-dev "$ACTIVE_SOURCE" "$MODEL" "$ACTIVE_FRAMEWORK" || {
        ui_warn "VS Code liess sich nicht oeffnen; starte im Terminal"
        return 1
    }
    log "Local Dev in VS Code geoeffnet: $name ($ACTIVE_SOURCE, $MODEL, $ACTIVE_FRAMEWORK)"
}

check_framework_compatibility() {
    profiles_are_compatible "$FRAMEWORK_ADAPTER" "$SOURCE_TYPE" "$PROTOCOL" && return 0
    if [[ "$FRAMEWORK_ADAPTER" == "codex" ]]; then
        fail "$FRAMEWORK_NAME braucht Ollama oder eine Responses-kompatible API; '$SOURCE_NAME' bietet $PROTOCOL. OpenCode funktioniert direkt damit."
    fi
    if [[ "$FRAMEWORK_ADAPTER" == "continue" ]]; then
        fail "$FRAMEWORK_NAME braucht eine OpenAI-Chat-kompatible API; '$SOURCE_NAME' bietet $PROTOCOL. OpenCode funktioniert direkt damit."
    fi
    fail "$FRAMEWORK_NAME erwartet eine Anthropic-kompatible API; '$SOURCE_NAME' bietet $PROTOCOL. Nutze dafuer einen passenden Gateway oder OpenCode."
}

launch_framework() {
    check_framework_compatibility
    local executable="$(resolve_executable "$FRAMEWORK_COMMAND" || true)"
    [[ -n "$executable" ]] || fail "Framework-Befehl nicht gefunden: $FRAMEWORK_COMMAND"

    local -a args
    args=()
    local configured_arg
    while IFS= read -r configured_arg; do
        args+=("$(expand_placeholders "$configured_arg")")
    done < <("$JQ_BIN" -r --arg profile "$ACTIVE_FRAMEWORK" '.frameworks[$profile].args[]?' "$CONFIG_FILE")
    local target_directory="$(resolve_working_directory)"
    cd "$target_directory" || fail "Arbeitsordner konnte nicht geoeffnet werden."
    ui_step "Uebergebe $SOURCE_NAME an $FRAMEWORK_NAME"
    log "Starte Framework '$ACTIVE_FRAMEWORK' mit '$ACTIVE_SOURCE'."

    case "$FRAMEWORK_ADAPTER" in
        opencode)
            local opencode_config="$(render_opencode_config)"
            # Projekt-Skills kommen über skills.paths, der globale Katalog vergrößert jeden Ollama-Prompt.
            [[ "$SOURCE_TYPE" == ollama ]] && export OPENCODE_DISABLE_EXTERNAL_SKILLS=1
            # Das Modell steckt in der Konfiguration ("model"); OpenCode 2.x kennt --model nur noch bei "run".
            # Der gemeinsame Hintergrunddienst behielte die Umgebung seines ersten Starts, also privater Server.
            [[ "$("$executable" --help 2>&1)" == *--standalone* ]] && args+=(--standalone)
            exec env \
                "OPENCODE_CONFIG_CONTENT=$opencode_config" \
                "LOCAL_AI_SOURCE=$ACTIVE_SOURCE" \
                "LOCAL_AI_PROVIDER=$PROVIDER" \
                "LOCAL_AI_MODEL=$MODEL" \
                "LOCAL_AI_BASE_URL=$BASE_URL" \
                "$executable" "${args[@]}"
            ;;
        codex)
            # Codex haengt die Tool-Schemas aller ChatGPT-Connectors (apps) an jede Anfrage: gemessen 1,3 MB, rund 325k Token,
            # der lokale Server hat meist 32k. Ohne Connectors bleiben ~90 KB. Dazu die echte Kontextgrenze, damit Codex rechtzeitig kompaktiert.
            local -a codex_limits=(-c features.apps=false)
            local codex_context="$(effective_model_limit context 2>/dev/null || true)"
            if [[ "$codex_context" == <-> ]]; then
                codex_limits+=(-c "model_context_window=$codex_context" -c "model_auto_compact_token_limit=$(( codex_context * 8 / 10 ))")
            fi
            if [[ "$SOURCE_TYPE" == "ollama" ]]; then
                exec env "OLLAMA_HOST=${HOST}:${PORT}" \
                    "$executable" "${args[@]}" --oss --local-provider ollama --model "$MODEL" "${codex_limits[@]}"
            fi
            local provider_id="local_${PROVIDER}"
            local quoted_name="$("$JQ_BIN" -Rn --arg value "$SOURCE_NAME" '$value')"
            local quoted_url="$("$JQ_BIN" -Rn --arg value "$BASE_URL" '$value')"
            exec "$executable" "${args[@]}" --model "$MODEL" "${codex_limits[@]}" \
                -c "model_provider=$provider_id" \
                -c "model_providers.${provider_id}.name=$quoted_name" \
                -c "model_providers.${provider_id}.base_url=$quoted_url" \
                -c "model_providers.${provider_id}.wire_api=\"responses\"" \
                -c "model_providers.${provider_id}.requires_openai_auth=false"
            ;;
        continue)
            mkdir -p "$STATE_DIR"
            local continue_config="$STATE_DIR/continue-config.yaml"
            render_continue_config > "$continue_config" || fail "Continue-Konfiguration konnte nicht erzeugt werden."
            exec env \
                "LOCAL_AI_SOURCE=$ACTIVE_SOURCE" \
                "LOCAL_AI_PROVIDER=$PROVIDER" \
                "LOCAL_AI_MODEL=$MODEL" \
                "LOCAL_AI_BASE_URL=$BASE_URL" \
                "$executable" "${args[@]}" --config "$continue_config"
            ;;
        claude)
            exec env \
                "ANTHROPIC_BASE_URL=$BASE_URL" \
                "ANTHROPIC_AUTH_TOKEN=not-needed" \
                "LOCAL_AI_SOURCE=$ACTIVE_SOURCE" \
                "LOCAL_AI_PROVIDER=$PROVIDER" \
                "LOCAL_AI_MODEL=$MODEL" \
                "LOCAL_AI_BASE_URL=$BASE_URL" \
                "$executable" "${args[@]}" --model "$MODEL"
            ;;
        generic)
            exec env \
                "OPENAI_BASE_URL=$BASE_URL" \
                "OPENAI_API_BASE=$BASE_URL" \
                "OPENAI_API_KEY=not-needed" \
                "LOCAL_AI_SOURCE=$ACTIVE_SOURCE" \
                "LOCAL_AI_PROVIDER=$PROVIDER" \
                "LOCAL_AI_MODEL=$MODEL" \
                "LOCAL_AI_BASE_URL=$BASE_URL" \
                "$executable" "${args[@]}"
            ;;
    esac
}

stop_source() {
    local state_file="$(pid_file)"
    local stopped_any=false

    if [[ -f "$state_file" ]]; then
        local source_pid="$(<"$state_file")"
        if [[ "$source_pid" == <-> ]] && kill -0 "$source_pid" 2>/dev/null; then
            ui_step "Stoppe $SOURCE_NAME (PID $source_pid)"
            kill "$source_pid" 2>/dev/null || true
            local attempt=0
            while kill -0 "$source_pid" 2>/dev/null && (( attempt < 20 )); do
                sleep 0.25
                (( attempt += 1 ))
            done
            if kill -0 "$source_pid" 2>/dev/null; then
                kill -9 "$source_pid" 2>/dev/null || true
            fi
            stopped_any=true
        fi
        rm -f "$state_file"
    fi

    if [[ "$SOURCE_TYPE" == "mlx" ]] && command -v lsof >/dev/null 2>&1; then
        local -a listener_pids
        listener_pids=("${(@f)$(lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null)}")
        if (( ${#listener_pids} > 0 )); then
            for lpid in "${listener_pids[@]}"; do
                [[ "$lpid" == <-> ]] || continue
                local listener_command="$(ps -p "$lpid" -o command= 2>/dev/null)"
                local configured_command="$(source_value server_command 2>/dev/null || true)"
                local expected_name="${$(expand_home "$configured_command"):t}"
                if [[ "$listener_command" == *mlx_lm.server* || "$listener_command" == *spark-mlx-server* || ( -n "$expected_name" && "$listener_command" == *"$expected_name"* ) ]]; then
                    ui_step "Stoppe $SOURCE_NAME (PID $lpid) auf Port $PORT"
                    kill "$lpid" 2>/dev/null || true
                    local attempt=0
                    while kill -0 "$lpid" 2>/dev/null && (( attempt < 20 )); do
                        sleep 0.25
                        (( attempt += 1 ))
                    done
                    if kill -0 "$lpid" 2>/dev/null; then
                        kill -9 "$lpid" 2>/dev/null || true
                    fi
                    stopped_any=true
                fi
            done
        fi
    fi

    if [[ "$stopped_any" == "true" ]]; then
        log "$SOURCE_NAME wurde gestoppt."
        ui_ok "$SOURCE_NAME wurde gestoppt"
    elif health_ok; then
        ui_warn "$SOURCE_NAME laeuft extern und wird deshalb nicht beendet"
    else
        ui_ok "$SOURCE_NAME ist bereits gestoppt"
    fi
    rm -f "$(active_session_file)"
}

show_status() {
    show_dashboard
    printf '%sCONFIG%s  %s\n' "$C_DIM" "$C_RESET" "$CONFIG_FILE"
    if source_ready; then
        ui_ok "API und konfiguriertes Modell sind bereit"
    elif health_ok; then
        ui_warn "API ist erreichbar, aber Modell oder Providerprozess passen nicht zur Konfiguration"
    else
        ui_warn "API ist nicht erreichbar"
    fi
}

check_configuration() {
    show_dashboard
    local warnings=0
    ui_ok "Konfiguration ist gueltig"

    if [[ -n "$HARDWARE_PROFILE" ]]; then
        local configured_memory="$(hardware_profile_value unified_memory_gb 2>/dev/null || true)"
        local actual_memory=""
        if command -v sysctl >/dev/null 2>&1; then
            local memory_bytes="$(sysctl -n hw.memsize 2>/dev/null || true)"
            if [[ "$memory_bytes" == <-> ]]; then
                actual_memory=$(( (memory_bytes + 536870912) / 1073741824 ))
            fi
        fi
        if [[ -n "$actual_memory" && "$configured_memory" != "$actual_memory" ]]; then
            ui_warn "Hardwareprofil '$HARDWARE_PROFILE' erwartet ${configured_memory} GB, erkannt wurden ${actual_memory} GB"
            (( warnings += 1 ))
        else
            ui_ok "Hardwareprofil $HARDWARE_NAME ist aktiv"
        fi
    fi

    if [[ "$SOURCE_TYPE" == "mlx" || "$SOURCE_TYPE" == "ollama" ]]; then
        local configured_command="$(source_value server_command 2>/dev/null || true)"
        if [[ -z "$(resolve_executable "$configured_command" 2>/dev/null || true)" ]]; then
            ui_warn "Provider-Befehl fehlt: $configured_command"
            (( warnings += 1 ))
        else
            ui_ok "Provider-Befehl gefunden"
        fi
    fi

    if [[ -z "$(resolve_executable "$FRAMEWORK_COMMAND" 2>/dev/null || true)" ]]; then
        ui_warn "Framework-Befehl fehlt: $FRAMEWORK_COMMAND"
        (( warnings += 1 ))
    else
        ui_ok "Framework-Befehl gefunden"
    fi

    if [[ "$REPOSITORY_SELECTION_ENABLED" == "true" ]]; then
        local valid_repositories=0
        local checked_name checked_path
        local -A checked_seen
        while IFS=$'\t' read -r checked_name checked_path; do
            [[ -n "$checked_name" && -d "$checked_path" ]] || continue
            [[ -z "${checked_seen[$checked_path]-}" ]] || continue
            checked_seen[$checked_path]=1
            (( valid_repositories += 1 ))
        done < <(repository_candidates)
        if (( valid_repositories > 0 )); then
            ui_ok "$valid_repositories Repositories fuer den Startdialog gefunden"
        else
            ui_warn "Keine Workspace-Repositories gefunden; der Framework-Arbeitsordner wird verwendet"
        fi
    fi

    check_framework_compatibility
    (( warnings == 0 ))
}

choose_profile() {
    local group="$1"
    local current="$2"
    local label="$3"
    local -a keys
    keys=("${(@f)$("$JQ_BIN" -r ".${group} | keys[]" "$CONFIG_FILE")}")

    printf '\n%s waehlen:\n' "$label"
    local index
    for index in {1..${#keys}}; do
        local marker=" "
        local profile_name="$("$JQ_BIN" -r --arg profile "$keys[$index]" ".${group}[\$profile].name" "$CONFIG_FILE")"
        [[ "$keys[$index]" == "$current" ]] && marker="•"
        printf '  %d) %s %s  %s[%s]%s\n' "$index" "$marker" "$profile_name" "$C_DIM" "$keys[$index]" "$C_RESET"
    done
    printf 'Auswahl [aktuell]: '
    local selection
    read -r selection
    if [[ -z "$selection" ]]; then
        CHOSEN_PROFILE="$current"
        return 0
    fi
    [[ "$selection" == <-> ]] || return 1
    (( selection >= 1 && selection <= ${#keys} )) || return 1
    CHOSEN_PROFILE="$keys[$selection]"
}

choose_memory_apps() {
    CHOSEN_MEMORY_SETTINGS=""
    if [[ "${LOCAL_DEV_CONFIGURE_APPS:-0}" != "1" ]]; then
        [[ -t 0 && "$APP_MANAGEMENT_ENABLED" != "0" ]] || return 0
    fi

    resolve_app_commands
    [[ -n "$OSASCRIPT_BIN" && -x "$OSASCRIPT_BIN" ]] || return 0

    local choices_json="$("$JQ_BIN" -c '
        reduce ((.memory_management.app_choices // []) + (.memory_management.close_apps_on_start // []))[] as $app
            ([]; if index($app) then . else . + [$app] end)
    ' "$CONFIG_FILE")"
    local selected_json="$("$JQ_BIN" -c '.memory_management.close_apps_on_start // []' "$CONFIG_FILE")"
    local enabled="$("$JQ_BIN" -r 'if .memory_management.enabled == null then true else .memory_management.enabled end' "$CONFIG_FILE")"
    [[ "$choices_json" != "[]" ]] || return 0

    local result
    result="$("$OSASCRIPT_BIN" -l JavaScript - "$choices_json" "$selected_json" "$enabled" <<'APPS_JXA'
function run(argv) {
    const app = Application.currentApplication();
    app.includeStandardAdditions = true;

    const choices = JSON.parse(argv[0]);
    const selected = JSON.parse(argv[1]);
    const enabled = argv[2] === "true";
    const none = "Keine Apps automatisch schließen";
    const items = [none].concat(choices);
    const defaults = enabled && selected.length > 0 ? selected : [none];
    const chosen = app.chooseFromList(items, {
        withTitle: "VibeCode Local AI Setup",
        withPrompt: "Welche Apps sollen beim Start geschlossen und beim Stoppen wieder geöffnet werden? Für mehrere Apps ⌘ gedrückt halten.",
        defaultItems: defaults,
        multipleSelectionsAllowed: true,
        okButtonName: "Speichern",
        cancelButtonName: "Unverändert"
    });

    if (chosen === false) return "";
    if (chosen.indexOf(none) !== -1) return JSON.stringify({ enabled: false, apps: [] });
    return JSON.stringify({ enabled: true, apps: chosen });
}
APPS_JXA
)" || return 0

    if [[ -n "$result" ]] && printf '%s' "$result" | "$JQ_BIN" -e '
        (.enabled | type == "boolean") and
        (.apps | type == "array") and
        all(.apps[]; type == "string" and length > 0)
    ' >/dev/null 2>&1; then
        CHOSEN_MEMORY_SETTINGS="$result"
    fi
}

setup_configuration() {
    show_dashboard
    choose_profile providers "$ACTIVE_SOURCE" Provider || fail "Ungueltige Providerauswahl."
    local selected_source="$CHOSEN_PROFILE"
    choose_profile frameworks "$ACTIVE_FRAMEWORK" Framework || fail "Ungueltige Framework-Auswahl."
    local selected_framework="$CHOSEN_PROFILE"
    local current_model="$MODEL"
    if [[ "$selected_source" != "$ACTIVE_SOURCE" ]]; then
        # Nie das Modell des bisherigen Anbieters vorschlagen: ohne default_model das erste geladene, sonst leer.
        current_model="$("$JQ_BIN" -r --arg profile "$selected_source" '.providers[$profile].default_model // empty' "$CONFIG_FILE")"
        [[ -n "$current_model" ]] || current_model="$(model_ids_for_provider "$selected_source" | head -n 1)"
    fi
    local selected_type="$("$JQ_BIN" -r --arg profile "$selected_source" '.providers[$profile].type' "$CONFIG_FILE")"
    local selected_protocol="$("$JQ_BIN" -r --arg profile "$selected_source" '.providers[$profile].protocol' "$CONFIG_FILE")"
    local selected_adapter="$("$JQ_BIN" -r --arg profile "$selected_framework" '.frameworks[$profile].adapter' "$CONFIG_FILE")"
    local selected_source_name="$("$JQ_BIN" -r --arg profile "$selected_source" '.providers[$profile].name' "$CONFIG_FILE")"
    local selected_framework_name="$("$JQ_BIN" -r --arg profile "$selected_framework" '.frameworks[$profile].name' "$CONFIG_FILE")"

    if ! profiles_are_compatible "$selected_adapter" "$selected_type" "$selected_protocol"; then
        fail "$selected_framework_name und $selected_source_name sind wegen des API-Protokolls '$selected_protocol' nicht direkt kompatibel."
    fi

    printf '\nModell-ID [%s]: ' "$current_model"
    local selected_model
    read -r selected_model
    selected_model="${selected_model:-$current_model}"
    [[ -n "$selected_model" ]] || fail "Modell-ID darf nicht leer sein."

    choose_memory_apps

    local temp_file="$(mktemp "${CONFIG_FILE}.XXXXXX")" || fail "Temporaere Datei konnte nicht angelegt werden."
    "$JQ_BIN" \
        --arg source "$selected_source" \
        --arg framework "$selected_framework" \
        --arg model "$selected_model" \
        --argjson memorySettings "${CHOSEN_MEMORY_SETTINGS:-null}" \
        '.provider = $source |
         .framework = $framework |
         .model = $model |
         .providers[$source].default_model = $model |
         if $memorySettings != null then
             .memory_management.enabled = $memorySettings.enabled |
             .memory_management.close_apps_on_start = $memorySettings.apps
         else . end' \
        "$CONFIG_FILE" > "$temp_file" || fail "Konfiguration konnte nicht gespeichert werden."
    mv "$temp_file" "$CONFIG_FILE"

    load_config
    printf '\n'
    ui_ok "Profil gespeichert"
    show_dashboard
    check_framework_compatibility
    printf 'Beim naechsten Doppelklick Repository waehlen; danach startet Provider → Modell → Framework.\n'
}

provider_is_active() {
    local state_file="$(pid_file)"
    if [[ -f "$state_file" ]]; then
        local source_pid="$(<"$state_file")"
        if [[ "$source_pid" == <-> ]] && kill -0 "$source_pid" 2>/dev/null; then
            return 0
        fi
    fi
    if [[ "$SOURCE_TYPE" == "mlx" ]] && command -v lsof >/dev/null 2>&1; then
        local -a listener_pids
        listener_pids=("${(@f)$(lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null)}")
        if (( ${#listener_pids} > 0 )); then
            for lpid in "${listener_pids[@]}"; do
                [[ "$lpid" == <-> ]] || continue
                local listener_command="$(ps -p "$lpid" -o command= 2>/dev/null)"
                local configured_command="$(source_value server_command 2>/dev/null || true)"
                local expected_name="${$(expand_home "$configured_command"):t}"
                if [[ "$listener_command" == *mlx_lm.server* || "$listener_command" == *spark-mlx-server* || ( -n "$expected_name" && "$listener_command" == *"$expected_name"* ) ]]; then
                    return 0
                fi
            done
        fi
    fi
    # Fuer den Ein/Aus-Schalter reicht ein schneller Health-Check. source_ready
    # wuerde eine echte Modell-Inferenz ausloesen und den Stopp unnoetig bremsen.
    health_ok && return 0
    return 1
}

show_help() {
    cat <<'EOF'
Verwendung: ./VibeCode\ Workspace.command local [Aktion]

Ohne Argument       Toggle: Wenn aus -> starten; wenn an -> stoppen & Speicher freigeben
--toggle             Explizit als Ein/Aus-Schalter ausfuehren
--start              Baum anzeigen, Repository, Hosting, Modell und CLI waehlen
--start-only         Aktiven Provider ohne Framework starten
--stop               Vom Starter gestarteten Provider stoppen
--status             Auswahl und Erreichbarkeit anzeigen
--running            Still: Exit 0 = Provider laeuft, Exit 10 = aus (fuer das Kontrollterminal)
--active-session     Laufende Local-Dev-Sitzung als Anbieter, Modell und CLI, sonst Exit 10
--capabilities       Baum: Provider, lokale Modelle und installierte/kompatible CLIs
--options            Startbare Kombinationen Anbieter/Modell/CLI, eine Zeile mit Tabs je Kombination (für das VibeCode-Fenster)
--options-all        Wie --options, aber alle konfigurierten passenden Kombinationen, auch nicht installierte
--current            Gespeicherte Vorauswahl: Anbieter, Modell, CLI (Tabs)
--set-default ANBIETER MODELL CLI
                     Vorauswahl speichern (wie --setup, ohne Rückfragen)
--memory-plan        KV-Cache-Schaetzung und effektives Kontextlimit anzeigen
--tune-memory [Spielraum-GiB] [Reserve-GiB] [gruen]
                     Beobachteten RAM-Spielraum in das Hardwareprofil uebernehmen
--check              Installation und Kompatibilitaet pruefen
--setup              Provider, Modell, Framework und Apps konfigurieren
--config-path        Pfad der lokalen Konfiguration ausgeben
--render-opencode-config
                     Generierte OpenCode-Konfiguration ausgeben
--render-continue-config
                     Generierte Continue-Konfiguration ausgeben
--help               Diese Hilfe anzeigen
EOF
}

main() {
    init_ui
    local action="${1:-}"
    # Die Übersicht liest nur. Sie soll weder eine Konfiguration anlegen noch einen externen Dienst übernehmen.
    if [[ "$action" == "--active-session" ]]; then
        [[ -s "$(active_session_file)" ]] || return 10
        find_jq
        restore_active_session && provider_is_active || return 10
        show_current
        return
    fi
    load_config

    if [[ -z "$action" || "$action" == "--toggle" || "$action" == "--stop" || "$action" == "--status" || "$action" == "--running" ]]; then
        local configured_provider="$ACTIVE_SOURCE" configured_model="$MODEL" configured_framework="$ACTIVE_FRAMEWORK"
        if restore_active_session; then
            if ! provider_is_active; then
                rm -f "$(active_session_file)"
                activate_provider_profile "$configured_provider" "$configured_model"
                ACTIVE_FRAMEWORK="$configured_framework"
                FRAMEWORK_ADAPTER="$(framework_value adapter)"
                FRAMEWORK_NAME="$(framework_value name)"
                FRAMEWORK_COMMAND="$(framework_value command)"
            fi
        fi
    fi

    if [[ -z "$action" || "$action" == "--toggle" ]]; then
        if provider_is_active; then
            action="--toggle-stop"
        else
            action="start"
        fi
    fi

    case "$action" in
        --toggle-stop)
            show_dashboard
            ui_step "Local AI laeuft bereits – Toggle: Beende Server und gebe Speicher frei"
            stop_source
            restore_suspended_apps
            if command -v osascript >/dev/null 2>&1; then
                osascript -e "display notification \"$SOURCE_NAME ($MODEL) beendet. Arbeitsspeicher freigegeben.\" with title \"Local Dev gestoppt\"" 2>/dev/null || true
            fi
            ;;
        start|--start)
            show_capability_tree
            if ! select_repository; then
                ui_warn "Start abgebrochen; es wurde nichts gestartet"
                return 0
            fi
            if ! select_start_profiles || ! select_open_target; then
                ui_warn "Start abgebrochen; es wurde nichts gestartet"
                return 0
            fi
            if [[ "$OPEN_IN" != terminal ]]; then
                check_framework_compatibility
                if [[ "$OPEN_IN" == window ]] && open_in_window; then return 0; fi
                if open_in_editor; then return 0; fi
            fi
            show_dashboard
            check_framework_compatibility
            show_capacity_plan
            START_IN_PROGRESS=true
            trap 'if [[ "$START_IN_PROGRESS" == "true" ]]; then START_IN_PROGRESS=false; restore_suspended_apps; fi; exit 130' INT TERM
            OFFER_FREE_MEMORY=true
            suspend_configured_apps
            start_source
            START_IN_PROGRESS=false
            trap - INT TERM
            record_active_session
            launch_framework
            ;;
        --start-only)
            show_dashboard
            START_IN_PROGRESS=true
            trap 'if [[ "$START_IN_PROGRESS" == "true" ]]; then START_IN_PROGRESS=false; restore_suspended_apps; fi; exit 130' INT TERM
            suspend_configured_apps
            start_source
            START_IN_PROGRESS=false
            trap - INT TERM
            record_active_session
            ;;
        --stop)
            show_dashboard
            stop_source
            restore_suspended_apps
            ;;
        --status)
            show_status
            ;;
        --running)
            provider_is_active && return 0
            return 10
            ;;
        --capabilities)
            show_capability_tree
            ;;
        --options)
            list_options
            ;;
        --options-all)
            list_options all
            ;;
        --current)
            show_current
            ;;
        --set-default)
            set_default "${2:-}" "${3:-}" "${4:-}"
            ;;
        --memory-plan)
            show_capacity_plan
            ;;
        --tune-memory)
            tune_memory_budget "${2:-}" "${3:-}" "${4:-}"
            ;;
        --check)
            check_configuration
            ;;
        --setup)
            setup_configuration
            ;;
        --config-path)
            printf '%s\n' "$CONFIG_FILE"
            ;;
        --render-opencode-config)
            render_opencode_config
            ;;
        --render-continue-config)
            render_continue_config
            ;;
        --help|-h)
            show_help
            ;;
        *)
            show_help
            fail "Unbekannte Aktion: $action"
            ;;
    esac
}

main "$@"
