# Beispielkonfiguration für VibeCode Workspace
#
# Diese Datei kopieren und die Kopie config.local.zsh nennen:
#   cp config.example.zsh config.local.zsh
#
# config.local.zsh ist in .gitignore eingetragen und bleibt privat.
#
# =============================================================================
# EINFACHE SKILL-AUSWAHL: Sag einfach was du brauchst!
# =============================================================================
#
# Beispiele für häufige Wünsche:
#
# 1) "Ich will Split-Screen mit Frontend und Backend Terminals"
#    → Setze: VSCODE_TERMINAL_LAYOUT="split"
#    → Und: AUTO_TERMINALS=("Frontend|npm run dev|frontend" "Backend|npm run server|backend")
#
# 2) "Ich will dass localhost:5173 und localhost:6006 automatisch geöffnet werden"
#    → Siehe Abschnitt AUTO-OPEN BROWSER URLS weiter unten.
#
# 3) "Ich will 4 Terminals in Grid-Layout"
#    → Setze: VSCODE_TERMINAL_LAYOUT="grid"
#    → Und: AUTO_TERMINALS mit 4 Einträgen füllen
#
# =============================================================================

# Format: "Anzeigename|absoluter Pfad"
PROJECTS=(
  "Mein Projekt|$HOME/Documents/GitHub/mein-projekt"
  "Zweites Projekt|$HOME/Projects/zweites-projekt"
)
# Remote-Repositories über das Setup hinzufügen: „Remote-Repository hinzufügen“
# oder: ./Setup\ VibeCode\ Workspace.command --add-remote spark /home/user/projects/app
# Sie erscheinen dann in derselben Projektauswahl und öffnen per Remote SSH.
# Alle Repos auf einem Host automatisch entdecken: „Remote-Host hinzufügen“
# oder: ./Setup\ VibeCode\ Workspace.command --add-remote-host spark '~/projects'
# Ohne Suchordner wird das Home-Verzeichnis des SSH-Benutzers durchsucht.
# Noch kein SSH-Zugang? Im Setup „Remote-Verbindung einrichten“ wählen
# oder: ./Setup\ VibeCode\ Workspace.command --connect-remote
# Der Assistent verbindet SSH-Schlüssel, Host-Eintrag und Repository-Suche.

# =============================================================================
# TERMINALS
# =============================================================================

# Diese Terminals gelten für alle Projekte, wenn USE_PROJECT_TERMINALS=false ist.
# Bei true gelten sie für Projekte OHNE eigene Terminal-Auswahl im Setup.
# Zeilen entfernen, ergänzen oder den Befehl frei anpassen.
# Format: "Terminalname|Befehl|relatives Arbeitsverzeichnis"
#
# 💡 Split-Screen: Kombiniere mit VSCODE_TERMINAL_LAYOUT weiter unten!
#
# Claude Code startet ohne Bestätigungsabfragen; beide Codex-Profile mit vollem Zugriff.
AUTO_TERMINALS=(
  "Frontend|npm run dev|frontend"
  "Storybook|npm run storybook -- --no-open|frontend"
  "Claude|if command -v claude >/dev/null 2>&1; then exec claude --dangerously-skip-permissions; else echo 'Claude Code ist nicht installiert.'; exec zsh -l; fi|"
  'Codex 1|if command -v codex >/dev/null 2>&1; then CODEX_HOME="$HOME/.codex" exec codex --dangerously-bypass-approvals-and-sandbox; else echo "Codex ist nicht installiert."; exec zsh -l; fi|'
  'Codex 2|if command -v codex >/dev/null 2>&1; then CODEX_HOME="$HOME/.codex-account2" exec codex --dangerously-bypass-approvals-and-sandbox; else echo "Codex 2 ist nicht installiert."; exec zsh -l; fi|'
)

# false = diese fünf Terminals für jedes Projekt verwenden, auch wenn im Setup
# andere Terminals gespeichert sind. Projektspezifische Browser-Tabs bleiben aktiv.
USE_PROJECT_TERMINALS=false

# Zusätzliche Tasks nur für ein bestimmtes Projekt OHNE Setup-Terminal-Auswahl.
# Format: "Projektname|Terminalname|Befehl|relatives Arbeitsverzeichnis"
TERMINALS=(
  "Mein Projekt|Frontend|npm run dev|frontend"
)

# =============================================================================
# AUTO-OPEN BROWSER URLS
# =============================================================================
# Browser-Tabs, die beim Workspace-Start automatisch geöffnet werden, sind
# projektspezifisch und werden NICHT hier konfiguriert. Führe stattdessen
# `Setup VibeCode Workspace.command` aus, wähle das Projekt aus und trage
# nach den Terminals die gewünschten URLs kommagetrennt ein
# (z. B. http://localhost:5173, http://localhost:6006 für Storybook).
# Gespeichert in ~/.config/vibecode-workspace/terminals.json.

# =============================================================================
# VS CODE SPLIT-SCREEN LAYOUT
# =============================================================================
# Definiert, wie die Terminals in VS Code angeordnet werden.
#
# Optionen:
#   "tabs"    = Alle Terminals in separaten Tabs (Standard-VS-Code-Verhalten)
#   "split"   = 2 Terminals in Split-View (links/rechts)
#   "grid"    = 4 Terminals in Grid-Layout (2x2)
#   "auto"    = VS Code entscheidet automatisch basierend auf der Anzahl
#
# 💡 Tipp: Funktioniert am besten mit 2-4 Terminals in AUTO_TERMINALS
VSCODE_TERMINAL_LAYOUT="tabs"

# =============================================================================
# EDITOR & ALLGEMEIN
# =============================================================================

# "code" für Visual Studio Code oder "cursor" für Cursor.
# Installierte macOS-Apps werden auch ohne CLI-Befehl automatisch erkannt.
EDITOR_CMD="code"

# true startet die definierten Terminals automatisch beim Öffnen.
AUTO_START_TERMINALS=true

# true öffnet das Kontrollterminal für Wachhalten automatisch im
# integrierten Terminal des VS-Code-Workspaces.
OPEN_CONTROL_TERMINAL=true

# macOS-Hilfsterminals schließen nach Erfolg automatisch; bei Fehlern bleibt die Diagnose sichtbar.
