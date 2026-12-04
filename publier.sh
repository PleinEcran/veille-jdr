#!/usr/bin/env bash
# Vérifie puis publie veille.json (dans ce dossier) sur la branche veille-claude.
# Le workflow n8n « Veille JdR · 1 · Import des infos » lit ce fichier chaque heure de 13 h à 21 h.
# Usage (depuis un clone de la branche veille-claude) : bash publier.sh
set -euo pipefail
cd "$(dirname "$0")"
python3 -I - veille.json <<'PY'
import json, re, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(d.get("date", ""))), "champ date (AAAA-MM-JJ) manquant"
items = d.get("items")
assert isinstance(items, list) and items, "liste items vide"
for i, it in enumerate(items, 1):
    for k in ("titre", "resume", "post", "lien", "source", "langue", "rubrique"):
        assert str(it.get(k, "")).strip(), f"info {i} : champ « {k} » vide"
    assert str(it["lien"]).startswith("http"), f"info {i} : lien invalide"
    assert re.fullmatch(r"[A-Z]{3}", it["langue"]), f"info {i} : langue attendue sur 3 lettres majuscules"
    assert "http" not in it["post"], f"info {i} : le post ne doit pas contenir de lien (n8n l'ajoute)"
    if len(it["post"]) > 240:
        print(f"attention : info {i}, post de {len(it['post'])} caractères (sera coupé pour Bluesky)")
print(f"OK : {len(items)} infos du {d['date']}")
PY
git add veille.json
if git diff --cached --quiet; then echo "Rien de nouveau à publier."; exit 0; fi
git -c user.name="veille-jdr (Claude)" -c user.email="veille-jdr@users.noreply.github.com" \
  commit -q -m "Veille traduite du $(date +%F)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push -q origin veille-claude
echo "Publié : n8n l'importera dans l'heure (entre 13 h et 21 h)."
