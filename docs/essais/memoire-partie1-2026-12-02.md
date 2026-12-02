# Essai : mémoire des sites, partie 1 — critère de fin (02/12/2026)

Document **écrit par `scripts/mesure_memoire.py`** à partir de la mesure ; les chiffres ne sont pas retouchés. Protocole et critère : `docs/ia/objectifs-et-metriques.md` § 2 (écrits avant la mesure).

## Conditions

- Commit mesuré : `864ec63b2530` ; document assemblé au commit `fb4d758e06bd` (même mesure, aucune passe relancée)
- Graine : 1 ; répétitions : 5 ; date : 2026-12-02T11:18:28
- Machine : Darwin 27.2.0 arm64, Python 3.12.15 ; Chrome réel (crans navigateur)
- Banc : faux site local à règles cachées (`tests/site_factice.py`, `/rc/`), vérité `liste` → `rapide`, `fiche` → `navigateur`, `zone` → `navigateur-identite`
- Chaque passe : état de récolte neuf, `--sans-cache`, sans incrémental, `--moteur auto --identite`, rythme libre ; une mémoire neuve par répétition (passe sans mémoire, passe d'apprentissage, passe `--cerveau`).
- Préparation : l'identité lit une page (sans mémoire), puis le site change de session (code 0).
- Lancements du script : 3 (`--par-lancement`, pour tenir chaque commande sous 10 minutes) ; une répétition ne s'étend jamais sur deux lancements, et chaque lancement vérifie que le commit et la graine n'ont pas changé.
- Données brutes : `outputs/essais/memoire-p1-graine1-20261202-111828/resultats.json` (dossier `outputs/`, non versionné).

## Mesures par répétition

| Rép. | Passe | Statut | M1 montées inutiles | M2 requêtes avant 1er enr. | M3 réussies (IC 95 %) | M4 requêtes | M4 octets | M4 secondes |
|---|---|---|---|---|---|---|---|---|
| 1 | sans mémoire | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 68.04 |
| 1 | apprentissage | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 59.61 |
| 1 | avec `--cerveau` | terminee | 0 | 2 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 10 | 4724 | 62.12 |
| 2 | sans mémoire | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 59.87 |
| 2 | apprentissage | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 69.66 |
| 2 | avec `--cerveau` | terminee | 0 | 2 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 10 | 4724 | 57.95 |
| 3 | sans mémoire | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 66.68 |
| 3 | apprentissage | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 58.6 |
| 3 | avec `--cerveau` | terminee | 0 | 2 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 10 | 4724 | 64.82 |
| 4 | sans mémoire | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 68.61 |
| 4 | apprentissage | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 74.1 |
| 4 | avec `--cerveau` | terminee | 0 | 2 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 10 | 4724 | 71.05 |
| 5 | sans mémoire | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 67.46 |
| 5 | apprentissage | terminee | 2 | 3 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 12 | 5563 | 58.42 |
| 5 | avec `--cerveau` | terminee | 0 | 2 | 10/10 = 100,0 % [72,2 % ; 100,0 %] | 10 | 4724 | 65.23 |

## Instantanés (ce que la passe `--cerveau` a lu)

| Rép. | Instantané | Épisodes | Empreinte |
|---|---|---|---|
| 1 | `apprentissage-1` | 12 | `sha256:7ccc85691f1c9663620a190fdb8fa69162fe17c7787c046a2c814cdb9c2fe3d7` |
| 2 | `apprentissage-2` | 12 | `sha256:9eccc7f02d19d2bdc415360cac2fb56e4d2ea2b5bdb1684f9241fa423b3d7f22` |
| 3 | `apprentissage-3` | 12 | `sha256:2ff00a0dd96e92164b15fc71d2a1c75a11d202327dee8831dd32b8638d187156` |
| 4 | `apprentissage-4` | 12 | `sha256:4612afbc58153560ef3e2d7878b9346cc5fb1b29e7f02e8222e7d8359345d564` |
| 5 | `apprentissage-5` | 12 | `sha256:ed44745837bfc6161cac8505a1beb4e8774c0d38f498bf7b6c0639b766fd2119` |

## M5 : récolte identique

| Rép. | Sans mémoire = avec `--cerveau` | Sans mémoire = vérité du site | Avec `--cerveau` = vérité du site |
|---|---|---|---|
| 1 | oui | oui | oui |
| 2 | oui | oui | oui |
| 3 | oui | oui | oui |
| 4 | oui | oui | oui |
| 5 | oui | oui | oui |

## Critère de fin

| Exigence (écrite avant la mesure) | Mesuré | Tenu |
|---|---|---|
| M1 = 0 avec mémoire sur chaque répétition, au moins 1 sans | sans : [2, 2, 2, 2, 2] ; avec : [0, 0, 0, 0, 0] | oui |
| M2 au moins 30 % plus bas (médiane) | médiane sans 3, avec 2 ; baisse 33,3 % | oui |
| M5 enregistrements identiques | identiques à chaque répétition | oui |
| Toutes les passes terminées | oui | oui |

**Critère TENU** sur ce banc (la ligne « tous les tests verts » du critère est vérifiée à part : voir la fin de ce document).

## Lecture et limites

- Ce banc est **synthétique** : un faux site dont la règle de chaque type de page est fixe et connue. Le résultat dit que les règles de mémoire suivent une règle stable d'un site ; il ne dit rien d'un site réel qui change, ni d'un autre type de blocage.
- M2 compte les requêtes de pages au site (`/rc/`), montées comprises ; `robots.txt` et le `favicon.ico` que Chrome demande de lui-même ne sont pas comptés.
- Les secondes (M4) dépendent du Chrome réel et de la machine : elles ne sont pas tirées par la graine.
- Aucun modèle appris : seules deux règles fixes lisent la mémoire (cran de départ, ralentissement).

## Notes ajoutées à la main (après la mesure)

- **M2 est juste au seuil.** La baisse de 33,3 % vient de nombres entiers petits (3 requêtes contre 2, identiques sur
  les 5 répétitions) : une requête de moins. Le critère est tenu, sans marge. Sur un site où la première page à
  enregistrement serait une `zone`, l'écart serait plus grand ; ce n'est pas mesuré ici.
- **M3 et l'intervalle.** 10 pages sur 10 réussies à chaque passe : l'intervalle de Wilson à 95 % reste large
  ([72,2 % ; 100 %]) parce que 10 pages, c'est peu.
- **M4.** Avec `--cerveau`, 10 requêtes au lieu de 12 et 4 724 octets au lieu de 5 563 par passe (les deux montées
  évitées). Les secondes ne baissent pas de façon nette : l'ouverture des navigateurs et le comportement humain après
  chaque page pèsent plus que deux requêtes locales.
- **Défaut trouvé par ce banc, corrigé avant la mesure.** Le premier essai à blanc (graine 99, non compté) a montré que
  la montée `navigateur` → `navigateur-identite` échouait toujours avec un vrai Chrome : le second navigateur s'ouvrait
  avant la fermeture du premier, ce que Playwright refuse dans un même fil. Corrigé dans `escalade.py` (commit
  `6504bac`, test `test_le_cran_quitte_est_ferme_avant_que_le_suivant_ne_s_ouvre`), puis mesuré.
- **Comparaison à la vérité corrigée après la mesure.** La première version du document disait « NON » à la conformité
  avec la vérité du site : le script comparait la clé gardée par l'état (`["REF-001"]`) à celle de la vérité
  (`REF-001`). Les valeurs étaient identiques. Le script a été corrigé (commit `fb4d758`) et le document réassemblé
  depuis les mesures gardées, sans relancer de passe ; M1 à M5 n'ont pas changé.
- **Tests.** Résultat de la suite complète : voir le compte rendu final de la partie 1 (`notes/ia/journal.md`,
  entrée du 02/12/2026).
