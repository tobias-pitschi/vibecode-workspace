# Den Mac vom iPhone oder iPad aus steuern

Technische Analyse vom 23. Dezember 2026 · Mac-Companion 0.28.0 (58) · mobile App 1.12 (71)

Wer unterwegs die Web-App aus `npm run dev` prüfen will, kann die
[Handy-Vorschau des Dev-Servers](../README.md#den-dev-server-unterwegs-am-handy-testen) nutzen.
Die folgende Analyse behandelt die Übertragung des gesamten Mac-Bildschirms.

**Der Workspace läuft auf dem Mac weiter.** Wer am Telefon ein Testergebnis im Terminal liest
und danach die lokale Vorschau im Browser prüft, wechselt zwischen zwei Fenstern auf
demselben Desktop. Dieser Ablauf braucht weder einen zweiten Checkout noch eine
öffentlich erreichbare Vorschau. Die Website hilft bei der Einrichtung. Den Bildschirm
überträgt der native Companion.

Für VibeCode ist die wichtigste Trennung die zwischen **Projektzugriff, Bildschirmansicht
und Eingaberecht**. Heute gibt die Workspace-Freigabe den Workspace-Namen und die
Projektpfade für Remote-SSH weiter. Die Bildschirmübertragung wäre eine neue Funktion.

## Wie die Sitzung zustande kommt

Der Ablauf folgt den Herstelleranleitungen zu WLAN, Monitorwechsel, Trackpad und VPN.
Im Web-Assistenten wurden zusätzlich beide Wege ab der Frage nach dem sichtbaren Bild
durchgespielt. Dabei wurde kein Gerät gekoppelt.

1. Am angemeldeten Mac die Bildschirmaufnahme erlauben, ein Display auswählen und die
   Freigabe starten. Die mobile App scannt den Code auf dem Mac. Für spätere Verbindungen
   lässt sich der gespeicherte Mac auswählen.
2. Zuerst das Bild prüfen. Ein zusätzlicher virtueller Bildschirm kann leer sein, obwohl
   die Übertragung funktioniert. Die Wahl eines anderen Monitors verändert die Ansicht.
   Erst eine eigene Fensteraktion verschiebt das Vordergrundfenster.
3. Für die reine Ansicht die Eingabe am Mac deaktivieren. Für die Steuerung müssen sowohl
   die macOS-Bedienungshilfen als auch die Eingabe für das gekoppelte Gerät erlaubt sein.
   Ein Tipp ins Bild trifft die gewählte Position. Ein Tipp auf das Trackpad klickt an
   der aktuellen Zeigerposition.
4. Unterwegs kann derselbe Mac über Tailscale oder ein eigenes VPN erreichbar sein.
   Nach einem Neustart muss am Mac wieder eine Benutzersitzung bestehen.

## Was im Mac-Programm steckt

Das Bild ändert sich, wenn ein Test eine neue Zeile ausgibt. Bewegt sich danach nur
der Zeiger, könnten dessen Position und Form separat übertragen werden. Dafür sprechen
eigene Swift-Typen für Videobilder, Zeigerzustand und Zeigerform. Das Diagramm zeigt
dieses Modell. Es lässt offen, wie viele Netzwerkverbindungen die App dafür nutzt.

```mermaid
flowchart TB
    C["Mac-Display"] --> V["Bildkodierung"]
    V -->|Video| M["iPhone oder iPad"]
    P["Mauszeiger"] -->|Form und Position| M
    M -->|Bild bestätigt| V
    M -->|Touch und Tastatur| G{"Eingabe erlaubt?"}
    G -->|Ja| E["Mac steuern"]
    G -->|Nein| A["Nur ansehen"]
```

| Aufgabe | Statischer Befund | Was sich daraus ableiten lässt |
|---|---|---|
| Bildquelle | ScreenCaptureKit mit `SCShareableContent`, `SCContentFilter` und `SCStream` sowie das Feld `MacScreenCapture.viewport` | Aufnahme und sichtbarer Ausschnitt sind getrennt modelliert. |
| Bildformat | Die App importiert `VTCompressionSessionCreate` und `VTCompressionSessionEncodeFrameWithOutputHandler` aus VideoToolbox. Es gibt ein HEVC-Profil und eigene JPEG-Felder in `CaptureOutput`. | HEVC und Einzelbilder sind vorgesehen. Wann der Companion zwischen ihnen wechselt, bleibt offen. |
| Verzögerung | `VideoRateControl` enthält unter anderem `target`, `applied`, `linkRate` und `lateAckRate`. Die Bildzustellung führt ein Bytebudget und unbestätigte Bilder. | Der Sender kann die Rate an Rückmeldungen anpassen. Eine feste Bildrate oder konkrete Schwelle lässt sich daraus nicht bestimmen. |
| Mauszeiger | `MacCursorStream` verwaltet Form und Position. `HeldPointerController` kennt einen ausstehenden Loslassvorgang. | Zeigeränderungen können unabhängig von einem neuen Vollbild beschrieben werden. |
| Eingabe | `AXIsProcessTrusted`, `CGEventCreateKeyboardEvent`, `CGEventCreateMouseEvent`, `CGEventCreateScrollWheelEvent2` und `CGEventPost` | Das passt zur systemweiten Steuerung mit separater Berechtigungsprüfung. |
| Anzeige | `CGVirtualDisplay`, `MacWindowMover` und `WindowFrameMemory` | Ein Display erzeugen, die Ansicht wechseln und ein Fenster verschieben sind verschiedene Aufgaben. |
| Verbindung | Bonjour-Deklaration im App-Manifest, `NWListener.start` und `NWConnection.send` sowie `receive` | Es gibt einen nativen Netzwerkpfad. Die Importliste allein belegt kein bestimmtes Bildschirmprotokoll. |
| Ton | `AudioHardwareCreateProcessTap`, Opus-Encoder, Puffer für Laufzeitschwankungen und ein eigener Mikrofontreiber | Mac-Ton und Mikrofon laufen in entgegengesetzte Richtungen. Diktat liefert Text. Für das virtuelle Mikrofon sieht die Anleitung eine separate Installation vor. |

## Was die Website tatsächlich macht

Der Seitenkopf zeigt vorbereitete Videos. `motion.js` wechselt zwischen zwei
Videoelementen und kann bei reduzierter Bewegung oder Datensparmodus Standbilder
verwenden. Der Einrichtungsdialog in `skills/skills.js` liest aus `skills/setup.mjs`
die Antworten und den jeweils nächsten Schritt. Er kann einen gültigen Verlauf aus
`sessionStorage` wiederherstellen.

Eine Auswertung der statischen Schritttabelle ergab **50 erreichbare Schritte und
150 Antwortmöglichkeiten**. Von jedem Schritt führt mindestens ein Weg zu einem der
beiden Abschlüsse `viewOnly` oder `done`. Die Wahl „verbunden“ im Dialog ist eine
Antwort des Nutzers. Sie bestätigt keine echte Verbindung.

| Eingabe im Browser | Beobachtetes Ergebnis | REA-Beleg |
|---|---|---|
| Einrichtung starten | Fünf mögliche Ausgangssituationen | `ev_dfd4452bda7c` |
| Code vorhanden → Verbindung im Dialog bestätigt → nur ansehen | Anleitung zum Abschalten der Eingabe am Mac | `ev_0d3dbceb81d5` |
| Derselbe Weg → Steuerung testen, bei 390 × 844 Pixeln | Anleitung zum Klick auf ein Mac-Menü | `ev_190f3517e8de` |
| `?companion=0.27.0` | Beide Hauptlinks wählen 0.27.3 (57) für dieselbe mobile Version | `ev_27e39ca43d0f` |
| `?companion=0.27.0-54` | Beide Hauptlinks bleiben auf dem exakten Build 54 | `ev_f1b126e2d7d5` |
| `?companion=0.0.0` | Der Downloadbereich verlangt eine Auswahl. Der Link im Seitenkopf zeigt weiter auf 0.28.0 (58). | `ev_0d0a4996169a` |

Die Abweichung im letzten Fall erklärt sich aus `app.js`. Fehlt ein Treffer, entfernt
die Seite das Ziel am Downloadknopf. Den Link im Seitenkopf überschreibt sie nur,
wenn ein neues Ziel vorliegt. So bleibt dort der ursprüngliche Link aus dem HTML stehen.
Geprüft wurden die Linkziele, ohne die älteren Pakete herunterzuladen.

## Konsequenzen für VibeCode

| Vorhandene Funktion | Grenze für eine mögliche Erweiterung |
|---|---|
| [`share_set` und `share_session`](remote.py) veröffentlichen den Workspace-Namen und lokale Pfade. [`clean_session` und `shared`](../workspaces/remote-hosts.py) verarbeiten die Liste. | Eine Projektfreigabe darf weder ein Bild übertragen noch Eingaben erlauben. |
| [`codex_toggle`](remote.py) startet oder beendet über „Mobil“ die Codex-App. `control_attached` schränkt das Menü über SSH ein. | Eine Bildschirmfreigabe braucht einen eigenen, am Mac sichtbaren Start und Stopp. |
| [`wake_state` und `tailscale_info`](../core/vibecode.py) melden den Betriebszustand. [`tailscale_watch`](remote.py) prüft Lebenszeichen von Editorfenstern. | Hat VibeCode Tailscale selbst gestartet, kann es nach Schließen des letzten Fensters die Verbindung trennen. Eine externe Bildschirmübertragung wird dabei nicht erfasst. |

### Erster Test für einen möglichen Prototyp

1. Am Mac ein einzelnes Terminalfenster zur Ansicht freigeben. Auf dem Telefon muss
   eine neue Ausgabe erscheinen, ohne dass ein Klick oder Tastendruck am Mac ankommt.
2. Zu einem anderen Fenster wechseln. Es darf nicht automatisch im Stream erscheinen.
3. Die Freigabe stoppen. Das letzte Bild muss verschwinden, während Terminal, SSH und
   Wachhalten unverändert weiterlaufen. Den Test mit Schließen des Quellfensters wiederholen.

## Prüfbasis und Grenzen

Reverse Engineer Anything 6.10.1 hat das offizielle ZIP inventarisiert. Größe
(6.801.760 Bytes) und SHA-256 stimmen mit der veröffentlichten Release-Liste in
`config.js` überein. Das ist ein Abgleich mit der gleichen Quelle.

```text
0c62dea2e787f79cfc07aa8da942856502977bfd6eee54509ed43f6e3d9e303b
```

Die folgenden Kürzel sind eindeutige Präfixe der Evidence-IDs im lokalen REA-Export.
Der Export enthält lokale Pfade und gehört nicht ins Repository.

| Prüfung | REA-Belege |
|---|---|
| ZIP und Apple-Bundles | `inspect_artifact` · `ev_0da0927814ec`, `project_apple_application_graph` · `ev_1ff331b1fbc7` |
| App-Manifest und Mindestversion macOS 26.0 | `inspect_plist` · `ev_49658c1a860d` |
| Universal-Binary, Apple Silicon und Intel | `list_architectures` · `ev_de00e5cd26d1`, `inspect_macho` · `ev_3a630d9f3ce1` und `ev_f2ae6b1795ed` |
| Netzwerkfunktionen und Mikrofon | `demangle_swift` · `ev_8bf33f8f0148`, Treiber-Manifest · `ev_cddab45c762c`, Treiber-Binary · `ev_a44bb7618fa4` |
| Sieben ausgewählte Skripte und sechs Browserläufe | `analyze_javascript_application` · `ev_8f6ee9129b4a`, `capture_browser_scenario` · siehe Tabelle oben |

### Prüfung wiederholen

1. Das zur mobilen Version passende ZIP anhand von `config.js` auswählen und die
   Prüfsumme abgleichen. Mit `open_binary` öffnen und das Inventar aus
   `inspect_artifact` an `project_apple_application_graph` übergeben.
2. Im entpackten App-Bundle mit `open_bundle_resources` und `inspect_plist` die beiden
   Manifeste prüfen. Hauptdatei und Treiber einzeln mit `open_binary` und
   `inspect_macho` lesen. Für Intel wurde die mit `lipo -thin x86_64` extrahierte Datei
   byteweise mit dem von `list_architectures` gemeldeten Bereich verglichen.
3. Für die Website `config.js`, `app.js`, `motion.js`, `navigation.js`, `walkthroughs.js`,
   `skills/skills.js` und `skills/setup.mjs` als lokalen Verzeichnisbaum analysieren.
   Die sechs Fälle aus der Tabelle jeweils in einem frischen Chromium-Profil prüfen.
   Die Versionsfälle benötigen nur die beiden Linkziele und den angezeigten Hinweis.

Ergänzend wurden die Swift-Typen und Feldnamen aus den Mach-O-Abschnitten
`__swift5_types`, `__swift5_fieldmd` und `__swift5_reflstr` gelesen. Bei 20 ausgewählten
Typen stimmten die Feldnamen auf beiden Architekturen überein. Die Zahl der Schritte
stammt aus dem Syntaxbaum der Schritttabelle. REA konnte alle sieben Skripte parsen,
ihre Semantik nur teilweise auflösen. Auch die Importliste kann unvollständig sein.

**Offen bleiben** das Verhalten der mobilen App zur Laufzeit, die tatsächlich gewählte
Bildqualität, die Verzögerung und die Rechte nach erneutem Verbinden. Weder der
Companion noch der Treiber wurden gestartet. Es gab keinen Test mit einem iPhone
oder iPad und keine Prüfung der Transportabsicherung.
