#!/bin/zsh
#
# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║                                                                              ║
# ║   ██╗   ██╗██╗██████╗ ███████╗    ██╗    ██╗ ██████╗ ██████╗ ██╗  ██╗      ║
# ║   ██║   ██║██║██╔══██╗██╔════╝    ██║    ██║██╔═══██╗██╔══██╗██║ ██╔╝      ║
# ║   ██║   ██║██║██████╔╝█████╗      ██║ █╗ ██║██║   ██║██████╔╝█████╔╝       ║
# ║   ╚██╗ ██╔╝██║██╔══██╗██╔══╝      ██║███╗██║██║   ██║██╔══██╗██╔═██╗       ║
# ║    ╚████╔╝ ██║██████╔╝███████╗    ╚███╔███╔╝╚██████╔╝██║  ██║██║  ██╗      ║
# ║     ╚═══╝  ╚═╝╚═════╝ ╚══════╝     ╚══╝╚══╝  ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝      ║
# ║                                                                              ║
# ║                    ┌─────────────────────────────┐                           ║
# ║                    │  ◉  ◉  ◉    VIBE WORKSPACE │                           ║
# ║                    ├─────────────────────────────┤                           ║
# ║                    │                             │                           ║
# ║                    │   ~/project-a    git:main   │                           ║
# ║                    │      ├─ >_ terminal         │                           ║
# ║                    │      ├─ >_ claude           │                           ║
# ║                    │      └─ ⎇  git              │                           ║
# ║                    │                             │                           ║
# ║                    │   ~/project-b    git:dev    │                           ║
# ║                    │      ├─ >_ terminal         │                           ║
# ║                    │      ├─ >_ codex            │                           ║
# ║                    │      └─ ⎇  git              │                           ║
# ║                    │                             │                           ║
# ║                    └─────────────────────────────┘                           ║
# ║                                                                              ║
# ║                 MULTI-REPO  •  TERMINALS  •  GIT  •  AI                     ║
# ║                                                                              ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
#
# V I B E   W O R K S P A C E
# ───────────────────────────
#
# Select repositories. Launch workspace. Start building.
#
# [✓] Multi-Repository Workspace       [✓] Git Source Control
# [✓] Project Terminal Groups          [✓] Claude / Codex
# [✓] Automatic Workspace Setup        [✓] One-Click Launch
#
#
#                                  /\
#                                 /  \
#                                /____\
#                               |      |
#                               |  >_  |
#                               |      |
#                               |      |
#                              /|      |\
#                             /_|______|_\
#                                /||\
#                               /_||_\
#                                ****
#                               ******
#                                ****
#                                 **
#
#                            L A U N C H
#
# ===============================================================================
#
set -euo pipefail

# Finder/Terminal können .command-Dateien mit einem stark eingeschränkten PATH
# starten. Die macOS-Systemprogramme und übliche Homebrew-Installationen müssen
# deshalb ausdrücklich verfügbar gemacht werden.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

# ${0:A} erzeugt einen absoluten Pfad und löst auch einen Schreibtisch-Alias auf.
SCRIPT_FILE="${0:A}"
SCRIPT_DIR="${SCRIPT_FILE:h}"

# Gemeinsamer Abschluss: Erfolg schließt das eigene fertige Terminal-Fenster, Fehler bleiben sichtbar.
VIBECODE_TERMINAL_HELPER="${0:A:h}/../core/terminal_session.py"
if [[ -f "$VIBECODE_TERMINAL_HELPER" && "${TERM_PROGRAM:-}" == "Apple_Terminal" && -t 0 \
      && "${VIBECODE_TERMINAL_SESSION_TTY:-}" != "$(tty)" ]]; then
  exec python3 "$VIBECODE_TERMINAL_HELPER" /bin/zsh "${0:A}" "$@"
fi

if [[ "${1:-}" == "remote" ]]; then
  exec "$SCRIPT_DIR/workspace" "$@"
fi

# Projekte ohne Auswahldialog öffnen: --project NAME (mehrfach möglich). So starten
# gespeicherte Workspaces und ihre Schreibtisch-Shortcuts direkt.
# --local-dev ANBIETER MODELL CLI startet zusätzlich Local Dev (lokaler Modellserver mit Agent) als Terminal im
# ersten lokalen Repository der Auswahl. Ein Workspace speichert diese drei Werte.
# --share meldet die Fenster dieses Starts im Kontrollterminal als "freigegeben" (andere eigene Macs sehen sie dann beim Quick-Öffnen);
# --workspace NAME ist der Name, unter dem sie dort erscheinen (nur Anzeige, leer = die Repository-Namen).
PRESELECTED_PROJECTS=()
LOCAL_DEV_REQUEST=()
SHARE_REQUEST=false
SHARE_NAME=""
while [[ "${1:-}" == "--project" || "${1:-}" == "--local-dev" || "${1:-}" == "--share" || "${1:-}" == "--workspace" ]]; do
  if [[ "$1" == "--project" ]]; then
    [[ -n "${2:-}" ]] || { print -u2 'Fehler: --project braucht einen Projektnamen.'; exit 2; }
    PRESELECTED_PROJECTS+=("$2")
    shift 2
  elif [[ "$1" == "--share" ]]; then
    SHARE_REQUEST=true
    shift
  elif [[ "$1" == "--workspace" ]]; then
    [[ -n "${2:-}" ]] || { print -u2 'Fehler: --workspace braucht einen Namen.'; exit 2; }
    SHARE_NAME="$2"
    shift 2
  else
    [[ -n "${2:-}" && -n "${3:-}" && -n "${4:-}" ]] || { print -u2 'Fehler: --local-dev braucht Anbieter, Modell und CLI.'; exit 2; }
    LOCAL_DEV_REQUEST=("$2" "$3" "$4")
    shift 4
  fi
done

# ============================================================
# VIBE WORKSPACE LAUNCHER
# macOS + Visual Studio Code
#
# 1) Optional Repos unten im CONFIG-Bereich eintragen.
# 2) Im Setup pro Repo Anzahl und Inhalt der integrierten Terminals festlegen.
# 3) Repos können bequem im Setup per Finder ausgewählt werden.
# 4) Datei doppelklicken -> Projekte auswählen -> VS Code öffnet alles.
# ============================================================

# ---------------------------- CONFIG ----------------------------
# Format pro Repo:
#   "Anzeigename|/absoluter/pfad/zum/repo"
#
# $HOME darf verwendet werden. Leer lassen = portable Ersteinrichtung per Finder.
PROJECTS=()
# Beispiele:
# PROJECTS=(
#   "Mein Projekt|$HOME/Documents/GitHub/mein-projekt"
#   "Zweites Projekt|$HOME/Projects/zweites-projekt"
# )

# Optionale Terminals/Tasks.
# Format:
#   "Projektname|Terminalname|Befehl|relatives Arbeitsverzeichnis"
#
# Das letzte Feld darf leer sein; dann wird im Repo-Root gestartet.
# Diese Tasks werden beim Öffnen des Workspace automatisch gestartet.
TERMINALS=()
# Beispiele:
# TERMINALS=(
#   "Mein Projekt|Shell|exec zsh -l|"
#   "Mein Projekt|Frontend|npm run dev|frontend"
# )

