"""Veille JdR d'Antre Rôlistes.

Lit chaque jour les flux de sources.yaml, garde les nouveautés (36 dernières heures,
jamais vues avant), et écrit :
  - digest/latest.md               : le résumé du jour, lu par Claude
  - digest/archives/AAAA-MM-JJ.md  : une copie datée
  - digest/etat-des-sources.md     : les sources qui ont marché ou échoué
  - data/deja-vus.json             : la mémoire des articles déjà donnés
"""

import calendar
import hashlib
import html
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser
import requests
import yaml

RACINE = Path(__file__).resolve().parent
FENETRE = timedelta(hours=36)      # âge maximum d'un article
OUBLI = timedelta(days=21)          # durée de la mémoire des déjà-vus
MAX_PAR_SOURCE = 15                 # plafond par défaut par source
LONGUEUR_RESUME = 320
AGENT = "Mozilla/5.0 (compatible; VeilleJdR-AntreRolistes/1.0; +https://github.com)"

MOTS_JDR = [
    "jdr", "jeu de rôle", "jeux de rôle", "jeu de role", "rôliste", "roliste",
    "ttrpg", "tabletop rpg", "tabletop role", "roleplaying game", "role-playing game",
    "rpg sourcebook", "pen & paper", "pen&paper", "pen-and-paper", "pen and paper",
    "rollenspiel", "juego de rol", "juegos de rol", "gioco di ruolo", "giochi di ruolo", "gdr",
    "dungeons & dragons", "d&d", "cthulhu", "delta green", "vampire", "pathfinder",
    "daggerheart", "osr", "scénario", "scenario", "sourcebook", "supplément", "quickstart",
    "kickstarter", "backerkit", "gamefound", "ulule", "crowdfunding", "financement participatif",
]
MOTS_JEU_VIDEO = ["video game", "videogame", "jeu vidéo", "jeux vidéo", "videospiel", "videojuego",
                  "ps5", "xbox", "nintendo switch", "steam deck", "playstation"]
MOTS_IA = ["ai-generated", "ai generated", "generative ai", "gen ai", "genai", "midjourney",
           "stable diffusion", "généré par ia", "générée par ia", "générés par ia", "ia générative",
           "intelligence artificielle", "ki-generiert", "generado por ia", "generata con ia"]


def nettoyer(texte):
    texte = re.sub(r"<[^>]+>", " ", texte or "")
    texte = html.unescape(texte)
    return re.sub(r"\s+", " ", texte).strip()


def couper(texte, n=LONGUEUR_RESUME):
    if len(texte) <= n:
        return texte
    return texte[:n].rsplit(" ", 1)[0] + "…"


def parle_de_jdr(texte):
    t = texte.lower()
    fort = any(m in t for m in MOTS_JDR)
    if not fort and re.search(r"\brpg\b", t):
        fort = not any(m in t for m in MOTS_JEU_VIDEO)
    return fort


def date_article(entree):
    for cle in ("published_parsed", "updated_parsed"):
        st = entree.get(cle)
        if st:
            return datetime.fromtimestamp(calendar.timegm(st), tz=timezone.utc)
    return None


def identifiant(entree):
    base = entree.get("id") or entree.get("link") or entree.get("title", "")
    return hashlib.sha1(base.strip().lower().encode("utf-8")).hexdigest()[:16]


def lire_source(source):
    try:
        r = requests.get(source["url"], headers={"User-Agent": AGENT}, timeout=25)
        if r.status_code != 200:
            return source, None, f"refusé (code {r.status_code})"
        flux = feedparser.parse(r.content)
        if flux.bozo and not flux.entries:
            return source, None, "flux illisible"
        return source, flux.entries, f"ok ({len(flux.entries)} éléments)"
    except Exception as e:  # réseau, délai dépassé…
        return source, None, f"erreur : {type(e).__name__}"


def charger_liste_ia():
    fichier = RACINE / "ia-averee.txt"
    if not fichier.exists():
        return []
    lignes = fichier.read_text(encoding="utf-8").splitlines()
    return [l.strip().lower() for l in lignes if l.strip() and not l.startswith("#")]


