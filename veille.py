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
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urldefrag, urljoin

import feedparser
import requests
import yaml

RACINE = Path(__file__).resolve().parent
FENETRE = timedelta(hours=36)      # âge maximum d'un article
OUBLI = timedelta(days=21)          # durée de la mémoire des déjà-vus
MAX_PAR_SOURCE = 15                 # plafond par défaut par source
LONGUEUR_RESUME = 240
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
MOTS_JEU_VIDEO = ["video game", "videogame", "jeu vidéo", "jeux vidéo", "jeu video", "videospiel",
                  "videojuego", "videogioco", "videogiochi", "ps5", "ps4", "xbox", "nintendo", "switch 2",
                  "steam", "playstation", "game pass", "early access", "accès anticipé", "mmorpg",
                  "jeuxonline", "remaster", "console", "geforce", "nvidia", "pc"]
# Mode « strict » (Google Actualités) : il faut un marqueur clair de JdR sur table.
MOTS_JDR_STRICT = [
    "jdr", "jeu de rôle", "jeux de rôle", "rôliste", "roliste", "ttrpg", "tabletop",
    "pen & paper", "pen&paper", "pen-and-paper", "pen and paper", "rol de mesa", "juego de rol",
    "juegos de rol", "gioco di ruolo", "giochi di ruolo", "gdr", "dungeons & dragons",
    "dungeons and dragons", "d&d", "pathfinder", "cthulhu", "delta green", "larp", "grandeur nature",
]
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


def contient(texte, mots):
    return any(re.search(r"(?<![\w])" + re.escape(m) + r"(?![\w])", texte) for m in mots)


def parle_de_jdr(texte, mode=True, mots=None):
    t = texte.lower()
    jeu_video = contient(t, MOTS_JEU_VIDEO)
    if mots:                       # liste de mots propre à la source
        return contient(t, mots) and not jeu_video
    if mode == "strict":
        return contient(t, MOTS_JDR_STRICT) and not jeu_video
    fort = contient(t, MOTS_JDR)
    if not fort and re.search(r"\brpg\b", t):
        fort = not jeu_video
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


TITRES_GENERIQUES = {"lire l'article", "lire la suite", "en savoir plus", "voir", "voir le produit",
                     "aperçu rapide", "ajouter au panier", "plus d'infos", "read more", "suite"}


class _Liens(HTMLParser):
    """Relève chaque lien d'une page avec les textes qui le décrivent (texte, title, alt)."""

    def __init__(self):
        super().__init__()
        self.liens = {}
        self._courant = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self._courant = a["href"]
            self.liens.setdefault(self._courant, [])
            if a.get("title"):
                self.liens[self._courant].append(a["title"])
        elif tag == "img" and self._courant and a.get("alt"):
            self.liens[self._courant].append(a["alt"])

    def handle_endtag(self, tag):
        if tag == "a":
            self._courant = None

    def handle_data(self, data):
        if self._courant and data.strip():
            self.liens[self._courant].append(data.strip())


def extraire_liens(page_html, url_page, motif):
    """Pour les sites sans flux RSS : liste les liens de la page qui correspondent à `motif`."""
    lecteur = _Liens()
    lecteur.feed(page_html)
    sortie, vus = [], set()
    for href, textes in lecteur.liens.items():
        lien = urldefrag(urljoin(url_page, href))[0]
        cle = lien.split("?")[0].rstrip("/")
        if cle in vus or cle == url_page.split("?")[0].rstrip("/") or not re.search(motif, lien):
            continue
        titres = [nettoyer(t) for t in textes]
        titres = [t for t in titres if len(t) >= 12 and t.lower() not in TITRES_GENERIQUES]
        if not titres:
            continue
        vus.add(cle)
        sortie.append({"id": lien, "link": lien, "title": max(titres, key=len), "summary": ""})
    return sortie


