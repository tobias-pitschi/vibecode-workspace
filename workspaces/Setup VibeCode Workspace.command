#!/bin/zsh
#
# ╔══════════════════════════════════════════════════════════════╗
# ║                                                              ║
# ║          V I B E C O D E   W O R K S P A C E                 ║
# ║                         S E T U P                              ║
# ║                                                              ║
# ║            Repository-Ordner und Terminals einrichten          ║
# ║                                                              ║
# ╚══════════════════════════════════════════════════════════════╝
#
set -euo pipefail

# .command-Dateien können von Finder mit eingeschränktem PATH gestartet werden.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

CONFIG_DIR="$HOME/.config/vibecode-workspace"
PROJECTS_FILE="$CONFIG_DIR/projects.tsv"
TERMINALS_FILE="$CONFIG_DIR/terminals.json"
SCRIPT_DIR="${0:A:h}"

# Gemeinsamer Abschluss: Erfolg schließt das eigene fertige Terminal-Fenster, Fehler bleiben sichtbar.
VIBECODE_TERMINAL_HELPER="${0:A:h}/../core/terminal_session.py"
if [[ -f "$VIBECODE_TERMINAL_HELPER" && "${TERM_PROGRAM:-}" == "Apple_Terminal" && -t 0 \
      && "${VIBECODE_TERMINAL_SESSION_TTY:-}" != "$(tty)" ]]; then
  exec python3 "$VIBECODE_TERMINAL_HELPER" /bin/zsh "${0:A}" "$@"
fi

TMP_PROJECTS="$(mktemp)"
TMP_CHOSEN_PATHS="$(mktemp)"
TMP_TERMINAL_CONFIG="$(mktemp)"
TMP_SETUP_PROJECTS="$(mktemp)"
TMP_REMOTE_PROJECTS="$(mktemp)"

finish_setup() {
  local exit_code=$?
  trap - EXIT

  /bin/rm -f "$TMP_PROJECTS" "$TMP_CHOSEN_PATHS" "$TMP_TERMINAL_CONFIG" "$TMP_SETUP_PROJECTS" "$TMP_REMOTE_PROJECTS"

  if (( exit_code != 0 )); then
    /usr/bin/osascript - "$exit_code" <<'ERROR_APPLESCRIPT' >/dev/null 2>&1 || true
on run argv
    set errorCode to item 1 of argv
    display alert "VibeCode Workspace Setup fehlgeschlagen" message "Fehlercode: " & errorCode & return & return & "Das Terminal bleibt geöffnet. Dort stehen die technischen Details." as critical
end run
ERROR_APPLESCRIPT
  fi

  return "$exit_code"
}

trap finish_setup EXIT

mkdir -p "$CONFIG_DIR"

