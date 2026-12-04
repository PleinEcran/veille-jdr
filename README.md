# Veille JdR — Antre Rôlistes

Chaque matin, GitHub lit toutes les sources de `sources.yaml` et dépose les nouveautés dans
`digest/latest.md`. Vers midi, Claude trie et traduit ce fichier, rédige un post par info et dépose le
résultat sur la branche `veille-claude` (`veille.json`). Le workflow n8n « Veille JdR · 1 » l'importe dans
la table **Veille JdR** ; les lignes cochées « publier » deviennent des brouillons Postiz (workflow « Veille JdR · 2 »)
à valider dans Postiz.

- **Ajouter une source** : modifier `sources.yaml` (un bloc par source).
- **Écarter un jeu dont l'IA est avérée** : ajouter son nom dans `ia-averee.txt`.
- **Écarter les messages hors sujet d'un forum** : option `exclure` (liste de motifs sur le titre) dans `sources.yaml`.
- **Voir les sources en panne** : `digest/etat-des-sources.md`.
- **Lancer la veille à la main** : onglet *Actions* → *Veille JdR quotidienne* → *Run workflow*.
- **Anciennes veilles** : dossier `digest/archives/`.
- **Tester de nouveaux sites** : les ajouter dans `outils/candidats.yaml`, puis onglet *Actions* → *Découverte de sources* → *Run workflow*. Le résultat arrive dans `outils/decouverte-resultats.md`.
