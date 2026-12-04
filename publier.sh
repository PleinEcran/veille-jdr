#!/usr/bin/env bash
# Vérifie puis publie veille.json (dans ce dossier) sur la branche veille-claude.
# Le workflow n8n « Veille JdR · 1 · Import des infos » lit ce fichier chaque heure de 13 h à 21 h.
# Usage (depuis un clone de la branche veille-claude) : bash publier.sh
set -euo pipefail
cd "$(dirname "$0")"
python3 -I - veille.json <<'PY'
import json, re, sys
from datetime import datetime
from zoneinfo import ZoneInfo
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except json.JSONDecodeError as e:
    sys.exit(f"JSON invalide ligne {e.lineno}, colonne {e.colno} : {e.msg} (guillemet droit non échappé ?)")
jour = datetime.now(ZoneInfo("Europe/Paris")).strftime("%Y-%m-%d")
RUB = {"À la une", "Éditeurs", "Financements", "France", "Sorties boutique", "International", "Communauté"}
u16 = lambda s: len(s.encode("utf-16-le")) // 2
def propre(u):
    u = re.sub(r"#.*$", "", u.strip()); base, _, q = u.partition("?")
    q = "&".join(p for p in q.split("&") if p and not re.match(r"(utm_|fbclid|gclid|mc_)", p, re.I))
    return base + ("?" + q if q else "")
err, vus = [], set()
if d.get("date") != jour: err.append(f"« date » doit valoir {jour}")
items = d.get("items") or []
if not items: err.append("liste items vide (jour sans info : ne pas lancer publier.sh)")
for i, it in enumerate(items, 1):
    for k in ("titre", "resume", "post", "lien", "source", "langue", "rubrique", "date"):
        if not str(it.get(k, "")).strip(): err.append(f"info {i} : champ {k} vide")
    lien = propre(str(it.get("lien", ""))); cle = re.sub(r"^https?://(www\.)?", "", lien.lower()).rstrip("/")
    p = str(it.get("post", ""))
    if not lien.startswith("http"): err.append(f"info {i} : lien invalide")
    if "news.google.com" in lien: err.append(f"info {i} : lien Google Actualités, mettre le lien de l'article")
    if cle in vus: err.append(f"info {i} : même lien qu'une autre info (n8n n'en garderait qu'une)")
    vus.add(cle)
    if it.get("rubrique") not in RUB: err.append(f"info {i} : rubrique inconnue « {it.get('rubrique')} »")
    if not re.fullmatch(r"[A-Z]{3}", str(it.get("langue", ""))): err.append(f"info {i} : langue sur 3 lettres majuscules")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(it.get("date", ""))): err.append(f"info {i} : date AAAA-MM-JJ")
    if "http" in p: err.append(f"info {i} : pas de lien dans le post (n8n l'ajoute)")
    if "#JdR" not in p: err.append(f"info {i} : #JdR manquant dans le post")
    if u16(p) > 200: err.append(f"info {i} : post de {u16(p)} caractères, 200 maximum")
if err: sys.exit("\n".join(err[:15]))
print(f"OK : {len(items)} infos du {d['date']}")
PY
git add veille.json
if git diff --cached --quiet; then echo "Rien de nouveau à publier."; exit 0; fi
git -c user.name="veille-jdr (Claude)" -c user.email="veille-jdr@users.noreply.github.com" \
  commit -q -m "Veille traduite du $(TZ=Europe/Paris date +%F)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push -q origin veille-claude
echo "Publié : n8n l'importera dans l'heure (entre 13 h et 21 h)."