def lire_source(source):
    try:
        r = requests.get(source["url"], headers={"User-Agent": AGENT}, timeout=25)
        if r.status_code != 200:
            return source, None, f"refusé (code {r.status_code})"
        if source.get("type") == "html":
            liens = extraire_liens(r.text, r.url, source.get("motif_lien", "."))
            if not liens:
                return source, None, "page illisible (aucun lien trouvé)"
            return source, liens, f"ok ({len(liens)} éléments)"
        flux = feedparser.parse(r.content)
        if flux.bozo and not flux.entries:
            return source, None, "flux illisible"
        return source, flux.entries, f"ok ({len(flux.entries)} éléments)"
    except Exception as e:  # réseau, délai dépassé…
        return source, None, f"erreur : {type(e).__name__}"


def resoudre_liens_google(articles):
    """Remplace les liens news.google.com par l'adresse réelle de l'article (un seul appel groupé).
    En cas d'échec, les liens restent tels quels : rien ne casse."""
    cibles = [a for a in articles if "news.google.com/" in a["lien"]]
    if not cibles:
        return
    try:
        from googlenewsdecoder import gnewsdecoder
        resultats = gnewsdecoder([a["lien"] for a in cibles], interval=1, timeout=10)
        bons = 0
        for a, r in zip(cibles, resultats):
            if r.get("success") and r.get("decoded_url"):
                a["lien"] = r["decoded_url"]
                bons += 1
        print(f"Liens Google Actualités résolus : {bons}/{len(cibles)}")
    except Exception as e:  # réseau, changement côté Google…
        print(f"Liens Google Actualités non résolus ({type(e).__name__})")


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
        n = {"vus": 0, "vieux": 0, "hors-sujet": 0, "ia": 0, "plafond": 0}
        for e in entrees or []:
            ident = identifiant(e)
            if ident in vus:
                n["vus"] += 1
                continue
            quand = date_article(e)
            fenetre = timedelta(hours=source.get("fenetre_h", 36))
            if (quand is None and premier_passage) or (quand and maintenant - quand > fenetre):
                n["vieux"] += 1
                continue
            resume = nettoyer(e.get("summary") or e.get("description") or "")
            titre = nettoyer(e.get("title") or "") or couper(resume, 110) or "(sans titre)"
            if any(re.search(m, titre, re.I) for m in source.get("exclure", [])):
                n["hors-sujet"] += 1
                continue
            texte = f"{titre} {resume}".lower()
            if source.get("filtre") and not parle_de_jdr(texte, source["filtre"], source.get("mots")):
                n["hors-sujet"] += 1
                continue
            if any(m in texte or m in (e.get("link") or "").lower() for m in ia_averee):
                vus[ident] = maintenant.isoformat()
                n["ia"] += 1
                continue
            if gardes >= source.get("max", MAX_PAR_SOURCE):
                n["plafond"] += 1
                continue
            vus[ident] = maintenant.isoformat()
            gardes += 1
            articles.append({
                "titre": titre,
                "resume": couper(resume) if resume and not titre.rstrip("…") in resume[:len(titre)] else "",
                "lien": e.get("link", ""),
                "date": quand.strftime("%d/%m %H:%M") if quand else "date inconnue",
                "source": source["nom"],
                "langue": source.get("langue", "?"),
                "rubrique": source.get("rubrique", "international"),
                "mention_ia": any(m in texte for m in MOTS_IA),
            })
        ecartes = ", ".join(f"{k} {v}" for k, v in n.items() if v)
        etat.append((source["nom"], statut, gardes, ecartes))

    resoudre_liens_google(articles)
    ecrire(maintenant, articles, etat)
    fichier_vus.parent.mkdir(exist_ok=True)
    fichier_vus.write_text(json.dumps(vus, indent=0, ensure_ascii=False), encoding="utf-8")
    print(f"{len(articles)} nouveaux articles, {sum(1 for e in etat if e[1].startswith('ok'))}"
          f"/{len(etat)} sources lues")


RUBRIQUES = [
    ("editeurs", "Annonces des éditeurs"),
    ("financements", "Financements participatifs"),
    ("sorties-fr", "France : sorties et actualités"),
    ("sorties-boutique", "Sorties boutique (Ludum, Philibert)"),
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

    rapport = [f"# État des sources ({jour})", "", "| Source | État | Gardés | Écartés |", "|---|---|---|---|"]
    rapport += [f"| {nom} | {statut} | {n} | {ec} |" for nom, statut, n, ec in etat]
    (dossier / "etat-des-sources.md").write_text("\n".join(rapport) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