# Diese Standard-Terminals gelten für Projekte ohne eigene Setup-Auswahl;
# bei USE_PROJECT_TERMINALS=false gelten sie für jedes Projekt.
# Falls Claude Code oder Codex fehlen, bleibt eine Shell mit
# Installationshinweis geöffnet, statt dass der Task sofort verschwindet.
# Claude Code startet ohne Bestätigungsabfragen; beide Codex-Profile mit vollem Zugriff.
AUTO_TERMINALS=(
  "Frontend|npm run dev|frontend"
  "Storybook|npm run storybook -- --no-open|frontend"
  "Claude|if command -v claude >/dev/null 2>&1; then exec claude --dangerously-skip-permissions; else echo 'Claude Code ist nicht installiert.'; exec zsh -l; fi|"
  'Codex 1|if command -v codex >/dev/null 2>&1; then CODEX_HOME="$HOME/.codex" exec codex --dangerously-bypass-approvals-and-sandbox; else echo "Codex ist nicht installiert."; exec zsh -l; fi|'
  'Codex 2|if command -v codex >/dev/null 2>&1; then CODEX_HOME="$HOME/.codex-account2" exec codex --dangerously-bypass-approvals-and-sandbox; else echo "Codex 2 ist nicht installiert."; exec zsh -l; fi|'
)

# Bevorzugter VS-Code-Befehl. Wenn er nicht im PATH liegt, wird die
# installierte VS-Code-App automatisch verwendet.
EDITOR_CMD="code"

# Workspace-Datei wird hier abgelegt:
WORKSPACE_DIR="$HOME/.vibe-workspaces"
WORKSPACE_NAME="Vibe-Session.code-workspace"

# Auf einem neuen Mac gewählte Repositories werden benutzerspezifisch hier
# gespeichert. Dadurch enthält der Starter keine fremden absoluten Pfade.
CONFIG_DIR="$HOME/.config/vibecode-workspace"
SAVED_PROJECTS="$CONFIG_DIR/projects.tsv"
LAST_SELECTION="$CONFIG_DIR/last-selection.txt"

# true = definierte Terminals automatisch beim Öffnen starten.
# false = Tasks werden angelegt, aber nicht automatisch gestartet.
AUTO_START_TERMINALS=true

# true = projektspezifische Terminal-Auswahl aus dem Setup verwenden.
# false = für jedes Projekt die globalen AUTO_TERMINALS verwenden; URLs bleiben aktiv.
USE_PROJECT_TERMINALS=true

# true = das Kontrollterminal für Wachhalten automatisch im
# integrierten Terminal des geöffneten VS-Code-Workspaces starten.
OPEN_CONTROL_TERMINAL=true

# ---------------------------------------------------------------

# Persönliche Konfiguration neben dem Starter laden. Diese Datei ist absichtlich
# nicht Teil von Git; eine Vorlage liegt als config.example.zsh im Repository.
LOCAL_CONFIG="$SCRIPT_DIR/config.local.zsh"
if [[ -f "$LOCAL_CONFIG" ]]; then
  source "$LOCAL_CONFIG"
fi

if [[ "${1:-}" == "--remote-workspace" ]]; then
  AUTO_START_TERMINALS="${VIBE_REMOTE_TERMINALS:-false}"
  OPEN_CONTROL_TERMINAL=false
fi

mkdir -p "$WORKSPACE_DIR"

# Editor finden, auch wenn der VS-Code-CLI-Befehl nicht im PATH installiert ist.
if ! command -v "$EDITOR_CMD" >/dev/null 2>&1; then
  if [[ -x "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code" ]]; then
    EDITOR_CMD="/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"
  elif [[ -x "$HOME/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code" ]]; then
    EDITOR_CMD="$HOME/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"
  elif [[ -x "/Applications/Cursor.app/Contents/Resources/app/bin/cursor" ]]; then
    EDITOR_CMD="/Applications/Cursor.app/Contents/Resources/app/bin/cursor"
  else
    osascript -e 'display alert "Code-Editor nicht gefunden" message "Bitte Visual Studio Code oder Cursor installieren. Alternativ EDITOR_CMD im Launcher anpassen." as critical'
    exit 1
  fi
fi

# Das App-Bundle zum gefundenen CLI-Befehl ermitteln. Ein Start über "open -a"
# geht durch LaunchServices; ein direkter Aufruf des CLI startet das Bundle-
# Binary daran vorbei und legt dabei jedes Mal ein weiteres Dock-Symbol an.
EDITOR_BINARY="${${$(command -v "$EDITOR_CMD" 2>/dev/null):-$EDITOR_CMD}:A}"
EDITOR_APP="${EDITOR_BINARY%%.app/*}.app"
[[ -d "$EDITOR_APP" ]] || EDITOR_APP=""

# Temporäre Dateien vorbereiten.
TMP_NAMES="$(mktemp)"
TMP_SELECTED="$(mktemp)"
TMP_CONFIG="$(mktemp)"
TMP_TERMINALS="$(mktemp)"
TMP_DEFAULTS="$(mktemp)"
TMP_WORKSPACES="$(mktemp)"
TMP_REMOTE_PROJECTS="$(mktemp)"
TMP_SHARED="$(mktemp)"
# true = der Fehler wurde dem Benutzer schon erklärt; kein zweiter, allgemeiner Alarm.
HANDLED_ERROR=false

finish_launcher() {
  local exit_code=$?
  trap - EXIT

  /bin/rm -f "$TMP_NAMES" "$TMP_SELECTED" "$TMP_CONFIG" "$TMP_TERMINALS" "$TMP_DEFAULTS" "$TMP_WORKSPACES" "$TMP_REMOTE_PROJECTS" "$TMP_SHARED"

  if (( exit_code != 0 )); then
    if [[ "$HANDLED_ERROR" != "true" ]]; then
      /usr/bin/osascript - "$exit_code" <<'ERROR_APPLESCRIPT' >/dev/null 2>&1 || true
on run argv
    set errorCode to item 1 of argv
    display alert "VibeCode Workspace konnte nicht gestartet werden" message "Fehlercode: " & errorCode & return & return & "Das Terminal bleibt geöffnet. Dort stehen die technischen Details." as critical
end run
ERROR_APPLESCRIPT
    fi
  fi

  return "$exit_code"
}

trap finish_launcher EXIT

# Doppelte und nicht mehr vorhandene Projektpfade ausfiltern.
typeset -A SEEN_PROJECT_PATHS
typeset -A SEEN_PROJECT_NAMES
typeset -A PROJECT_NAME_BY_PATH
typeset -A PROJECT_PATH_BY_NAME
typeset -A SEEN_PROJECT_ROOTS
PROJECT_ROOTS=()

