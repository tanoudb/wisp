# Wisp prêt à servir : les critères (06/12/2026)

Wisp est **prêt à servir** quand chaque ligne ci-dessous est vraie et prouvée (commande, chiffre ou commit). Ces critères sont
écrits avant le travail. On ne les assouplit pas en route ; un critère changé se barre ici, avec la raison.

| # | Critère | Preuve attendue | État |
|---|---|---|---|
| 1 | **Petites annonces de bout en bout** : liste puis fiches (description et prix justes), une borne (`--pages-max`, `--essai`) ne laisse jamais une ligne à moitié, contrôle de qualité des deux niveaux, réparation d'une fiche qui change | bancs locaux `nextdata_*` à ≥ 90 / 95 / 95 %, tests | tenu le 06/12 : faux site 100 / 100 / 100 %, description et prix justes, `--pages-max` puis `reprendre` complet ; suite 2 791 réussis ; débit égal avant et après (26,6 et 30,8 pages/s contre 27,7 et 25,4) |
| 2 | **La boucle se souvient** (étape 8) : une 2ᵉ commande sur le même site et la même forme d'adresse repart de la méthode gagnante, après une courte vérification ; réparation ou plan complet si elle échoue | 2ᵉ passe plus rapide à qualité égale sur le banc des sites d'entraînement ; test d'un site qui change | tenu le 06/12 : banc 12 cas sur 12, la 2ᵉ passe part de la mémoire (vérification passée), mêmes valeurs, qualité égale ; 32,4 s → 17,9 s au total (−45 %), jusqu'à −67 % (web-scraping.dev) ; deux cas d'une seule requête (pays, oscars) à égalité, sans perte ; site qui change : réparée ou plan complet, données justes ; suite 2 821 réussis (`docs/essais/sites-reels-2026-12-06.md`) |
| 3 | **Fiable** : suite complète verte deux fois de suite, aucun test intermittent connu | deux sorties `pytest` complètes | tenu le 06/12 : suite complète 2 867 réussis, 0 échec, deux fois de suite (19 min 16 s et 18 min 31 s), commit `25c22b4` ; `test_plafond_hote` rendu sûr sous charge |
| 4 | **Rapide et juste sur les sites d'entraînement** | `scripts/banc_sites_reels.py` code 0, débit ≥ 80 % du client nu | tenu le 06/12 : banc code 0 sur la version finale, débit 100 % du client nu, 1 000 livres sur 1 000 ; débit comparé en alternance avant et après la mémoire des méthodes : 88 et 91 % contre 90 et 89 % (machine calme) |
| 5 | **S'installe depuis zéro** : clone neuf, `uv tool install`, `wisp --help`, une extraction réelle sur un site d'entraînement, sans rien d'autre que le README | script `scripts/verifier_installation.sh`, code 0 | tenu le 06/12 : `bash scripts/verifier_installation.sh` code 0 (7 étapes, 20 livres sur 20) ; installation éditable (le clone doit rester, voir questions ouvertes) |
| 6 | **Tourne sur un serveur Linux** : image Docker (chemin HTTP et Chrome), mêmes cas du banc dans le conteneur | `docker build` puis banc dans le conteneur, code 0, taille de l'image | tenu le 06/12 : image 1,62 Go (cible 1,5 Go manquée, cause dans `docs/serveur.md`), `tini` en processus 1, `scripts/banc_conteneur.sh` code 0 |
| 7 | **Essais réels prêts à rejouer** : une commande lance les essais réels de l'audit et range les traces au format lu pour les corrections | ~~`scripts/rejouer_essais.sh`~~ `scripts/rejouer_essais.py` (un script Python se teste de bout en bout) et `docs/essais/a-rejouer.md` | tenu le 06/12 : `scripts/rejouer_essais.py --a-blanc` liste les 7 essais ; jamais lancé sur les vrais sites par la coordination (c'est l’équipe qui rejoue) |

**Verdict du 06/12/2026 : les 7 critères sont tenus.** Contrôle final sur une même version : deux suites complètes vertes, banc des
sites d'entraînement code 0, installation depuis zéro code 0, image Docker reconstruite (1,62 Go) et banc du conteneur code 0.

Hors de ces critères, et dit tel quel : les preuves sur de vrais sites viennent des essais réels rejoués par l’équipe (critère 7
les prépare). **Premier rejeu par l’équipe, le 06/12 à 22 h 58 : 1 essai sur 7 tenu sur de vrais sites** (ewrc ; bienici, laforet,
foncia, iad, openfoodfacts et leboncoin non tenus, `outputs/essais-2026-12-06/bilan.md`). Aucune régression : les quatre sites
HTML échouaient de la même façon le 05/12 ; leboncoin répondait 200 le 05/12 et a répondu par un défi DataDome le 06/12. La section « Ce qui n'est pas vérifié » du README reste la liste honnête des limites.
