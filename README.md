# Veille JdR — Antre Rôlistes

Chaque matin, GitHub lit toutes les sources de `sources.yaml` et dépose les nouveautés dans
`digest/latest.md`. Vers midi, Claude lit ce fichier, le complète, le traduit et vous envoie le compte rendu.

- **Ajouter une source** : modifier `sources.yaml` (un bloc par source).
- **Écarter un jeu dont l'IA est avérée** : ajouter son nom dans `ia-averee.txt`.
- **Voir les sources en panne** : `digest/etat-des-sources.md`.
- **Lancer la veille à la main** : onglet *Actions* → *Veille JdR quotidienne* → *Run workflow*.
- **Anciennes veilles** : dossier `digest/archives/`.
- **Tester de nouveaux sites** : les ajouter dans `outils/candidats.yaml`, puis onglet *Actions* → *Découverte de sources* → *Run workflow*. Le résultat arrive dans `outils/decouverte-resultats.md`.