add_project() {
  local name="$1"
  local input_path="$2"
  local real_path base_name suffix project_root

  if [[ "$input_path" == vscode-remote://ssh-remote+*/* ]]; then
    # Ein Remote-Pfad muss auf dem Mac weder existieren noch gescannt werden.
    real_path="$input_path"
  else
    input_path="${input_path/#\~/$HOME}"
    # Auch den Elternordner veralteter Pfade merken: ein umbenanntes Repository
    # soll beim nächsten Start unter seinem aktuellen Namen wieder auftauchen.
    project_root="${input_path:A:h}"
    if [[ -d "$project_root" && -z "${SEEN_PROJECT_ROOTS[$project_root]-}" ]]; then
      SEEN_PROJECT_ROOTS[$project_root]=1
      PROJECT_ROOTS+=("$project_root")
    fi
    [[ -d "$input_path" ]] || return 0
    real_path="$(cd "$input_path" 2>/dev/null && pwd -P)" || return 0
  fi
  [[ -n "${SEEN_PROJECT_PATHS[$real_path]-}" ]] && return 0

  base_name="$name"
  suffix=2
  while [[ -n "${SEEN_PROJECT_NAMES[$name]-}" ]]; do
    name="$base_name ($suffix)"
    (( suffix += 1 ))
  done

  SEEN_PROJECT_PATHS[$real_path]=1
  SEEN_PROJECT_NAMES[$name]=1
  PROJECT_NAME_BY_PATH[$real_path]="$name"
  PROJECT_PATH_BY_NAME[$name]="$real_path"
  printf '%s\n' "$name" >> "$TMP_NAMES"
  printf '%s\t%s\n' "$name" "$real_path" >> "$TMP_CONFIG"
}

# Manuell im Starter konfigurierte Projekte einlesen.
for entry in "${PROJECTS[@]}"; do
  name="${entry%%|*}"
  repo_path="${entry#*|}"
  add_project "$name" "$repo_path"
done

# Vom Setup-Programm auf diesem Benutzerkonto gespeicherte Projekte laden.
if [[ -f "$SAVED_PROJECTS" ]]; then
  while IFS=$'\t' read -r saved_name saved_path; do
    [[ -n "$saved_name" && -n "$saved_path" ]] || continue
    add_project "$saved_name" "$saved_path"
  done < "$SAVED_PROJECTS"
fi

# Suchordner: Git-Repositories in den Ordnern, die der Benutzer in der VibeCode-App hinzugefügt hat.
# Rein lokal und schnell, deshalb auch bei --list-projects und --summary.
if [[ -f "$CONFIG_DIR/search-folders.json" && -f "$SCRIPT_DIR/local-folders.py" ]]; then
  if search_projects="$(python3 "$SCRIPT_DIR/local-folders.py" discover "$CONFIG_DIR")"; then
    while IFS=$'\t' read -r search_name search_path; do
      [[ -n "$search_name" && -n "$search_path" ]] || continue
      add_project "$search_name" "$search_path"
    done <<< "$search_projects"
  else
    print -u2 'Suchordner konnten nicht gelesen werden. Eingetragene Projekte bleiben verfügbar.'
  fi
fi

# Bei jedem Start neue Git-Repositories direkt in den bekannten Elternordnern
# ergänzen. .git darf auch eine Datei sein (Git-Worktree); normale Ordner und
# tiefer verschachtelte Repositories werden nicht automatisch aufgenommen.
for project_root in "${PROJECT_ROOTS[@]}"; do
  for repo_path in "$project_root"/*(N/); do
    [[ -d "$repo_path/.git" || -f "$repo_path/.git" ]] || continue
    add_project "${repo_path:t}" "$repo_path"
  done
done

# Auf gespeicherten SSH-Hosts rekursiv nach Repositories suchen. Diagnose und
# reine Projektlisten lesen nur den Cache; normale Starts warten nicht auf Passwortdialoge.
if [[ -f "$CONFIG_DIR/remote-hosts.json" && -f "$SCRIPT_DIR/remote-hosts.py" ]]; then
  remote_scan_args=()
  # Reine Auskünfte (für Diagnose und die VibeCode-App) befragen keine SSH-Hosts: nur der Cache.
  [[ "${1:-}" != "--check" && "${1:-}" != "--list-projects" && "${1:-}" != "--list-paths" && "${1:-}" != "--summary" ]] || remote_scan_args+=(--cached)
  if python3 "$SCRIPT_DIR/remote-hosts.py" discover "$CONFIG_DIR" "${remote_scan_args[@]}" > "$TMP_REMOTE_PROJECTS"; then
    while IFS=$'\t' read -r remote_name remote_path; do
      [[ -n "$remote_name" && -n "$remote_path" ]] || continue
      add_project "$remote_name" "$remote_path"
    done < "$TMP_REMOTE_PROJECTS"
  else
    print -u2 'Remote-Repositories konnten nicht geladen werden. Lokale und einzeln eingerichtete Projekte bleiben verfügbar.'
  fi
fi

# Fenster, die andere eigene Macs gerade offen haben und freigeben (Kontrollterminal, Taste 4). Sie stammen aus dem Cache der
# Repository-Suche, hier wird nie ein SSH-Host befragt. Ihre Repositories sind gewöhnliche Remote-Projekte (dieselbe Adresse wie in
# der Suche, also kein Duplikat); TMP_SHARED merkt sich je Projekt, zu welchem Fenster es gehört (Bezeichnung<TAB>Projektname).
if [[ -f "$CONFIG_DIR/remote-hosts.json" && -f "$SCRIPT_DIR/remote-hosts.py" ]]; then
  if shared_windows="$(python3 "$SCRIPT_DIR/remote-hosts.py" sessions "$CONFIG_DIR")"; then
    while IFS=$'\t' read -r shared_label shared_name shared_uri; do
      [[ -n "$shared_label" && -n "$shared_name" && -n "$shared_uri" ]] || continue
      add_project "$shared_name" "$shared_uri"
      if [[ -n "${PROJECT_NAME_BY_PATH[$shared_uri]-}" ]]; then
        printf '%s\t%s\n' "$shared_label" "${PROJECT_NAME_BY_PATH[$shared_uri]}" >> "$TMP_SHARED"
      fi
    done <<< "$shared_windows"
  else
    print -u2 'Geteilte Fenster anderer Macs konnten nicht gelesen werden. Die übrigen Projekte bleiben verfügbar.'
  fi
fi

# Diagnosemodus für Installation und Konfiguration, ohne Fenster zu öffnen.
if [[ "${1:-}" == "--check" ]]; then
  for required_command in osascript rm mktemp; do
    command -v "$required_command" >/dev/null 2>&1 || {
      printf 'FEHLER: %s wurde nicht gefunden.\n' "$required_command" >&2
      exit 1
    }
  done
  printf 'OK: VibeCode Workspace ist startbereit.\n'
  printf 'Editor: %s\n' "$EDITOR_CMD"
  printf 'Lokale Konfiguration: %s\n' "$LOCAL_CONFIG"
  printf 'Gültige Projekte: %s\n' "${#SEEN_PROJECT_PATHS}"
  printf 'Standard-Terminals pro Projekt ohne Setup-Auswahl: %s\n' "${#AUTO_TERMINALS}"
  printf 'Terminal-Konfiguration aus dem Setup: %s\n' "$CONFIG_DIR/terminals.json"
  exit 0
fi

# Projektnamen für die VibeCode-App ausgeben: dieselbe Liste wie im Auswahldialog.
if [[ "${1:-}" == "--list-projects" ]]; then
  if [[ -s "$TMP_NAMES" ]]; then cat "$TMP_NAMES"; fi
  exit 0
fi

# Name und Pfad jedes Projekts, genau wie der Launcher sie nachschlägt (Presets sind pro Pfad gespeichert).
if [[ "${1:-}" == "--list-paths" ]]; then
  if [[ -s "$TMP_CONFIG" ]]; then cat "$TMP_CONFIG"; fi
  exit 0
fi

# Eine Statuszeile für die VibeCode-App: {"text", "level"} (level: ok | warn | off).
if [[ "${1:-}" == "--summary" ]]; then
  total=0
  remote_total=0
  if [[ -s "$TMP_NAMES" ]]; then
    while IFS= read -r project_name; do
      (( total += 1 ))
      if [[ "$project_name" == *"[SSH: "* ]]; then (( remote_total += 1 )); fi
    done < "$TMP_NAMES"
  fi
  projects_word="Projekte"
  if (( total == 1 )); then projects_word="Projekt"; fi
  if (( total == 0 )); then
    print -r -- '{"text": "Keine Projekte gefunden: Repository-Ordner einrichten", "level": "warn"}'
  elif (( remote_total > 0 )); then
    print -r -- "{\"text\": \"$total $projects_word eingerichtet (davon $remote_total per SSH)\", \"level\": \"ok\"}"
  else
    print -r -- "{\"text\": \"$total $projects_word eingerichtet\", \"level\": \"ok\"}"
  fi
  exit 0
fi

# Ohne gültige Konfiguration auf das separate Setup-Programm verweisen.
if [[ ! -s "$TMP_NAMES" ]]; then
  if [[ "${1:-}" == "--remote-workspace" ]]; then
    print -u2 'Remote: zuerst Repositories im Workspace-Setup einrichten.'
    exit 1
  fi
  osascript -e 'display alert "Keine Repositories verfügbar" message "Öffne die App „VibeCode Workspace“, öffne in der Übersicht die Einrichtung und füge lokale Ordner, Remote-Repositories oder einen Remote-Host hinzu. Bei bereits eingerichteten Hosts: SSH-Verbindung und Suchordner prüfen; Details stehen im Terminal." as informational'
  exit 0
fi

[[ -s "$TMP_NAMES" ]] || exit 0

# Die zuletzt verwendete Auswahl erneut vorselektieren. Neue Einträge enthalten
# stabile Projektpfade; ältere Dateien mit Projektnamen bleiben lesbar.
if [[ -f "$LAST_SELECTION" ]]; then
  while IFS= read -r selected_value; do
    [[ -n "$selected_value" ]] || continue
    if [[ -n "${PROJECT_NAME_BY_PATH[$selected_value]-}" ]]; then
      printf '%s\n' "${PROJECT_NAME_BY_PATH[$selected_value]}" >> "$TMP_DEFAULTS"
    elif [[ -n "${SEEN_PROJECT_NAMES[$selected_value]-}" ]]; then
      printf '%s\n' "$selected_value" >> "$TMP_DEFAULTS"
    fi
  done < "$LAST_SELECTION"
fi

# Projekte per Checkbox auswählen; dafür ist keine Zusatztaste nötig.
if [[ "${1:-}" == "--remote-workspace" ]]; then
  [[ -s "$TMP_DEFAULTS" ]] || cp "$TMP_NAMES" "$TMP_DEFAULTS"
  cp "$TMP_DEFAULTS" "$TMP_SELECTED"
elif (( ${#PRESELECTED_PROJECTS[@]} )); then
  : > "$TMP_SELECTED"
  MISSING_PROJECTS=()
  for selected_name in "${PRESELECTED_PROJECTS[@]}"; do
    if [[ -n "${PROJECT_PATH_BY_NAME[$selected_name]-}" ]]; then
      print -r -- "$selected_name" >> "$TMP_SELECTED"
    else
      MISSING_PROJECTS+=("$selected_name")
    fi
  done
  if (( ${#MISSING_PROJECTS[@]} )); then
    print -u2 "Projekte nicht gefunden: ${(j:, :)MISSING_PROJECTS}"
    # Namen laufen als Argument in AppleScript, nie als Quelltext.
    if [[ -s "$TMP_SELECTED" ]]; then
      osascript -e 'on run argv' -e 'display notification (item 1 of argv) with title "VibeCode: Projekte nicht gefunden"' -e 'end run' "${(j:, :)MISSING_PROJECTS}" || true
    else
      osascript -e 'on run argv' -e 'display alert "Projekte nicht gefunden" message ("Nicht mehr vorhanden: " & item 1 of argv & ". Bearbeite den Workspace in der VibeCode-App oder richte die Repository-Ordner neu ein.") as critical' -e 'end run' "${(j:, :)MISSING_PROJECTS}" || true
      HANDLED_ERROR=true
      exit 1
    fi
  fi
else
  osascript -l JavaScript "$SCRIPT_DIR/project-selection.js" "$TMP_NAMES" "$TMP_DEFAULTS" "$TMP_SHARED" > "$TMP_SELECTED"
fi

# Abgebrochen / nichts gewählt.
if [[ -z "$(<"$TMP_SELECTED")" ]]; then
  exit 0
fi

mkdir -p "$CONFIG_DIR"

WORKSPACE_PATH="$WORKSPACE_DIR/$WORKSPACE_NAME"

# Automatische Standard-Terminals für jedes konfigurierte Projekt vorbereiten.
while IFS=$'\t' read -r project repo_path; do
  for automatic_terminal in "${AUTO_TERMINALS[@]}"; do
    terminal_name="${automatic_terminal%%|*}"
    rest="${automatic_terminal#*|}"
    command="${rest%%|*}"
    cwd="${rest#*|}"
    # Auch Repositories ohne frontend-Unterordner bekommen ihre npm-Terminals.
    if [[ "$cwd" == "frontend" && "$repo_path" != vscode-remote://* && ! -d "$repo_path/frontend" ]]; then
      cwd=""
    fi
    if [[ "$repo_path" == vscode-remote://* ]]; then
      command="${command//exec zsh -l/exec bash -l}"
    fi
    printf '%s\t%s\t%s\t%s\n' "$project" "$terminal_name" "$command" "$cwd" >> "$TMP_TERMINALS"
  done
done < "$TMP_CONFIG"

# Zusätzliche projektspezifische Terminal-Konfiguration ergänzen.
for t in "${TERMINALS[@]}"; do
  project="${t%%|*}"
  rest="${t#*|}"
  terminal_name="${rest%%|*}"
  rest="${rest#*|}"
  command="${rest%%|*}"
  cwd="${rest#*|}"
  printf '%s\t%s\t%s\t%s\n' "$project" "$terminal_name" "$command" "$cwd" >> "$TMP_TERMINALS"
done

CONTROL_SCRIPT="$SCRIPT_DIR/../remote/remote.py"
if [[ ! -f "$CONTROL_SCRIPT" ]]; then
  CONTROL_SCRIPT="$SCRIPT_DIR/remote.py"
fi
CONTROL_TERMINAL_ENABLED=false
if [[ "$OPEN_CONTROL_TERMINAL" == "true" && -f "$CONTROL_SCRIPT" ]]; then
  CONTROL_TERMINAL_ENABLED=true
fi

# Local Dev ist ein eigenes Modul: fehlt es, startet der Workspace ohne und sagt es. Das Skript wird auch ohne --local-dev gesucht:
# ein Preset kann ein Local-Dev-Terminal enthalten (Typ „Local Dev“), das es braucht.
LOCAL_DEV_SCRIPT=""
if [[ -f "$SCRIPT_DIR/../local-dev/launcher.zsh" ]]; then
  LOCAL_DEV_SCRIPT="$(cd "$SCRIPT_DIR/../local-dev" && pwd -P)/launcher.zsh"
elif (( ${#LOCAL_DEV_REQUEST[@]} )); then
  print -u2 'Hinweis: Local Dev ist nicht installiert (Ordner local-dev/ fehlt). Der Workspace startet ohne.'
fi

# Lokale Codex-Terminals starten über diesen Wrapper. Er ruft codex sofort auf, solange der Schalter „Codex: nach dem Limit selbst
# weitermachen“ aus ist, und setzt sonst die Sitzung nach einem Nutzungslimit fort.
CODEX_WRAPPER=""
[[ -f "$SCRIPT_DIR/codex-auto-resume.py" ]] && CODEX_WRAPPER="$(cd "$SCRIPT_DIR" && pwd -P)/codex-auto-resume.py"

AUTO_START_VALUE="$AUTO_START_TERMINALS" \
CODEX_WRAPPER_VALUE="$CODEX_WRAPPER" \
USE_PROJECT_TERMINALS_VALUE="$USE_PROJECT_TERMINALS" \
CONTROL_TERMINAL_ENABLED_VALUE="$CONTROL_TERMINAL_ENABLED" \
CONTROL_SCRIPT_VALUE="$CONTROL_SCRIPT" \
CONTROL_CONFIG_DIR_VALUE="$CONFIG_DIR/remote" \
LOCAL_DEV_SCRIPT_VALUE="$LOCAL_DEV_SCRIPT" \
LOCAL_DEV_PROVIDER_VALUE="${LOCAL_DEV_REQUEST[1]:-}" \
LOCAL_DEV_MODEL_VALUE="${LOCAL_DEV_REQUEST[2]:-}" \
LOCAL_DEV_FRAMEWORK_VALUE="${LOCAL_DEV_REQUEST[3]:-}" \
SHARE_VALUE="$SHARE_REQUEST" \
SHARE_NAME_VALUE="$SHARE_NAME" \
osascript -l JavaScript - "$TMP_SELECTED" "$TMP_CONFIG" "$TMP_TERMINALS" "$WORKSPACE_PATH" "$CONFIG_DIR/terminals.json" "$TMP_WORKSPACES" <<'JXA'
ObjC.import("Foundation");

function readText(path) {
    const value = $.NSString.stringWithContentsOfFileEncodingError(
        $(path),
        $.NSUTF8StringEncoding,
        null
    );
    if (!value) {
        throw new Error(`Datei konnte nicht gelesen werden: ${path}`);
    }
    return ObjC.unwrap(value);
}

function nonEmptyLines(path) {
    return readText(path)
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean);
}

function run(argv) {
    const [selectedFile, configFile, terminalsFile, outputFile, savedTerminalsFile, workspaceListFile] = argv;
    const selected = nonEmptyLines(selectedFile);

    const projects = Object.create(null);
    for (const line of nonEmptyLines(configFile)) {
        const separator = line.indexOf("\t");
        if (separator === -1) continue;
        const name = line.slice(0, separator);
        const path = line.slice(separator + 1);
        projects[name] = path;
    }

    const missing = selected.filter((name) => !projects[name]);
    if (missing.length) {
        throw new Error(`Unbekannte Projekte: ${missing.join(", ")}`);
    }

    const locations = new Map();
    const groups = new Map();
    for (const name of selected) {
        const value = projects[name];
        let location = { path: value, authority: "" };
        if (value.startsWith("vscode-remote:")) {
            const match = /^vscode-remote:\/\/(ssh-remote\+[a-zA-Z0-9_][a-zA-Z0-9_.@-]*)(\/[^?#]*)$/.exec(value);
            if (!match) throw new Error(`Ungültiges Remote-Repository: ${name}`);
            const path = decodeURIComponent(match[2]);
            if (/[\x00-\x1f\x7f]/.test(path) || path.split("/").some((part) => part === ".." || part === ".")) {
                throw new Error(`Ungültiger Remote-Pfad: ${name}`);
            }
            location = { path, authority: match[1] };
        }
        locations.set(name, location);
        if (!groups.has(location.authority)) groups.set(location.authority, []);
        groups.get(location.authority).push(name);
    }
    function remoteUri(authority, path) {
        return `vscode-remote://${authority}${path.split("/").map(encodeURIComponent).join("/")}`;
    }

    const environment = $.NSProcessInfo.processInfo.environment;
    const autoStartValue = ObjC.unwrap(
        environment.objectForKey("AUTO_START_VALUE") || $("true")
    );
    const autoStart = String(autoStartValue).toLowerCase() === "true";
    const useProjectTerminalsValue = ObjC.unwrap(
        environment.objectForKey("USE_PROJECT_TERMINALS_VALUE")
    );
    const useProjectTerminals = String(useProjectTerminalsValue || "true").toLowerCase() === "true";
    const controlEnabledValue = ObjC.unwrap(
        environment.objectForKey("CONTROL_TERMINAL_ENABLED_VALUE") || $("false")
    );
    const controlEnabled = String(controlEnabledValue).toLowerCase() === "true";
    const controlScript = ObjC.unwrap(
        environment.objectForKey("CONTROL_SCRIPT_VALUE") || $("")
    );
    const controlConfigDir = ObjC.unwrap(
        environment.objectForKey("CONTROL_CONFIG_DIR_VALUE") || $("")
    );
    // Local Dev: nur mit Skript und allen drei Werten. Die Werte kommen unverändert in die Umgebung des Terminals.
    const localDev = Object.fromEntries(["SCRIPT", "PROVIDER", "MODEL", "FRAMEWORK"].map((name) =>
        [name.toLowerCase(), ObjC.unwrap(environment.objectForKey(`LOCAL_DEV_${name}_VALUE`) || $(""))]));
    const localDevEnabled = Object.values(localDev).every((value) => value);
    // Nur der erzeugte Codex-Start (eingebaut oder aus dem Setup) wird umgeleitet; eigene Befehle und SSH-Hosts bleiben, wie sie sind.
    const codexWrapper = ObjC.unwrap(environment.objectForKey("CODEX_WRAPPER_VALUE") || $(""));
    const codexStart = /^(if command -v codex >\/dev\/null 2>&1; then (?:CODEX_HOME=\S+ )?exec )codex /;
    // Freigabe für andere eigene Macs: das Kontrollterminal des Fensters bekommt Start-Zustand und Anzeigenamen.
    const shareValue = ObjC.unwrap(environment.objectForKey("SHARE_VALUE") || $("false"));
    const shareName = ObjC.unwrap(environment.objectForKey("SHARE_NAME_VALUE") || $(""));
    const shellQuote = (value) => "'" + String(value).replace(/'/g, "'\\''") + "'";
    // Ein Preset-Terminal vom Typ „Local Dev“: der gespeicherte Befehl trägt nur Platzhalter, hier kommen die Pfade dieses Macs hinein.
    // Auf einem SSH-Host oder ohne das Modul bleibt ein Terminal mit dem Grund (so sieht man, warum nichts startet).
    const localDevTerminalCommand = (entry, repoPath, remote) => {
        if (remote) return "echo 'Local Dev dieses Hosts: im Kontrollterminal (VibeCode · Wachhalten) Taste 2.'; exec bash -l";
        if (!localDev.script) return "echo 'Local Dev ist nicht installiert (Ordner local-dev/ fehlt).'; exec zsh -l";
        return entry.command.split("@LOCAL_DEV_SCRIPT@").join(shellQuote(localDev.script))
            .split("@REPOSITORY@").join(shellQuote(repoPath));
    };
    // Das Kontrollterminal eines SSH-Fensters läuft auf dem Host und wirkt so auf dessen Wachhalten und Local Dev. Wo die Basis-App dort
    // liegt, weiß nur der Host (Datei „home“, bei jedem Start der App erneuert); vom Laptop kommt nichts in diesen Befehl.
    // Gelingt der Start nicht (App fehlt, ältere Version ohne `remote-control`), bleibt eine Shell mit dem Grund stehen.
    // Ein Linux-Host hat weder caffeinate noch die Basis-App: dort endet das Terminal sofort und still.
    const remoteControlCommand = [
        '[ "$(uname)" = Darwin ] || exit 0',
        'h="$(cat "$HOME/.config/vibecode-workspace/home" 2>/dev/null)"',
        'if [ -f "$h/remote/remote.py" ]; then',
        '  python3 "$h/remote/remote.py" remote-control && exit 0',
        "  echo 'VibeCode: Das Kontrollterminal startet nicht. Die Basis-App auf diesem Mac aktualisieren (git pull).'",
        "else",
        "  echo 'VibeCode ist auf diesem Mac nicht eingerichtet: hier VibeCode Workspace einmal starten und dieses Fenster neu laden.'",
        "fi",
        "exec bash -l",
    ].join("\n");
    const presetLocalDev = new Set();                      // „Projekt<Tab>Anbieter Modell CLI“: ein Preset startet es schon dort

    let savedTerminals = {};
    let generalDefault = null;
    let hostDefaults = Object.create(null);
    if ($.NSFileManager.defaultManager.fileExistsAtPath($(savedTerminalsFile))) {
        const saved = JSON.parse(readText(savedTerminalsFile));
        if (!saved || ![1, 2].includes(saved.version) || !saved.projects || typeof saved.projects !== "object" || Array.isArray(saved.projects)) {
            throw new Error("Ungültige Terminal-Konfiguration aus dem Setup.");
        }
        savedTerminals = saved.projects;
        if (saved.hostDefaults !== undefined) {
            if (!saved.hostDefaults || typeof saved.hostDefaults !== "object" || Array.isArray(saved.hostDefaults) ||
                Object.entries(saved.hostDefaults).some(([host, entry]) =>
                    !/^[a-zA-Z0-9_][a-zA-Z0-9_.@-]*$/.test(host) || !entry || typeof entry !== "object" || Array.isArray(entry))) {
                throw new Error("Ungültige SSH-Host-Standards in der Terminal-Konfiguration.");
            }
            hostDefaults = Object.assign(Object.create(null), saved.hostDefaults);
        }
        if (saved.default !== undefined) {
            // Allgemeiner Standard für Projekte ohne eigenen Eintrag. Ungültiges wird abgelehnt, nie als "leer" gelesen
            // (auch "default": null nicht: das hieße stillschweigend wieder die eingebauten Terminals).
            if (!saved.default || typeof saved.default !== "object" || Array.isArray(saved.default)) {
                throw new Error("Ungültiger allgemeiner Standard in der Terminal-Konfiguration. Bitte das Setup erneut ausführen.");
            }
            generalDefault = saved.default;
        }
    }

    // Version 1 speicherte pro Projekt direkt eine Terminal-Liste ohne Browser-Tabs.
    function normalizeSavedEntry(raw) {
        if (raw && typeof raw === "object" && !Array.isArray(raw)) {
            return { terminals: raw.terminals, urls: raw.urls === undefined ? [] : raw.urls };
        }
        return { terminals: raw, urls: [] };
    }

    // Bei aktivierten Projekt-Terminals ersetzt eine Setup-Auswahl sämtliche
    // Standard- und lokalen Zusatz-Terminals. Eine leere Liste bedeutet null Terminals.
    const hostDefault = (project) => {
        const authority = locations.get(project).authority;
        return authority ? hostDefaults[authority.slice("ssh-remote+".length)] : undefined;
    };
    const terminalDefinitions = [];
    for (const raw of nonEmptyLines(terminalsFile)) {
        const parts = raw.split("\t");
        while (parts.length < 4) parts.push("");
        const [project, terminalName, command, relativeCwd] = parts;
        if (!selected.includes(project)) continue;
        const hasOwnEntry = Object.prototype.hasOwnProperty.call(savedTerminals, projects[project]);
        if (useProjectTerminals && (hasOwnEntry || hostDefault(project) || generalDefault !== null)) continue;
        terminalDefinitions.push({ project, terminalName, command, relativeCwd });
    }
    const projectUrls = new Map();
    for (const project of selected) {
        // Eigenes Preset, SSH-Host-Standard, allgemeiner Standard, eingebaute Terminals (AUTO_TERMINALS oben).
        const hasOwnEntry = Object.prototype.hasOwnProperty.call(savedTerminals, projects[project]);
        const hostEntry = hostDefault(project);
        if (!hasOwnEntry && !hostEntry && generalDefault === null) continue;
        const label = hasOwnEntry ? project : hostEntry ? `den SSH-Host-Standard von ${project}` : "den allgemeinen Standard";
        const { terminals: entries, urls } = normalizeSavedEntry(hasOwnEntry ? savedTerminals[projects[project]] : hostEntry || generalDefault);
        if (!Array.isArray(entries) || entries.some((entry) => !entry ||
            typeof entry.name !== "string" || !entry.name.trim() ||
            typeof entry.command !== "string" || !entry.command.trim() ||
            typeof entry.cwd !== "string" ||
            (entry.placement !== undefined && !["panel", "tabs", "grid"].includes(entry.placement)))) {
            throw new Error(`Ungültige Terminals für ${label}. Bitte das Setup erneut ausführen.`);
        }
        if (!Array.isArray(urls) || urls.some((url) => typeof url !== "string" || !url.trim())) {
            throw new Error(`Ungültige Browser-Tabs für ${label}. Bitte das Setup erneut ausführen.`);
        }
        projectUrls.set(project, urls);
        if (!useProjectTerminals) continue;
        const remoteProject = locations.get(project).authority !== "";
        for (const entry of entries) {
            // Auch früher gespeicherte Codex-Vorlagen verwenden den neuen Standard.
            // Nur den erzeugten Start ersetzen; eigene Befehle und Prompts bleiben erhalten.
            let command = ["Codex", "Codex 2"].includes(entry.type)
                ? entry.command.replace(
                    /^(if command -v codex >\/dev\/null 2>&1; then (?:CODEX_HOME="?\$HOME\/\.codex(?:-account2)?"? )?exec codex )(?:--yolo|--sandbox workspace-write --ask-for-approval never)(?=;| -- )/,
                    "$1--dangerously-bypass-approvals-and-sandbox")
                : entry.command;
            if (entry.type === "Local Dev") {
                command = localDevTerminalCommand(entry, locations.get(project).path.replace(/\/$/, "") || "/", remoteProject);
                if (!remoteProject) presetLocalDev.add(`${project}\t${entry.prompt}`);
            }
            if (hasOwnEntry || hostEntry) {
                terminalDefinitions.push({ project, terminalName: entry.name, command, relativeCwd: entry.cwd,
                    placement: entry.placement });
                continue;
            }
            // Der allgemeine Standard gilt für viele Repositories und speichert lokale Befehle (zsh): auf SSH-Hosts
            // gibt es bash. Ein Unterordner, den dieses Repository nicht hat, fällt auf den Repository-Ordner zurück
            // (wie "frontend" bei den eingebauten Terminals); remote lässt sich das nicht prüfen.
            let relativeCwd = entry.cwd;
            if (remoteProject) {
                terminalDefinitions.push({ project, terminalName: entry.name,
                    command: command.split("exec zsh -l").join("exec bash -l"), relativeCwd, placement: entry.placement });
                continue;
            }
            if (relativeCwd && !$.NSFileManager.defaultManager.fileExistsAtPath($(`${locations.get(project).path.replace(/\/$/, "")}/${relativeCwd}`))) {
                relativeCwd = "";
            }
            terminalDefinitions.push({ project, terminalName: entry.name, command, relativeCwd, placement: entry.placement });
        }
    }

    // Pro ausgewähltem Ordner eine gemeinsame Symbolfarbe für sämtliche Tasks.
    // Theme-Farben bleiben auch bei einem Wechsel zwischen hell/dunkel lesbar.
    const terminalColors = [
        "terminal.ansiBlue", "terminal.ansiGreen", "terminal.ansiMagenta",
        "terminal.ansiCyan", "terminal.ansiYellow", "terminal.ansiRed",
    ];
    const projectColors = new Map(selected.map((project, index) =>
        [project, terminalColors[index % terminalColors.length]]));

    function buildWorkspace(group, authority) {
        const folders = group.map((name) => ({ name,
            ...(authority ? { uri: remoteUri(authority, locations.get(name).path) }
                : { path: locations.get(name).path }),
        }));
        const openUrls = [...new Set(group.flatMap((name) => projectUrls.get(name) || []))];
        const tasks = [];
        const usedLabels = new Set();
        const terminalPlacements = new Map();
        for (const { project, terminalName, command, relativeCwd, placement } of terminalDefinitions) {
            if (!group.includes(project)) continue;
            if (relativeCwd.startsWith("/") || relativeCwd.startsWith("~") || relativeCwd.split("/").includes("..")) {
                throw new Error(`Ungültiges relatives Arbeitsverzeichnis für ${project}: ${relativeCwd}`);
            }
            const repoPath = locations.get(project).path.replace(/\/$/, "");
            const cwd = relativeCwd ? `${repoPath}/${relativeCwd}` : repoPath || "/";
            const baseLabel = `${project} · ${terminalName}`;
            let label = baseLabel;
            let suffix = 2;
            while (usedLabels.has(label)) label = `${baseLabel} (${suffix++})`;
            usedLabels.add(label);
            if (placement !== undefined) terminalPlacements.set(label, placement);
            const task = {
                label,
                type: "shell",
                command: authority || !codexWrapper ? command
                    : command.replace(codexStart, (start, before) => `${before}python3 ${shellQuote(codexWrapper)} `),
                options: { cwd, ...(authority ? { shell: { executable: "/bin/bash", args: ["-l", "-c"] } } : {}) },
                icon: { id: "terminal", color: projectColors.get(project) },
                problemMatcher: [],
                presentation: {
                    echo: true,
                    reveal: "always",
                    focus: false,
                    panel: "dedicated",
                    showReuseMessage: false,
                    clear: false,
                    group: project,
                },
            };

            tasks.push(task);
        }

        // Local Dev läuft auf dem Mac (lokaler Modellserver), nie auf einem SSH-Host. Es arbeitet im ersten Repository
        // der Auswahl und hängt als letztes Terminal in dessen Gruppe, neben Claude und Codex.
        // Hat ein Preset genau diese Kombination für dieses Repository schon, startet sie nicht noch einmal.
        if (localDevEnabled && !authority && group.length
                && !presetLocalDev.has(`${group[0]}\t${localDev.provider} ${localDev.model} ${localDev.framework}`)) {
            const project = group[0];
            const repoPath = locations.get(project).path.replace(/\/$/, "") || "/";
            const baseLabel = `${project} · Local Dev`;
            let label = baseLabel;
            let suffix = 2;
            while (usedLabels.has(label)) label = `${baseLabel} (${suffix++})`;
            usedLabels.add(label);
            tasks.push({
                label,
                type: "process",
                command: "/bin/zsh",
                args: [localDev.script, "start"],
                options: {
                    cwd: repoPath,
                    // Mit allen vier Werten fragt Local Dev nichts mehr: Anbieter, Modell, CLI und Repository stehen fest.
                    env: {
                        LOCAL_DEV_PROVIDER: localDev.provider, LOCAL_DEV_MODEL: localDev.model,
                        LOCAL_DEV_FRAMEWORK: localDev.framework, LOCAL_DEV_REPOSITORY_PATH: repoPath,
                    },
                },
                icon: { id: "terminal", color: projectColors.get(project) },
                problemMatcher: [],
                presentation: {
                    echo: true, reveal: "always", focus: false, panel: "dedicated",
                    showReuseMessage: false, clear: false, group: project,
                },
            });
        }

        // Das Kontrollterminal gehört zu dem Mac, auf dem das Fenster läuft: lokal dieser Mac, in einem SSH-Fenster der Host.
        // Dort steuert es Wachhalten, Local AI und Mobil dieses Hosts; Freigabe, Tailscale und SSH gibt es nur lokal.
        if (controlEnabled) {
            const projectsJson = JSON.stringify(group.map((name) => ({
                name: authority ? name.replace(/ \[SSH: [^\]]*\]$/, "") : name, path: locations.get(name).path })));
            tasks.push({
                label: "VibeCode · Wachhalten",
                ...(authority
                    ? { type: "shell", command: remoteControlCommand }
                    : { type: "process", command: "/usr/bin/env", args: ["python3", controlScript, "control"] }),
                options: authority
                    // Die Projekte sind Pfade des Hosts; VIBECODE_REMOTE_DIR und die Freigabe-Werte gelten nur für diesen Mac.
                    ? { cwd: locations.get(group[0]).path.replace(/\/$/, "") || "/",
                        shell: { executable: "/bin/bash", args: ["-l", "-c"] },
                        env: { VIBECODE_WORKSPACE_PROJECTS: projectsJson } }
                    : {
                        // Die Projekte dieses Fensters, damit das Kontrollterminal zeigen kann, wo gerade ein Agent arbeitet.
                        env: {
                            VIBECODE_REMOTE_DIR: controlConfigDir,
                            VIBECODE_WORKSPACE_PROJECTS: projectsJson,
                            VIBECODE_WORKSPACE_SHARE: String(shareValue).toLowerCase() === "true" ? "1" : "0",
                            VIBECODE_WORKSPACE_NAME: shareName,
                        },
                    },
                icon: { id: "terminal", color: "terminal.ansiYellow" },
                problemMatcher: [],
                presentation: {
                    echo: false,
                    reveal: "always",
                    focus: false,
                    panel: "dedicated",
                    showReuseMessage: false,
                    clear: false,
                    close: true,
                },
            });
        }

        const settings = {
            "git.autofetch": true,
            "git.openRepositoryInParentFolders": "always",
            "terminal.integrated.tabs.enabled": true,
            "terminal.integrated.enableMultiLinePasteWarning": "auto",
            // Automatische Aktivierungsbefehle würden in Codex-/Claude-Prompts landen.
            "python.terminal.activateEnvironment": false,
            "python.terminal.activateEnvInCurrentTerminal": false,
        };
        // Die Erweiterung startet die Tasks einzeln bis zum Prozessstart. folderOpen
        // würde die Terminals parallel und damit in wechselnder Reihenfolge anlegen.
        const autoStartTasks = autoStart ? tasks.map((task) => task.label)
            : controlEnabled ? ["VibeCode · Wachhalten"] : [];
        if (autoStartTasks.length) settings["vibecodeWorkspace.autoStartTasks"] = autoStartTasks;
        // Direkte Terminal-Splits hängen am jeweils letzten Terminal. Der Task-Runner
        // würde neue Splits immer hinter dem ersten Terminal derselben Gruppe einfügen.
        if (autoStartTasks.length) settings["vibecodeWorkspace.autoStartTerminals"] = tasks
            .filter((task) => autoStartTasks.includes(task.label))
            .map((task) => ({
                name: task.label,
                group: task.presentation.group,
                placement: terminalPlacements.get(task.label),
                type: task.type,
                command: task.command,
                args: task.args,
                cwd: authority ? remoteUri(authority, task.options.cwd) : task.options.cwd,
                shellPath: authority ? "/bin/bash" : undefined,
                env: task.options.env,
                color: task.icon.color,
                close: task.presentation.close === true,
            }));
        // Von der VibeCode-Auto-Open-Tabs-Erweiterung gelesen; öffnet pro URL einen eigenen Tab.
        if (openUrls.length) settings["vibecodeWorkspace.autoOpenUrls"] = openUrls;

        const workspace = {
            folders,
            // VS Code liest remoteAuthority auch aus einer lokalen .code-workspace.
            // Nur remote folder-URIs setzen noch keinen Remote-Extension-Host auf.
            ...(authority ? { remoteAuthority: authority } : {}),
            settings,
            tasks: {
                version: "2.0.0",
                tasks,
            },
        };

        return workspace;
    }

    // Pro Auswahl (lokal) und pro SSH-Host und Auswahl eine eigene Datei. VS Code holt ein Fenster mit
    // derselben Datei nur nach vorne; eine andere Auswahl ersetzte sonst das offene Fenster.
    function workspaceFile(authority, group) {
        let label = group.map((name) => name.replace(/ \[SSH: [^\]]*\]$/, "")).sort().join("+")
            .replace(/[\/:\x00-\x1f\x7f]/g, "-");
        if (label.length > 60) {
            let hash = 2166136261;
            for (const char of label) hash = Math.imul(hash ^ char.codePointAt(0), 16777619) >>> 0;
            label = `${label.slice(0, 50)}…${hash.toString(36)}`;
        }
        const host = authority ? `-SSH-${encodeURIComponent(authority.slice("ssh-remote+".length))}` : "";
        return outputFile.replace(/(?:\.code-workspace)?$/, `${host} - ${label}.code-workspace`);
    }

    // Erst alles validieren/erzeugen, dann die Workspace-Dateien ersetzen.
    const outputs = [...groups].map(([authority, group]) => ({
        path: workspaceFile(authority, group),
        workspace: buildWorkspace(group, authority),
    }));
    function writeText(path, text) {
        const written = $(text).writeToFileAtomicallyEncodingError(
            $(path),
            true,
            $.NSUTF8StringEncoding,
            null
        );
        if (!written) {
            throw new Error(`Workspace konnte nicht geschrieben werden: ${path}`);
        }
    }
    for (const output of outputs) writeText(output.path, `${JSON.stringify(output.workspace, null, 2)}\n`);
    if (workspaceListFile) writeText(workspaceListFile, outputs.map((output) => output.path).join("\n") + "\n");

    return outputs.map((output) => output.path).join("\n");
}
JXA

# Regulär installieren, damit der Editor die Erweiterung registriert. Kopierte
# Ordner reichen nach einer Deinstallation (.obsolete) nicht zur Reaktivierung.
EXTENSION_SOURCE="$SCRIPT_DIR/vscode-extension/auto-open-tabs"
if [[ -f "$EXTENSION_SOURCE/install.zsh" ]]; then
  /bin/zsh "$EXTENSION_SOURCE/install.zsh" "$EDITOR_CMD"
fi

# Remote SSH bei Bedarf im gewählten Editor installieren; die Verbindung und
# Authentifizierung übernimmt anschließend dessen regulärer Remote-SSH-Dialog.
while IFS= read -r selected_name; do
  if [[ "${PROJECT_PATH_BY_NAME[$selected_name]-}" == vscode-remote://* ]]; then
    if ! "$EDITOR_CMD" --list-extensions | /usr/bin/grep -qi '^ms-vscode-remote.remote-ssh$'; then
      "$EDITOR_CMD" --install-extension ms-vscode-remote.remote-ssh
    fi
    break
  fi
done < "$TMP_SELECTED"

# Ein gespeicherter Workspace hat seine eigene Konfiguration; "zuletzt gewählt"
# gehört dem Auswahldialog und bleibt davon unberührt.
if (( ! ${#PRESELECTED_PROJECTS[@]} )); then
  : > "$LAST_SELECTION"
  while IFS= read -r selected_name; do
    [[ -n "${PROJECT_PATH_BY_NAME[$selected_name]-}" ]] || continue
    printf '%s\n' "${PROJECT_PATH_BY_NAME[$selected_name]}" >> "$LAST_SELECTION"
  done < "$TMP_SELECTED"
fi

# Lokale Projekte und jeder SSH-Host bekommen je einen eigenen Workspace.
workspace_paths=()
while IFS= read -r workspace_path; do
  [[ -n "$workspace_path" ]] || continue
  workspace_paths+=("$workspace_path")
done < "$TMP_WORKSPACES"
# Gemeinsam übergeben, damit VS Code auch bei Fenster-Wiederverwendung alle
# ausgewählten Workspaces öffnet und keinen durch den nächsten ersetzt.
if [[ -n "$EDITOR_APP" ]]; then
  open -a "$EDITOR_APP" "${workspace_paths[@]}"
else
  "$EDITOR_CMD" "${workspace_paths[@]}"
fi

# Kurzer Hinweis beim ersten Start automatischer Tasks.
if [[ "$AUTO_START_TERMINALS" == "true" || "$CONTROL_TERMINAL_ENABLED" == "true" ]]; then
  osascript -e 'display notification "Falls VS Code fragt: automatische Tasks für diesen Workspace erlauben." with title "Vibe Workspace gestartet"'
fi

# Das Kontrollterminal läuft als eigener VS-Code-Task. Den fertigen Starter
# schließt die gemeinsame Terminal-Verwaltung.
