# Local Dev – konfigurationsbasierter KI-Launcher

Die VibeCode-App (Übersicht → **Local Dev**) oder `./VibeCode\ Workspace.command local` zeigt zuerst einen Baum der konfigurierten Hostings, lokal erkannten Modelle und installierten/kompatiblen CLIs. Danach waehlt man Repository, Hosting, Modell und CLI. Die drei aktiven Werte aus der Konfiguration sind Vorauswahlen:

```text
provider → model → framework
```

Im mitgelieferten Standardprofil bedeutet das:

```text
MLX → XHToken/Spark-X2.5-4B → OpenCode
```

Vor dem Start wird ein Repository aus der bereits eingerichteten VibeCode-Workspace-Liste gewählt. Die Startauswahl gilt nur fuer diese Sitzung; `local-ai.json` sowie globale CLI-Konfigurationen bleiben dabei unveraendert. Der naechste Doppelklick stoppt den tatsaechlich gestarteten Provider anhand der lokalen Sitzungsdatei.

Das Schließen des Terminalfensters beendet die CLI. Ollama kann weiterlaufen und entlädt das Modell nach seiner
eingestellten Leerlaufzeit. Für einen sofortigen Stopp des von VibeCode gestarteten Servers im Projektordner
`./VibeCode\ Workspace.command local --stop` ausführen oder in der Übersicht **Local Dev → Stoppen** wählen.
Beim Öffnen oder Aktualisieren der Übersicht zeigt VibeCode für eine laufende Sitzung das verwendete Modell und
**Stoppen**. Sonst steht dort „Läuft nicht“ und **Starten**. Ein separat gestarteter Ollama-Dienst bleibt beim Stoppen aktiv.
Im Kontrollterminal eines VibeCode-Fensters (Taste `2`, „Local AI“) ist es dasselbe: Ist Local AI aus, öffnet die Taste den
Startdialog wie **Starten** in einem neuen Terminal-Fenster (dort lässt sich auch dieses VS-Code-Fenster wählen); ist es an, stoppt sie.

Vor dem Start kann der Launcher speicherintensive Apps kontrolliert beenden. Im Standardprofil schließt er Google Chrome, sofern Chrome läuft und kein Inkognito-Fenster offen ist. Beim Stoppen öffnet er Chrome mit seiner letzten Sitzung. Chrome selbst stellt dabei Fenster, Tabs und Tabgruppen wieder her.

Vor dem Schließen merkt sich Local Dev **Schreibtisch und Position** der Fenster (`app-windows.js`, gespeichert in `suspended-apps.json`). Beim Stoppen wechselt es kurz auf diesen Schreibtisch, öffnet die App dort und kehrt zurück. Das nutzt nicht dokumentierte macOS-Funktionen; versagen sie, öffnet die App auf dem aktuellen Schreibtisch. Die Position stellen viele Apps selbst wieder her. Zum Zurechtrücken braucht das Programm, in dem Local Dev läuft (Terminal oder VS Code), die Freigabe **Bedienungshilfen**; sie gilt dann für alles, was darin läuft. Grenzen: Eine App mit Fenstern auf mehreren Schreibtischen öffnet auf dem des größten Fensters, und Vollbild wird nicht wiederhergestellt.

Mit mehreren Chrome-Profilen zeigt Chrome beim Start sonst nur die **Profilauswahl** und stellt nichts wieder her. `--restore-last-session` allein verhindert das nicht. Gibt VibeCode ein Startprofil mit (`--profile-directory`), öffnet Chrome aber **nur dieses eine Profil**; Fenster weiterer Profile kommen dann nicht zurück. Alle Profile stellt Chrome selbst wieder her, wenn die Profilauswahl ausgeschaltet ist (Profilmenü → Profile verwalten → Haken „Beim Start von Chrome anzeigen“ entfernen) und VibeCode kein Startprofil übergibt: `memory_management.chrome_profile_directory` auf `"none"` setzen. Ohne diese Einstellung nimmt VibeCode das zuletzt benutzte Profil aus Chromes `Local State`, sonst `Default`. Eine Chrome-Instanz, die nur die Profilauswahl zeigt, solltest du nicht beenden: Chrome vergisst dabei, welche Profile zuletzt offen waren. Ein zweiter Aufruf für ein weiteres Profil an ein laufendes Chrome öffnet dort nur einen leeren Tab und stellt dessen Sitzung nicht wieder her. macOS kann das Lesen von `Local State` verweigern; dann hilft nur die Einstellung `chrome_profile_directory` (z. B. `"Profile 1"`). Nach dem Stoppen meldet die Prüfung die Sitzung auch dann als unvollständig, wenn der Window Server weniger Fenster zeigt als vor dem Schließen. Die Sperre vor dem nächsten Start prüft dagegen nur die Tabs, damit ein Fenster, das Chrome nie wiederherstellt, den Start nicht blockiert.

