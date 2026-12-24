#!/bin/zsh
set -euo pipefail

# Eine reguläre VSIX-Installation registriert die Erweiterung auch dann wieder,
# wenn VS Code sie zuvor in .obsolete als deinstalliert markiert hat.
EDITOR_CLI="${1:?Editor-CLI fehlt}"
EXTENSION_DIR="${0:A:h}"
PACKAGE_DIR="$(mktemp -d)"
trap '/bin/rm -rf "$PACKAGE_DIR"' EXIT

mkdir -p "$PACKAGE_DIR/extension"
/bin/cp "$EXTENSION_DIR"/{package.json,extension.js,sidebar-settings.js,dictation.js,mobile-preview.js,mobile-projects.js,mobile-dashboard.js,mobile-dashboard.html} "$PACKAGE_DIR/extension/"
# Der Bereich „Einstellungen“ ruft die App auf; ihr Ort steht nur im installierten Paket.
print -r -- "${EXTENSION_DIR:h:h:h}/VibeCode Workspace.command" > "$PACKAGE_DIR/extension/app-path"
/bin/cp "$EXTENSION_DIR/[Content_Types].xml" "$EXTENSION_DIR/extension.vsixmanifest" "$PACKAGE_DIR/"
(
  cd "$PACKAGE_DIR"
  /usr/bin/zip -q -r "$PACKAGE_DIR/vibecode-workspace.vsix" \
    extension '[Content_Types].xml' extension.vsixmanifest
)
"$EDITOR_CLI" --install-extension "$PACKAGE_DIR/vibecode-workspace.vsix" --force