existing_count=0
if [[ -f "$PROJECTS_FILE" ]]; then
  while IFS=$'\t' read -r existing_name existing_path; do
    [[ -n "$existing_name" ]] || continue
    [[ -d "$existing_path" || "$existing_path" == vscode-remote://ssh-remote+*/* ]] || continue
    (( existing_count += 1 ))
  done < "$PROJECTS_FILE"
fi

if [[ "${1:-}" == "--check" ]]; then
  printf 'OK: VibeCode Workspace Setup ist startbereit.\n'
  printf 'Konfigurationsdatei: %s\n' "$PROJECTS_FILE"
  printf 'Terminal-Konfiguration: %s\n' "$TERMINALS_FILE"
  printf 'Gültige gespeicherte Ordner: %s\n' "$existing_count"
  exit 0
fi

SETUP_NONINTERACTIVE=false
REMOTE_PROJECT_NAME=""

if [[ "${1:-}" == "--remote" ]]; then
  "$SCRIPT_DIR/workspace" remote menu
  exit 0
elif [[ "${1:-}" == "--terminals" ]]; then
  setup_mode="Terminals ändern"
elif [[ "${1:-}" == "--connect-remote" ]]; then
  setup_mode="Remote-Verbindung einrichten"
elif [[ "${1:-}" == "--add-remote-host" ]]; then
  setup_mode="Remote-Host hinzufügen"
  shift
  if (( $# > 0 )); then
    remote_entry="$(osascript -l JavaScript "$SCRIPT_DIR/remote-project.js" --host "$@")"
    SETUP_NONINTERACTIVE=true
  fi
elif [[ "${1:-}" == "--add-remote" ]]; then
  setup_mode="Remote-Repository hinzufügen"
  shift
  if (( $# > 0 )); then
    remote_entry="$(osascript -l JavaScript "$SCRIPT_DIR/remote-project.js" "$@")"
    SETUP_NONINTERACTIVE=true
  fi
elif [[ "${1:-}" == "--add" || "${1:-}" == "--replace" ]]; then
  if [[ "$1" == "--add" ]]; then
    setup_mode="Hinzufügen"
  else
    setup_mode="Ersetzen"
  fi
  shift
  (( $# > 0 )) || {
    printf 'Mindestens einen Ordnerpfad angeben.\n' >&2
    exit 1
  }
  printf '%s\n' "$@" > "$TMP_CHOSEN_PATHS"
  SETUP_NONINTERACTIVE=true
else
  if ! setup_mode="$(osascript - "$existing_count" <<'MODE_APPLESCRIPT'
on run argv
    set existingCount to item 1 of argv
    set dialogText to "Aktuell sind " & existingCount & " Projekte eingerichtet." & return & return & "Lokale Ordner oder Remote-Repositories hinzufügen, die Liste ersetzen oder Terminals und Browser-Tabs ändern?"
    set chosenMode to choose from list {"Hinzufügen", "Remote-Verbindung einrichten", "Remote-Host hinzufügen", "Remote-Repository hinzufügen", "Ersetzen", "Terminals ändern", "Wachhalten"} with title "VibeCode Workspace Setup" with prompt dialogText default items {"Hinzufügen"}
    if chosenMode is false then return ""
    return item 1 of chosenMode
end run
MODE_APPLESCRIPT
)"; then
    exit 0
  fi

fi

if [[ "$setup_mode" == "Wachhalten" ]]; then
  "$SCRIPT_DIR/workspace" remote menu
  exit 0
fi

[[ -n "$setup_mode" ]] || {
  exit 0
}

if [[ "$setup_mode" == "Remote-Verbindung einrichten" ]]; then
  if python3 "$SCRIPT_DIR/ssh-setup.py" "$CONFIG_DIR"; then
    osascript -e 'display notification "SSH-Zugang und Repository-Suche sind eingerichtet. Jetzt die VibeCode-App öffnen." with title "Remote-Verbindung bereit"'
  else
    setup_exit_code=$?
    [[ "$setup_exit_code" == "130" ]] || exit "$setup_exit_code"
  fi
  exit 0
fi

if [[ "$setup_mode" == "Remote-Host hinzufügen" ]]; then
  if [[ "$SETUP_NONINTERACTIVE" == "false" ]]; then
    remote_entry="$(osascript -l JavaScript "$SCRIPT_DIR/remote-project.js" --host)"
  fi
  [[ -n "$remote_entry" ]] || { exit 0; }
  remote_host="${remote_entry%%$'\t'*}"
  remote_root="${remote_entry#*$'\t'}"
  python3 "$SCRIPT_DIR/remote-hosts.py" add "$CONFIG_DIR" "$remote_host" "$remote_root"
  printf 'Remote-Host %s gespeichert. Suche nach Repositories; SSH-Rückfragen erscheinen hier im Terminal.\n' "$remote_host"
  python3 "$SCRIPT_DIR/remote-hosts.py" discover "$CONFIG_DIR" --interactive > "$TMP_REMOTE_PROJECTS"
  remote_count=0
  while IFS= read -r remote_project; do
    [[ -n "$remote_project" ]] || continue
    (( remote_count += 1 ))
  done < "$TMP_REMOTE_PROJECTS"
  printf '%s Remote-Repositories verfügbar. Beim Workspace-Start erscheinen sie zur Auswahl. Agenten und Browser-Tabs lassen sich über „Terminals ändern“ anpassen.\n' "$remote_count"
  if [[ "$SETUP_NONINTERACTIVE" == "false" ]]; then
    osascript - "$remote_count" <<'HOST_APPLESCRIPT'
on run argv
    display notification (item 1 of argv) & " Remote-Repositories verfügbar. Jetzt die VibeCode-App öffnen und Projekte auswählen." with title "Remote-Host gespeichert"
end run
HOST_APPLESCRIPT
  fi
  exit 0
fi

if [[ "$setup_mode" == "Remote-Repository hinzufügen" ]]; then
  if [[ "$SETUP_NONINTERACTIVE" == "false" ]]; then
    remote_entry="$(osascript -l JavaScript "$SCRIPT_DIR/remote-project.js")"
  fi
  [[ -n "$remote_entry" ]] || { exit 0; }
  REMOTE_PROJECT_NAME="${remote_entry%%$'\t'*}"
  printf '%s\n' "${remote_entry#*$'\t'}" > "$TMP_CHOSEN_PATHS"
elif [[ "$SETUP_NONINTERACTIVE" == "false" && "$setup_mode" != "Terminals ändern" ]]; then
  if ! osascript <<'FOLDER_APPLESCRIPT' > "$TMP_CHOSEN_PATHS"
set chosenFolders to choose folder with prompt "Wähle die Repository-Ordner aus. Für mehrere einzelne Ordner beim Anklicken ⌘ gedrückt halten." with multiple selections allowed
set oldDelims to AppleScript's text item delimiters
set AppleScript's text item delimiters to linefeed
set outputPaths to {}
repeat with chosenFolder in chosenFolders
    set end of outputPaths to POSIX path of chosenFolder
end repeat
set outputText to outputPaths as text
set AppleScript's text item delimiters to oldDelims
return outputText
FOLDER_APPLESCRIPT
  then
    exit 0
  fi
fi

[[ "$setup_mode" == "Terminals ändern" || -s "$TMP_CHOSEN_PATHS" ]] || {
  exit 0
}

typeset -A SEEN_PROJECT_PATHS
typeset -A SEEN_PROJECT_NAMES
PROJECT_LIST_FILE="$TMP_PROJECTS"

add_project() {
  local project_name="$1"
  local input_path="$2"
  local real_path base_name suffix

  if [[ "$input_path" == vscode-remote://ssh-remote+*/* ]]; then
    real_path="$input_path"
  else
    [[ -d "$input_path" ]] || return 0
    real_path="$(cd "$input_path" 2>/dev/null && pwd -P)" || return 0
  fi
  [[ -n "${SEEN_PROJECT_PATHS[$real_path]-}" ]] && return 0

  base_name="$project_name"
  suffix=2
  while [[ -n "${SEEN_PROJECT_NAMES[$project_name]-}" ]]; do
    project_name="$base_name ($suffix)"
    (( suffix += 1 ))
  done

  SEEN_PROJECT_PATHS[$real_path]=1
  SEEN_PROJECT_NAMES[$project_name]=1
  printf '%s\t%s\n' "$project_name" "$real_path" >> "$PROJECT_LIST_FILE"
}

if [[ "$setup_mode" != "Ersetzen" && -f "$PROJECTS_FILE" ]]; then
  while IFS=$'\t' read -r existing_name existing_path; do
    [[ -n "$existing_name" && -n "$existing_path" ]] || continue
    add_project "$existing_name" "$existing_path"
  done < "$PROJECTS_FILE"
fi

while IFS= read -r chosen_path; do
  [[ -n "$chosen_path" ]] || continue
  [[ "$chosen_path" == vscode-remote://* ]] || chosen_path="${chosen_path%/}"
  chosen_name="${chosen_path:t}"
  [[ -z "$REMOTE_PROJECT_NAME" ]] || chosen_name="$REMOTE_PROJECT_NAME"
  add_project "$chosen_name" "$chosen_path"
done < "$TMP_CHOSEN_PATHS"

/bin/cp "$TMP_PROJECTS" "$TMP_SETUP_PROJECTS"
if [[ "$SETUP_NONINTERACTIVE" == "false" && -f "$CONFIG_DIR/remote-hosts.json" && -f "$SCRIPT_DIR/remote-hosts.py" ]]; then
  # Entdeckte Projekte nur dem Terminal-Wizard geben. Sie bleiben dynamisch und
  # werden nicht als feste, später veraltete Einträge in projects.tsv gespeichert.
  PROJECT_LIST_FILE="$TMP_SETUP_PROJECTS"
  if python3 "$SCRIPT_DIR/remote-hosts.py" discover "$CONFIG_DIR" > "$TMP_REMOTE_PROJECTS"; then
    while IFS=$'\t' read -r remote_name remote_path; do
      [[ -n "$remote_name" && -n "$remote_path" ]] || continue
      add_project "$remote_name" "$remote_path"
    done < "$TMP_REMOTE_PROJECTS"
  else
    print -u2 'Remote-Konfiguration konnte nicht geladen werden. Die Projekt- und Terminal-Einstellungen wurden nicht verändert.'
    exit 1
  fi
fi

[[ -s "$TMP_SETUP_PROJECTS" ]] || {
  printf 'Keine verfügbaren Projekte gefunden. Remote-Host und Suchordner prüfen oder lokale Ordner hinzufügen.\n' >&2
  exit 1
}

configured_count="${#SEEN_PROJECT_PATHS}"

if [[ "$SETUP_NONINTERACTIVE" == "false" ]]; then
  # Erst nach allen Dialogen speichern. Abbrechen lässt die alte Einrichtung stehen.
  setup_result="$(osascript -l JavaScript "$SCRIPT_DIR/terminal-setup.js" \
    "$TMP_SETUP_PROJECTS" "$TERMINALS_FILE" "$TMP_TERMINAL_CONFIG")"
  if [[ "$setup_result" == "cancelled" ]]; then
    exit 0
  fi
  [[ "$setup_result" == "saved" && -s "$TMP_TERMINAL_CONFIG" ]] || exit 1
  /bin/mv "$TMP_TERMINAL_CONFIG" "$TERMINALS_FILE"
fi

/bin/mv "$TMP_PROJECTS" "$PROJECTS_FILE"

if [[ "$SETUP_NONINTERACTIVE" == "false" ]]; then
  osascript - "$configured_count" <<'SUCCESS_APPLESCRIPT'
on run argv
    set configuredCount to item 1 of argv
    display notification configuredCount & " Ordner und ihre Terminals sind jetzt eingerichtet." with title "VibeCode Workspace Setup abgeschlossen"
end run
SUCCESS_APPLESCRIPT
fi

printf 'Setup abgeschlossen: %s Ordner eingerichtet.\n' "$configured_count"