VibeCode wartet bis zu 60 Sekunden auf die gesicherten Fenster. Fertig ist Chrome erst, wenn alle gesicherten Tabs da sind und sich die Zahl der Fenster und Tabs (auch der Fenster anderer Profile, die der Window Server kennt) 8 Sekunden lang nicht mehr ändert. Ein Start beendet Chrome nicht, solange der Prozess jünger als 90 Sekunden ist und noch Fenster wiederherstellt. Mehrere Läufe gleichzeitig warten aufeinander (Sperre `local-dev/.local-ai-state/apps.lock`), damit nie ein neuer Start Chrome mitten in der Wiederherstellung beendet. Chrome würde sonst die halbe Sitzung als „letzte“ speichern. Im Log (`local-ai.log`) steht pro Prüfung eine Zeile mit Zahlen (Fenster/Tabs/Fenster laut Window Server), nie mit Adressen. Die macOS-Schnittstelle von Chrome zeigt nur die Tabs und ihre Fenster an. Gruppennamen, Farben und Zuordnungen kann VibeCode darüber nicht prüfen oder nachbauen. Deshalb öffnet es fehlende Seiten nicht einzeln. Das gilt auch, wenn du Chrome zwischendurch selbst geöffnet hast.

Fehlen Fenster oder Tabs, prüfe in Chrome die **Tabgruppen** und **Verlauf → Kürzlich geschlossen**. Die private URL-Sicherung bleibt unter `local-dev/.local-ai-state/chrome-windows.json` erhalten. Solange die gespeicherten URLs nicht wieder in ihren Fenstern vorliegen, lässt VibeCode Chrome beim nächsten Start offen, aber nur, solange Chrome jünger als 10 Minuten ist (`LOCAL_DEV_CHROME_RESTORE_WINDOW_SECONDS`, Standard 600). Ein länger laufendes Chrome stellt nichts mehr wieder her und weicht nur ab, weil du darin weitergearbeitet hast. Dann legt VibeCode die alte Sicherung als `chrome-windows.previous.json` daneben und sichert den aktuellen Zustand. Nach erfolgreicher Prüfung löscht es die Sicherung. Falls du die fehlenden Tabs bewusst geschlossen hast, kannst du die Sicherungsdatei bei gestoppter KI selbst entfernen.

## Terminal oder VS Code

Beim Start fragt der Launcher nach Repository, Hosting, Modell und CLI und danach **„Wo soll Local Dev geöffnet werden?“**: in einem **bereits offenen VibeCode-Fenster**, in einem **neuen VS-Code-Fenster** oder in **diesem Terminal**. Die letzte Antwort (Terminal oder VS Code) ist vorausgewählt, bei VS Code das offene Fenster, das das Repository enthält. Ein neues Fenster öffnet die Basis-App mit dem Repository und startet Local Dev in dessen Terminal, wie bei einem Workspace mit Local Dev (siehe unten); das Terminal-Fenster schließt sich danach. Die Antwort steht in `.local-ai-state/open-in.txt`.

**Offene Fenster:** Jedes lokale VibeCode-Fenster (Workspace aus `~/.vibe-workspaces`, kein SSH-Fenster) meldet sich über die Erweiterung *VibeCode Workspace* ab Version 0.0.9 in `~/.config/vibecode-workspace/windows`. Der Launcher listet frische Meldungen laufender Fenster, schickt dem gewählten Fenster einen Auftrag (nur Daten: Anbieter, Modell, CLI, Repository, Skript) und holt es nach vorn. Das Fenster legt das Terminal `<Repository> · Local Dev` im Panel an; läuft es schon, zeigt es nur dieses. Das Terminal läuft im gewählten Repository, auch wenn das Fenster zu einem anderen Projekt gehört. Antwortet das Fenster nicht (nach 8 s, `LOCAL_DEV_WINDOW_WAIT_SECONDS`), zieht der Launcher den Auftrag zurück und öffnet ein neues Fenster. Damit ein Fenster in der Liste steht, muss die Erweiterung 0.0.9 installiert (ein Workspace-Start installiert sie) und das Fenster danach neu geladen sein (*Developer: Reload Window*) oder VS Code neu gestartet.

- `LOCAL_DEV_OPEN_IN=vscode` oder `terminal` überspringt die Frage.
- Keine Frage gibt es in einem VS-Code-Terminal (dort läuft man schon), ohne Dialog, ohne Basis-App und bei einem Start, dessen vier Werte (`LOCAL_DEV_PROVIDER`, `_MODEL`, `_FRAMEWORK`, `_REPOSITORY_PATH`) alle vorgegeben sind, also im Terminal eines Workspaces.
- Nur Repositories, die die Basis-App kennt (`--list-paths`), lassen sich so öffnen. Bei einem unbekannten Repository, einem Fehler beim Öffnen oder einer unpassenden CLI/Provider-Kombination läuft der Start im Terminal weiter bzw. bricht mit der gewohnten Meldung ab.

## Im Workspace

