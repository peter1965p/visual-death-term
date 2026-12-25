#!/bin/sh
# Release bauen: sh scripts/release.sh 0.10.0 notizen.md
# Setzt voraus: VERSION steht schon in vdterm/__init__.py und ist committet. Tests brauchen PyQt6 + pyte: PYTHON=venv/bin/python sh scripts/release.sh 0.1.0 notizen.md
set -eu
cd "$(dirname "$0")/.."
V="$1"; NOTIZEN="$2"
grep -qx "VERSION = \"$V\"" vdterm/__init__.py || { echo "VERSION in vdterm/__init__.py ist nicht $V" >&2; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "Arbeitsverzeichnis ist nicht sauber" >&2; exit 1; }
QT_QPA_PLATFORM=offscreen "${PYTHON:-python3}" -W ignore -m unittest discover -s tests
D=$(mktemp -d); trap 'rm -rf "$D"' EXIT
git archive --format=tar.gz --prefix=VisualDeathTerm/ -o "$D/VisualDeathTerm-Linux.tar.gz" HEAD vdterm README.md requirements.txt
(cd "$D" && sha256sum VisualDeathTerm-Linux.tar.gz > SHA256SUMS.txt)
git tag "v$V"
git push -q origin HEAD "v$V"
gh release create "v$V" --title "Visual Death Term $V" --notes-file "$NOTIZEN" "$D/VisualDeathTerm-Linux.tar.gz" "$D/SHA256SUMS.txt"

# Versionsliste auf vd-downloads aktualisieren (die Programme lesen sie statt der GitHub-API)
sh "$HOME/Dev/visual-death/tools/versionen-veroeffentlichen.sh" || echo "Hinweis: Versionsliste nicht aktualisiert (sh ~/Dev/visual-death/tools/versionen-veroeffentlichen.sh nachholen)" >&2
