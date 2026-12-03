"""Découverte de sources : trouve et teste les flux RSS de sites candidats, et les comptes Bluesky.

Résultat dans outils/decouverte-resultats.md. Lancé à la main depuis l'onglet Actions.
"""

import calendar
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, quote

import feedparser
import requests
import yaml

ICI = Path(__file__).resolve().parent
AGENT = "Mozilla/5.0 (compatible; VeilleJdR-AntreRolistes/1.0)"
CHEMINS = ["feed/", "rss", "rss.xml", "feed.xml", "index.xml", "atom.xml",
           "blogs/news.atom", "blog/feed/", "fr/feed/", "news/feed/", "?feed=rss2"]
MAINTENANT = datetime.now(timezone.utc)


def recuperer(url):
    try:
        r = requests.get(url, headers={"User-Agent": AGENT}, timeout=20, allow_redirects=True)
        return r
    except Exception:
        return None


def tester_flux(url):
    r = recuperer(url)
    if r is None or r.status_code != 200:
        return None
    f = feedparser.parse(r.content)
    if not f.entries:
        return None
    dates = [e.get("published_parsed") or e.get("updated_parsed") for e in f.entries]
    dates = [datetime.fromtimestamp(calendar.timegm(d), tz=timezone.utc) for d in dates if d]
    recent = max(dates) if dates else None
    age = (MAINTENANT - recent).days if recent else None
    titre = f.feed.get("title", "")
    return {"url": url, "n": len(f.entries), "age_jours": age, "titre": titre}


def decouvrir_site(site):
    nom, accueil = site["nom"], site["url"]
    candidats = []
    r = recuperer(accueil)
    if r is not None and r.status_code == 200 and "html" in r.headers.get("content-type", ""):
        for lien in re.findall(r"<link[^>]+>", r.text, flags=re.I):
            if re.search(r"application/(rss|atom)\+xml", lien, re.I):
                m = re.search(r'href=["\']([^"\']+)', lien, re.I)
                if m:
                    candidats.append(urljoin(r.url, m.group(1)))
    etat_accueil = "injoignable" if r is None else f"code {r.status_code}"
    if r is not None and r.status_code == 200:
        etat_accueil = "ok"
    base = accueil if accueil.endswith("/") else accueil + "/"
    candidats += [urljoin(base, c) for c in CHEMINS]
    vus, trouves = set(), []
    for c in candidats:
        if c in vus or "comments" in c:
            continue
        vus.add(c)
        res = tester_flux(c)
        if res:
            trouves.append(res)
            if len(trouves) >= 2:
                break
    return {**site, "accueil": etat_accueil, "flux": trouves}


def chercher_bluesky(nom):
    url = ("https://public.api.bsky.app/xrpc/app.bsky.actor.searchActors?limit=3&q="
           + quote(nom))
    r = recuperer(url)
    if r is None or r.status_code != 200:
        return nom, f"erreur ({'injoignable' if r is None else r.status_code})"
    acteurs = r.json().get("actors", [])
    return nom, [(a["handle"], a.get("displayName", "")) for a in acteurs]


def main():
    liste = yaml.safe_load((ICI / "candidats.yaml").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=10) as pool:
        sites = list(pool.map(decouvrir_site, liste["sites"]))
        bsky = list(pool.map(chercher_bluesky, liste["bluesky"]))

    lignes = [f"# Découverte de sources ({MAINTENANT:%Y-%m-%d})", "", "## Sites", "",
              "| Site | Langue | Accueil | Flux trouvé | Articles | Dernier article |", "|---|---|---|---|---|---|"]
    for s in sites:
        if s["flux"]:
            for f in s["flux"][:1]:
                age = "?" if f["age_jours"] is None else f"il y a {f['age_jours']} j"
                lignes.append(f"| {s['nom']} | {s['langue']} | {s['accueil']} | {f['url']} | {f['n']} | {age} |")
        else:
            lignes.append(f"| {s['nom']} | {s['langue']} | {s['accueil']} | aucun | | |")
    lignes += ["", "## Comptes Bluesky (3 meilleurs résultats)", ""]
    for nom, res in bsky:
        if isinstance(res, str):
            lignes.append(f"- {nom} : {res}")
        else:
            lignes.append(f"- {nom} : " + " ; ".join(f"@{h} ({d})" for h, d in res) if res else f"- {nom} : rien")
    (ICI / "decouverte-resultats.md").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    print("\n".join(lignes))


if __name__ == "__main__":
    main()