Ein gespeicherter Workspace kann Anbieter, Modell und CLI mitbringen (Fenster → **Workspace anlegen…** → Auswahlmenü **Local Dev**).
Beim Start öffnet er dann zusätzlich ein Terminal, das `launcher.zsh start` mit diesen Werten ausführt, im ersten lokalen Repository
der Auswahl. Dafür setzt VibeCode `LOCAL_DEV_PROVIDER`, `LOCAL_DEV_MODEL`, `LOCAL_DEV_FRAMEWORK` und `LOCAL_DEV_REPOSITORY_PATH`;
mit allen vier fragt der Starter nichts mehr. Die Auswahlliste kommt von `launcher.zsh --options` (eine Zeile je startbarer
Kombination, mit Tabs getrennt: Anbieter-ID, Anbietername, Modell, lokal 1/0, CLI-ID, CLI-Name, eingestellt 1/0); es erscheinen nur
installierte, erreichbare und zueinander passende Paare. Läuft schon ein anderes MLX-Modell, startet der Starter es mit dem
gewählten neu (wie bei jedem Start). Die Speicherfreigabe (z. B. Chrome schließen) gilt auch hier.

## LLM-Runtime im Fenster

**VibeCode-App → Local Dev → LLM-Runtime** zeigt die Programme, die lokale Modelle ausführen. **Installieren…**
nennt zuerst Quelle und Änderungen und öffnet dann ein Terminal. Danach steht der Anbieter in `local-ai.json`; deine Vorauswahl
bleibt. Ist ein Programm schon da, fehlt aber in deiner Konfiguration, trägt **Eintragen** nur das Profil ein.