def main(entrees_test=None):
    maintenant = datetime.now(timezone.utc)
    sources = [s for s in yaml.safe_load((RACINE / "sources.yaml").read_text(encoding="utf-8"))
               if s.get("actif", True)]

    fichier_vus = RACINE / "data" / "deja-vus.json"
    vus = json.loads(fichier_vus.read_text(encoding="utf-8")) if fichier_vus.exists() else {}
    premier_passage = not vus
    vus = {k: v for k, v in vus.items()
           if maintenant - datetime.fromisoformat(v) < OUBLI}

    ia_averee = charger_liste_ia()

    if entrees_test is not None:
        resultats = entrees_test
    else:
        with ThreadPoolExecutor(max_workers=12) as pool:
            resultats = list(pool.map(lire_source, sources))

    articles, etat = [], []
    for source, entrees, statut in resultats:
        gardes = 0
        for e in entrees or []:
            if gardes >= source.get("max", MAX_PAR_SOURCE):
                break
            ident = identifiant(e)
            if ident in vus:
                continue
            quand = date_article(e)
            if quand is None and premier_passage:
                continue
            if quand is not None and maintenant - quand > FENETRE:
                continue
            titre = nettoyer(e.get("title", "(sans titre)"))
            resume = nettoyer(e.get("summary") or e.get("description") or "")
            texte = f"{titre} {resume}".lower()
            if source.get("filtre") and not parle_de_jdr(texte):
                continue
            if any(m in texte or m in (e.get("link") or "").lower() for m in ia_averee):
                vus[ident] = maintenant.isoformat()
                continue
            vus[ident] = maintenant.isoformat()
            gardes += 1
            articles.append({
                "titre": titre,
                "resume": couper(resume) if resume and resume != titre else "",
                "lien": e.get("link", ""),
                "date": quand.strftime("%d/%m %H:%M") if quand else "date inconnue",
                "source": source["nom"],
                "langue": source.get("langue", "?"),
                "rubrique": source.get("rubrique", "international"),
                "mention_ia": any(m in texte for m in MOTS_IA),
            })
        etat.append((source["nom"], statut, gardes))

    ecrire(maintenant, articles, etat)
    fichier_vus.parent.mkdir(exist_ok=True)
    fichier_vus.write_text(json.dumps(vus, indent=0, ensure_ascii=False), encoding="utf-8")
    print(f"{len(articles)} nouveaux articles, {sum(1 for _, s, _ in etat if s.startswith('ok'))}"
          f"/{len(etat)} sources lues")


RUBRIQUES = [
    ("editeurs", "Annonces des éditeurs"),
    ("financements", "Financements participatifs"),
    ("sorties-fr", "France : sorties et actualités"),
    ("international", "Actualités internationales"),
    ("reseaux", "Réseaux sociaux (Bluesky, Mastodon)"),
    ("communaute", "Communauté (Reddit)"),
]


def ecrire(maintenant, articles, etat):
    jour = maintenant.astimezone(timezone(timedelta(hours=1))).strftime("%Y-%m-%d")
    lignes = [f"# Veille JdR brute du {jour}", "",
              f"{len(articles)} nouveaux éléments. Résumés dans la langue d'origine : à traduire. "
              "⚠IA = le texte mentionne l'IA (à vérifier : peut être une annonce « sans IA »).", ""]
    for cle, titre_rubrique in RUBRIQUES:
        lot = [a for a in articles if a["rubrique"] == cle]
        if not lot:
            continue
        lignes += [f"## {titre_rubrique} ({len(lot)})", ""]
        for a in lot:
            alerte = " ⚠IA" if a["mention_ia"] else ""
            lignes.append(f"- **{a['titre']}**{alerte} — {a['source']} [{a['langue']}], {a['date']}")
            if a["resume"]:
                lignes.append(f"  {a['resume']}")
            lignes.append(f"  {a['lien']}")
        lignes.append("")
    texte = "\n".join(lignes)

    dossier = RACINE / "digest"
    (dossier / "archives").mkdir(parents=True, exist_ok=True)
    (dossier / "latest.md").write_text(texte, encoding="utf-8")
    (dossier / "archives" / f"{jour}.md").write_text(texte, encoding="utf-8")

    rapport = [f"# État des sources ({jour})", "", "| Source | État | Gardés |", "|---|---|---|"]
    rapport += [f"| {nom} | {statut} | {n} |" for nom, statut, n in etat]
    (dossier / "etat-des-sources.md").write_text("\n".join(rapport) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