| Runtime | Installation | Modelle | CLIs |
|---------|--------------|---------|------|
| Magnitude | offizieller Installer `https://magnitude.dev/install.sh` (ohne Administratorrechte, ab macOS 15, ergänzt den PATH in den Shell-Dateien) | GGUF-Modell als `besitzer/repo:VARIANTE` oder Link von Hugging Face; [magnitude.dev/models](https://magnitude.dev/models) verlinkt es bei jedem Modell | OpenCode, Codex |
| Ollama | `brew install --cask ollama-app` (ohne Homebrew bleibt der Knopf „Webseite“) | Name oder Link von [ollama.com/library](https://ollama.com/library) | OpenCode, Codex, Continue |
| LM Studio | `brew install --cask lm-studio` | Name oder Link von [lmstudio.ai/models](https://lmstudio.ai/models) oder Hugging Face. Modelle aus der App erscheinen ebenfalls | OpenCode, Codex |
| MLX-LM | `brew install --formula mlx-lm` | MLX-Modell als `besitzer/repo` oder Link, zum Beispiel von [mlx-community](https://huggingface.co/mlx-community/models) | OpenCode, Continue |
| vLLM | offizieller Installer von [vllm-metal](https://github.com/vllm-project/vllm-metal) nach `~/.venv-vllm-metal` | wie MLX-LM, beide teilen sich `~/.cache/huggingface` | OpenCode, Codex |

**Webseite** führt bei einer installierten Runtime zu ihren Modellen. Den Namen oder den Link von dort nimmt **Modell laden…**.

Magnitude läuft mit OpenCode und Codex über seine Responses-API. Fehlt das eingestellte Modell, lädt der Start es zuerst. Direkt nach
dem Laden passt Magnitude ein Modell einmalig an den Mac an; das kann einige Minuten dauern. `magnitude connections connect` ist nicht nötig: Es würde die globalen Konfigurationen von
Codex und OpenCode ändern, der Launcher übergibt alles nur für die Sitzung.

Magnitude meldet als Kontext das Maximum des Modells (zum Beispiel 1.048.576), nicht das, was der Mac schafft. Der Launcher begrenzt ihn
deshalb auf 1280 Token je GiB Arbeitsspeicher, mindestens 32.768 (32 GB: 40.960; Codex kompaktiert bei 80 %, also 32.768). Sonst wächst
der Verlauf, ohne je kompaktiert zu werden. Entlädt Magnitude das Modell wegen Speichermangel, muss es den ganzen Verlauf neu einlesen;
bei 45.000 Token dauerte das länger als die 300 Sekunden, nach denen Codex den Stream abbricht. Ein eigener Wert geht über `model_limits.context` beim
Provider. Das Entladen selbst verhindert die Grenze nicht: `model unloaded: memory pressure` in `~/.magnitude/logs/inference.log`
heißt, dass andere Programme zu viel Speicher belegen.

**Speicher vor dem Laden freimachen (macOS).** Bevor ein Start das Modell lädt, zeigt er, welche Apps, Terminal- und Hintergrundprogramme noch mindestens
0,2 GB belegen, und schätzt den Kontext: jetzt, nach dem Beenden jedes Eintrags und nach dem Beenden aller. Mehrere Einträge lassen sich
mit ⌘ auswählen und beenden; danach erscheint die Liste mit neuen Werten, bis man „Weiter“ wählt. Apps öffnet das Stoppen wieder. Alle anderen
(Claude Code, Codex, `node` …) bekommen das normale Signal zum Beenden und starten nicht von selbst neu. Finder, Terminal und VS Code werden nur angezeigt. Die Rechnung lässt
20 % des Arbeitsspeichers als Reserve. Den Bedarf nennt bei Magnitude das Programm selbst, sonst zählt die Größe des Modells plus 10 %. Es
bleibt eine Schätzung: Ausgelagerter Speicher einer App zählt mit, macht beim Beenden aber weniger frei. `LOCAL_DEV_MANAGE_APPS=0` schaltet
die Übersicht ab.

LM Studio, MLX-LM und vLLM brauchen einen Mac mit Apple-Chip. Der Start lädt ein fehlendes oder nur halb geladenes Modell zuerst.

- **LM Studio:** Der Start lädt das Modell mit dem Kontext aus `model_limits` (32768) und gibt es am Ende wieder frei. Was du selbst im Fenster von
  LM Studio geladen hast, bleibt. War LM Studio vorher zu, wird der Dienst am Ende beendet.
- **vLLM:** Den Parser für Werkzeugaufrufe wählt der Launcher nach der Chat-Vorlage des Modells (geprüft mit Qwen 2.5, 3 und 3.5). Kennt er das
  Format nicht, warnt er; dann trägst du `--tool-call-parser` unter `vllm` → `server_args` ein. Den Kontext bestimmt vLLM nach dem Speicher.
- **MLX-LM** wechselt Modelle ohne Neustart und nutzt Port 8010, vLLM 8020. Das eigene `mlx`-Profil auf Port 8000 bleibt davon unberührt.

**Modelle entfernen:** Der Abschnitt **Modelle** listet die geladenen Modelle aller Runtimes mit Größe, auch abgebrochene Downloads („nur
teilweise geladen“). **Entfernen…** fragt zuerst und löscht sofort, ohne Papierkorb. Ein Modell, das gerade läuft, bleibt.

- **Hugging Face** (`~/.cache/huggingface`) nutzen MLX-LM, vLLM, das eigene `mlx`-Profil und andere Programme gemeinsam; ein entferntes
  Modell fehlt allen. Neuere Versionen legen die großen Dateien in einen gemeinsamen Speicher `hub/blobs`. Lösche dort nichts von Hand:
  Ist nur der Ordner `models--…` weg, bleiben die Gigabytes liegen. Zum Entfernen braucht VibeCode dann ein aktuelles MLX-LM oder vLLM.
  Die Zeile nennt die installierten Runtimes, die den Ordner nutzen. Ist ein Modell in einem eigenen Profil eingestellt, nennt sie dieses,
  denn nicht jedes Modell läuft in jeder Runtime.
- **Magnitude und Ollama** entfernen ihre Modelle selbst; ist das Programm nicht installiert, erscheinen sie nicht in der Liste. Läuft
  der Dienst nicht, startet VibeCode ihn zum Löschen kurz und beendet ihn danach wieder.
- **LM Studio:** Ein Modell aus dem Katalog kann mehrere Einträge haben, die sich Dateien teilen. Die Dateien gehen mit dem letzten Eintrag.

**Entfernen…** bei einer Runtime nennt vorher, was gelöscht wird und was bleibt, und öffnet dann ein Terminal. Homebrew-Pakete entfernt Homebrew; Apps und
Ordner, die nicht von Homebrew stammen, kommen in den Papierkorb. Ein noch laufendes Programm wird vorher beendet. Geladene Modelle, das
Profil in `local-ai.json` und deine Kombinationen bleiben. Läuft gerade eine Local-Dev-Sitzung damit, beendest du sie zuerst. Was du auf
eigenem Weg installiert hast (zum Beispiel aus dem Quellcode), entfernt VibeCode nicht, sondern nennt den Pfad.

Der Katalog ist `hosts.json`, die Logik `hosts.py` (`list`, `check`, `install`, `check-remove`, `remove`, `add`, `models`, `pull`,
`remove-model`, für den Launcher auch `executable`, `serve` und `load`). Eine weitere Runtime braucht einen
Eintrag dort und ein Profil mit derselben ID in `local-ai.example.json`.

## Modelle und Kombinationen im Fenster

Bei Ollama bietet VibeCode für den Start und für neue Kombinationen nur installierte Modelle an. Ist genau eines installiert,
wählt der Launcher es automatisch.
Weitere Modelle kannst du über **Modell laden…** hinzufügen. Bereits gespeicherte Workspaces und Kombinationen behalten
ihre Modell-ID und können das Modell beim Start weiterhin nachladen.

Fenster und Launcher lesen die Manifeste unter `${OLLAMA_MODELS:-~/.ollama/models}/manifests` (`models.py`).
Die Liste funktioniert offline und ohne laufenden Ollama-Dienst.

Für `server_command` mit dem Wert `ollama` bevorzugt VibeCode die Version aus `/Applications/Ollama.app` mit ihren
MLX-Bibliotheken. Fehlt sie, sucht VibeCode wie bisher im Suchpfad. Ein expliziter Programmpfad hat Vorrang.
Ein bereits laufender Ollama-Dienst bleibt für die Anfragen zuständig.

Namen sind `modell:tag` (mit Registry und Namensraum, wenn nicht die Standardbibliothek). Der Endpunkt kommt aus dem Ollama-Anbieter in
`local-ai.json` (`OLLAMA_HOST`).

Gespeicherte **Kombinationen** (Anbieter, Modell, CLI) liegen nicht hier, sondern in `~/.config/vibecode-workspace/local-combos.json`.
Ein Preset-Terminal vom Typ „Local Dev“ startet `launcher.zsh start` mit `LOCAL_DEV_PROVIDER`, `LOCAL_DEV_MODEL`, `LOCAL_DEV_FRAMEWORK` und
`LOCAL_DEV_REPOSITORY_PATH`, genau wie das Local-Dev-Terminal eines Workspaces.

## Einstellen im Fenster

Statt `--setup` im Terminal: **Übersicht → App-Einstellungen → Local Dev → Einstellen…**. Ein Auswahlmenü zeigt jede konfigurierte,
zueinander passende Kombination aus Anbieter, Modell und CLI (auch nicht installierte, mit dem Hinweis „Anbieter fehlt“ oder
„CLI fehlt“); die gespeicherte ist vorgewählt. Gespeichert wird mit `launcher.zsh --set-default ANBIETER MODELL CLI`: dieselben
Prüfungen und derselbe Schreibweg wie `--setup` (`provider`, `model`, `framework` und `providers.<anbieter>.default_model`), nur ohne
Rückfragen. Weder Anbieter noch CLI müssen installiert sein, wohl aber konfiguriert und zueinander kompatibel; sonst bleibt die Datei
unverändert. Das Menü kommt von `--options-all` (neun Felder mit Tabs, die letzten beiden: Anbieter bereit, CLI installiert),
die Vorauswahl von `--current`.

## Schnellstart

1. In der Übersicht bei **Local Dev** auf **Starten** klicken, oder `./VibeCode\ Workspace.command local` im Terminal ausführen.
2. Den Alias doppelklicken.
3. Im Startdialog das Repository, Hosting, Modell und eine installierte kompatible CLI wählen. Bei nur einer Option wird automatisch gewählt.
4. Der Launcher startet den Provider, prüft den Health-Endpunkt und öffnet die CLI im Repository.

Beim ersten Start wird automatisch `local-dev/local-ai.json` aus der Vorlage erzeugt. Diese persönliche Datei wird nicht in Git gespeichert.

## Konfigurieren

Provider, Modell und Framework interaktiv auswählen:

```zsh
./VibeCode\ Workspace.command local --setup
```

Alle Details können in `local-dev/local-ai.json` angepasst werden. Oben stehen die drei aktiven Werte gut sichtbar:

```json
{
  "provider": "mlx",
  "model": "XHToken/Spark-X2.5-4B",
  "framework": "opencode"
}
```

Welche Apps der Start schließt, legst du im Fenster fest: **Local Dev → Beim Start schließen**. Gespeichert wird es hier:

```json
{
  "memory_management": {
    "enabled": true,
    "close_apps_on_start": ["Google Chrome"],
    "app_choices": ["Google Chrome", "Spotify", "Mail", "Notion"],
    "restore_apps_on_stop": true
  }
}
```

Mit `enabled: false` lässt sich das automatische Schließen vollständig ausschalten. Beim interaktiven `--setup` kannst du mehrere Einträge aus `app_choices` auswählen. Die Auswahl wird in `close_apps_on_start` gespeichert. Weitere macOS-App-Namen können beiden Listen hinzugefügt werden. Wieder geöffnet werden ausschließlich Apps, die der Launcher selbst geschlossen hat.

Die Repository-Auswahl verwendet dieselbe Liste wie der Workspace-Starter: die gespeicherten Projekte aus `projects_file` plus alles, was die Basis-App sonst kennt (Suchordner, neue Repositories). `projects.tsv` ist nur ein Schnappschuss und muss nicht gepflegt werden.

```json
{
  "repository_selection": {
    "enabled": true,
    "projects_file": "~/.config/vibecode-workspace/projects.tsv",
    "remember_last": true
  }
}
```

Beim Start erscheint eine Einzelauswahl; das zuletzt verwendete Repository ist vorausgewählt. Mit `enabled: false` wird der Dialog übersprungen und wieder `working_directory` des gewählten Frameworks verwendet. Wenn die Workspace-Liste fehlt oder leer ist, nimmt der Launcher ebenfalls diesen Arbeitsordner als sichere Rückfalloption.

Das aktive Hardwareprofil wird ebenfalls nur über die JSON-Datei gewählt:

```json
{
  "hardware_profile": "m2-max-32gb",
  "hardware_profiles": {
    "m2-max-32gb": {
      "name": "Apple M2 Max · 32 GB",
      "chip": "Apple M2 Max",
      "unified_memory_gb": 32,
      "providers": {
        "mlx": {
          "memory_budget": {
            "additional_unified_memory_gb": 3,
            "usable_fraction": 0.75,
            "kv_bytes_per_element": 2
          },
          "server_args": ["--prompt-cache-size", "1"],
          "model_limits": {
            "context": 32768,
            "input": 32768,
            "output": 4096
          }
        }
      }
    }
  }
}
```

Damit sind die Hardwarewerte nicht im Launcher fest eingebaut. Für einen anderen Mac wird ein weiteres Objekt unter `hardware_profiles` angelegt und nur `hardware_profile` auf dessen Namen gesetzt. `--check` vergleicht den eingetragenen gemeinsamen Speicher auf macOS mit dem tatsächlich erkannten Wert. Providerspezifische `server_args` und `model_limits` im Hardwareprofil werden automatisch übernommen; direkte Werte im Provider bleiben als Fallback möglich. Fuer gecachte Hugging-Face-Modelle berechnet `--memory-plan` den KV-Cache pro Token aus der Modellarchitektur. Das zusaetzliche Kontextbudget wird auf 1024 Tokens abgerundet und durch `max_position_embeddings` begrenzt. Es ist eine Schaetzung, keine Garantie fuer stabilen Betrieb.

Mit `./VibeCode\ Workspace.command local --tune-memory` kann man den bei typischer Last beobachteten zusaetzlichen RAM-Spielraum in GiB, eine unangetastete Reserve und den beobachteten Speicherdruck eingeben. Nur bei gruenem Speicherdruck wird `Spielraum - Reserve` ins persoenliche Hardwareprofil geschrieben; standardmaessig nutzt die Rechnung davon 75 %. Alternativ: `--tune-memory 4 1 gruen`. Die Prompt-Cache-Grenze wird dabei bewusst nicht zusaetzlich erhoeht, um denselben RAM-Spielraum nicht doppelt einzuplanen. Nach dem naechsten Start Speicherdruck und Stabilitaet erneut pruefen.

Die vollständige Vorlage liegt in `local-ai.example.json`; `local-ai.schema.json` beschreibt die gültigen Felder.

Ein Providerprofil enthält die technischen Details:

```json
{
  "type": "mlx",
  "protocol": "openai-chat",
  "provider_id": "mlx",
  "name": "MLX (lokal)",
  "default_model": "XHToken/Spark-X2.5-4B",
  "host": "127.0.0.1",
  "port": 8000,
  "server_command": "~/Spark-MLX-LLM/.venv/bin/spark-mlx-server",
  "server_args": [],
  "health_path": "/health"
}
```

Die aktive `model`-ID ist frei wählbar: Spark, Gemma, Qwen oder jedes andere vom gewählten Provider unterstützte Modell. `default_model` merkt sich beim Wechsel lediglich die letzte Auswahl des jeweiligen Providers. Der vorkonfigurierte `spark-mlx-server` registriert zusätzlich die Spark-Architektur und reicht anschließend an den normalen MLX-LM-Server weiter; er kann daher auch reguläre MLX-LM-Modelle laden. Beim Wechsel prüft der Launcher `/v1/models`, damit das Framework niemals versehentlich auf das zuvor geladene Modell zeigt.

Das mitgelieferte Hardwareprofil `m2-max-32gb` nutzt fuer Spark 3 GiB beobachteten Zusatzspielraum mit 75 % Sicherheitsfaktor. Aus 36 Layern, 4 KV-Heads und 256 Head-Dimension ergeben sich bei 16-Bit-KV-Cache 147.456 Byte pro Token: Das konfiguriert 49.152 statt 32.768 Kontext-Tokens. MLX haelt nur den letzten Prompt-Cache und behaelt die separate 5-GB-Cache-Grenze. Zwei parallele Decodes verhindern, dass die kurze OpenCode-Titelgenerierung den Auftrag blockiert. Spark laeuft mit `enable_thinking: false`.

**Ollama: Kontext und Speicher (ohne feste Zahlen).** Für Ollama braucht es kein Hardwareprofil. Der Launcher erkennt den Arbeitsspeicher selbst (macOS und Linux) und leitet daraus für das gewählte Modell ein Kontext- und ein Ausgabelimit ab; es landet als `limit` in der OpenCode-Konfiguration. Erst damit kompaktiert OpenCode den Verlauf, und eine endlose Antwort wird abgeschnitten.

- **Kontext** = `(Speicher × 0,7 − Modellgröße) ÷ KV-Cache je Token`, auf 1024 abgerundet, mindestens 4096. Modellgröße (`/api/tags`) und KV-Cache (Schichten, KV-Köpfe, Head-Dimension aus `/api/show`) kommen vom Server. Fehlen dem Modell die KV-Kopf-Angaben (zum Beispiel bei MLX-Modellen), rechnet der Launcher vorsichtig mit 4:1 Gruppierung. Begrenzt wird der Wert zusätzlich durch das Modellmaximum und durch den Kontext, den der Server für das geladene Modell wirklich hält (`/api/ps`); dafür lädt der Launcher das Modell beim Start vor, was es ohnehin brauchen würde.
- **Ausgabe** = Kontext ÷ 8 in 1024er-Schritten, höchstens 8192.
- **Automatisch angewendet:** Ohne ausdrücklichen Kontext startet Ollama mit seinem VRAM-Standard (bei 25 GiB: 32.768), obwohl der Speicher mehr hergibt. Startet der Launcher Ollama selbst, prüft er nach dem Modell das Budget und startet den Server **einmal neu** mit `OLLAMA_CONTEXT_LENGTH` auf diesem Wert (rund 2 Sekunden). Agenten und Codex bekommen dieselbe Zahl. Ein gesetzter Wert gewinnt immer: `model_limits.context`, `server_env` mit `OLLAMA_CONTEXT_LENGTH` oder die Umgebungsvariable.
- **Warum 0,7 und nicht 0,75:** Gemessen auf einem Mac mit 32 GB und einem 24B-Modell lag der Kontext aus 0,75 (64.512) knapp zu hoch: Ollama hielt nur 39 von 41 Schichten auf der GPU und legte einen Teil des KV-Caches auf die CPU. Mit 0,7 (rund 54.000) bleibt alles auf der GPU; 57.344 passten noch. Liegt das Modell trotzdem nicht ganz auf der GPU, warnt der Launcher nach dem Laden. Dann `usable_fraction` senken oder `model_limits.context` setzen.
- `usable_fraction` und `kv_bytes_per_element` aus `memory_budget` (Hardwareprofil) ändern Anteil und KV-Genauigkeit. Ausdrücklich gesetzte `model_limits` (Hardwareprofil oder Provider) gewinnen immer; dann setzt der Launcher `OLLAMA_CONTEXT_LENGTH` auf `model_limits.context` und lädt nicht vor.
- Der Launcher startet `ollama serve` mit `OLLAMA_NUM_PARALLEL=1` und `OLLAMA_MAX_LOADED_MODELS=1` (Parallelität vervielfacht den KV-Cache, weitere Modelle den Gewichtsspeicher). Mit `server_env` (Hardwareprofil oder Provider, nur Namen `OLLAMA_*`) lässt sich das ändern oder ergänzen, zum Beispiel `{"OLLAMA_KEEP_ALIVE": "10m"}`. `OLLAMA_HOST` setzt der Launcher selbst.
- Das wirkt nur, wenn der Launcher den Server startet. Läuft Ollama schon (zum Beispiel die App), behält es seine Einstellungen; sind welche konfiguriert, weist der Launcher darauf hin. Auch ein bloßes `ollama list` startet die App.
- Der MLX-Runner (Modelle wie `gemma4:12b-mlx`) zeigt den Kontext in `ollama ps` an, begrenzt aber nichts: Ein Prompt mit 14.455 Tokens wurde trotz `OLLAMA_CONTEXT_LENGTH=8192` komplett verarbeitet, und sein KV-Cache wächst mit dem tatsächlichen Prompt: etwa 80 KB je Token bei einem einzelnen Prompt, in einer OpenCode-Sitzung mit mehreren zwischengespeicherten Präfixen über 250 KB je Token (`ollama ps` meldete rund 13 GiB bei etwa 22.000 Tokens). Das Limit im Agenten ist deshalb die Grenze, die hält; wo der Server mehr Kontext hält als die Rechnung erlaubt, hilft ein kleineres `usable_fraction`.
- Einen Swap-Regler gibt es auf macOS nicht. Entscheidend ist, dass Modell plus KV-Cache unter dem Metal-Limit bleiben (Ollama meldet auf einem 32-GB-Mac 25 GiB); darüber wird ausgelagert und alles langsam. Das Limit lässt sich mit `sudo sysctl iogpu.wired_limit_mb=…` bis zum Neustart anheben; der Launcher setzt es nicht.

Weitere MLX-, Ollama- oder kompatible API-Provider werden als zusätzliche Objekte unter `providers` eingetragen. Eigene Server können über ein `start_command`-Array ohne Shell-`eval` gestartet werden. In Argumenten sind `{provider}`, `{model}`, `{model_ref}` und `{base_url}` als Platzhalter verfügbar.

Frameworks liegen unabhängig davon unter `frameworks`. Dadurch kann derselbe Provider mit verschiedenen Clients kombiniert werden:

- `opencode` bekommt eine temporäre `OPENCODE_CONFIG_CONTENT`-Konfiguration, die `provider/model` enthält (kein `--model`-Flag;
  OpenCode 2.x kennt es nur bei `run`). Mit `--standalone` läuft ein privater Server, weil der Hintergrunddienst sonst die
  Konfiguration seines ersten Starts behielte.
  Mit Ollama entfällt die separate Anfrage für den Chattitel. OpenCode überspringt die globalen Skills aus
  `~/.agents/skills` und `~/.claude/skills`. Die Skills im ausgewählten Projekt unter `.agents/skills`, `.claude/skills`
  und `.opencode/skills` sowie die Projektregeln aus `AGENTS.md` bleiben verfügbar.
- `codex`: nutzt Ollama über die eingebauten `--oss --local-provider ollama`-Parameter. Andere Provider müssen die Responses API anbieten. Der Start schaltet die ChatGPT-Connectors (`features.apps`) nur für diesen Prozess ab und übergibt Codex die Kontextgrenze des Servers. Sonst hängt Codex die Tool-Schemas aller Connectors an jede Anfrage (gemessen rund 325.000 Token) und ein lokaler Server mit 32.768 Token Kontext lehnt sie ab.
- `continue`: startet die Continue-CLI (`cn`) mit `--config` auf eine bei jedem Start neu erzeugte `local-dev/.local-ai-state/continue-config.yaml` (Anbieter `openai` mit `apiBase`, Modell und `tool_use` für den Agent-Modus). Braucht eine OpenAI-Chat-kompatible API, also MLX und Ollama. Das globale `~/.continue/config.yaml` bleibt unberührt. Installation: `npm i -g @continuedev/cli`.
- `claude`: nutzt `ANTHROPIC_BASE_URL` und benötigt deshalb einen Anthropic-kompatiblen Provider oder einen entsprechenden Gateway.
- `generic`: bekommt standardisierte `OPENAI_*`- und `LOCAL_AI_*`-Umgebungsvariablen; Argumente können die Platzhalter verwenden.

## Abos und bestehende Konfigurationen

Der Launcher verändert weder `~/.config/opencode`, `~/.codex/config.toml`, `~/.continue/config.yaml` noch Claude-Code-Einstellungen oder gespeicherte Logins. Alle Provider-Overrides gelten ausschließlich für den gestarteten Unterprozess.

Das bedeutet: Normal gestartetes Codex, Continue oder Claude Code verwendet weiterhin das jeweilige Abo und die normale Anmeldung. Nur ein über diesen Alias gestarteter Client wird auf den ausgewählten lokalen Provider geroutet.

Claude Code kann einen normalen OpenAI-kompatiblen MLX-/Ollama-Endpunkt nicht direkt verwenden. Dafür ist eine Anthropic-kompatible API beziehungsweise ein Gateway nötig. Codex benötigt bei benutzerdefinierten APIs die Responses API; Ollama wird nativ unterstützt. Der Launcher ändert deine Auswahl niemals heimlich, sondern meldet eine technisch inkompatible Kombination vor dem Start verständlich.

Der Startbaum zeigt bei MLX die Modelle im Hugging-Face-Cache und markiert ein fehlendes Standardmodell. Bei Ollama zeigt er nur Modelle mit lokalem Manifest. Beim Start prüft der Launcher, ob der Anbieter bereit ist. CLIs ohne installierten Befehl oder mit inkompatiblem API-Protokoll werden angezeigt, aber nicht zur Auswahl gestellt.

Konfigurationen aus der ersten Version mit `active_source`, `active_framework` und `sources` werden beim nächsten Aufruf automatisch migriert. Dabei bleibt eine wiederherstellbare Sicherung als `local-ai.json.pre-v2.bak` erhalten; auch die bisherigen Modellwerte aller Provider werden als `default_model` übernommen.

## Befehle

| Befehl | Funktion |
|---|---|
| `./VibeCode\ Workspace.command local` | Toggle: starten und konfigurierte Apps schließen; erneut ausführen zum Stoppen und Wiederöffnen |
| `./VibeCode\ Workspace.command local --setup` | Profile, Modell und automatisch geschlossene Apps auswählen |
| `./VibeCode\ Workspace.command local --status` | Auswahl und API-Status anzeigen |
| `./VibeCode\ Workspace.command local --capabilities` | Baum mit Hostings, Modellen und CLI-Status anzeigen |
| `./VibeCode\ Workspace.command local --memory-plan` | KV-Cache und geplantes Kontextlimit anzeigen |
| `./VibeCode\ Workspace.command local --tune-memory` | Beobachteten RAM-Spielraum mit Sicherheitsreserve eintragen |
| `./VibeCode\ Workspace.command local --check` | Konfiguration, Programme und Kompatibilität prüfen |
| `./VibeCode\ Workspace.command local --start-only` | Nur den aktiven Provider starten |
| `./VibeCode\ Workspace.command local --stop` | Server stoppen und vom Launcher geschlossene Apps wieder öffnen |
| `./VibeCode\ Workspace.command local --config-path` | Pfad der lokalen Konfiguration anzeigen |

Ein Server, der außerhalb des Launchers gestartet wurde, wird von `--stop` absichtlich nicht beendet.

## Anforderungen

- macOS mit Zsh, `curl` und `jq`
- Für das MLX-Spark-Beispiel: `~/Spark-MLX-LLM/.venv/bin/spark-mlx-server`
- Für Ollama: `ollama`
- Je nach Framework: `opencode`, `codex`, `claude` oder `cn` (Continue)

Prüfen:

```zsh
./VibeCode\ Workspace.command local --check
```

Logs des Launchers und der von ihm gestarteten Server stehen in `local-dev/local-ai.log`.
