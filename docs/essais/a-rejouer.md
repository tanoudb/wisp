# Rejouer les essais réels

Les essais réels (les vrais sites de l'audit du 05/12/2026 et la recherche leboncoin) se rejouent d'une commande ; la
correction part ensuite des traces rangées, pas de commandes recopiées à la main.

## Rejouer

```bash
uv run python scripts/rejouer_essais.py --a-blanc          # affiche les commandes, ne lance et n'écrit rien
uv run python scripts/rejouer_essais.py                    # les sept essais
uv run python scripts/rejouer_essais.py laforet ewrc       # seulement ceux-là
```

`--a-blanc` d'abord : il montre, pour chaque essai, la commande exacte (`wisp "<demande>" <adresse> …`) et ce qui est
attendu. Les essais sont dans `scripts/essais_reels.yaml` : nom, demande, adresse, options, et le résultat attendu.
Les six premiers sont ceux du lot du 05/12 (`bienici`, `laforet`, `foncia`, `iad`, `openfoodfacts`, `ewrc`), le septième la
recherche `leboncoin`. Chaque essai est lancé avec `--essai` (la recette et les 5 premières lignes), `--oui` (aucune
question) et `--robots` (robots.txt respecté, comme le dit l'autorisation de la liste). `bienici` ajoute `--navigateur`.

Autres options : `--liste <fichier>` (une autre liste), `--date AAAA-MM-JJ`, `--racine-sortie <dossier>` (défaut : `outputs/`).
Code de sortie : `0` si tous les essais lancés sont tenus, `1` si l'un manque, `2` pour une erreur d'usage (liste invalide,
essai inconnu).

Un essai ne dure pas plus de `delai_s` (600 s par défaut dans la liste) : au-delà il est arrêté et noté « délai dépassé ».
Seules les adresses de la liste sont lues. Chaque essai est une passe, et la liste ne s'élargit pas sans décision.

## Où vont les traces

```text
outputs/essais-<date>/
  bilan.md                  le tableau : une ligne par essai
  <nom>/
    essai.json              le journal de la commande (écrit par wisp : demande, champs, méthodes essayées, arrêt)
    journal.txt             tout ce que la commande a affiché
    execution.json          commande, code, temps, méthode, part de chaque champ rempli, attendu, tenu, ce qui manque
    recette.yaml            la recette écrite (quand elle l'a été)
    essai/passe-001/        les 5 premières lignes (.jsonl, .csv, rapport.md, resume.json)
```

Un second lancement le même jour écrit dans `outputs/essais-<date>-2/` (puis `-3`…) : une récolte n'est jamais reprise par
erreur et les traces d'un lancement ne sont jamais écrasées. `outputs/` est ignoré par git.

## Lire le bilan

```text
| Essai | Attendu | Obtenu | Tenu |
| laforet | code 0 · méthode M4/M5/M6/M9 · titre, prix, ville, lien à 100 % · ≤ 120 s | code 1 · méthode — · … · 8.2 s | non tenu : code 1 au lieu de 0 ; … |
```

- **Attendu** : ce que la liste demande : le code de sortie, la méthode du plan qui convient (`M1` à `M9`, lue dans `essai.json`),
  les champs de la demande qui doivent être remplis dans 100 % des lignes lues, le temps maximal de la commande entière.
- **Obtenu** : ce qui a été mesuré : le code, la méthode retenue, la part de chaque champ attendu (sans ligne lue : 0 %),
  le nombre de lignes, le temps.
- **Tenu** : « tenu » seulement si les quatre le sont ; sinon « non tenu : » suivi de chaque manque (`code 1 au lieu de 0`,
  `champ prix à 60 %`, `méthode M6 hors de M4/M9`, `temps … au-delà de …`).

**Un attendu est un objectif, pas une mesure** : il dit ce qu'un Wisp prêt à servir doit tenir. Un essai « non tenu » n'est
pas une panne du script, c'est ce qu'il reste à corriger. Les méthodes listées sont larges tant que le site n'a pas été
essayé : on les resserre une fois la méthode réelle connue.

## Pour une correction

Partir de `<nom>/execution.json` (le résumé), puis de `<nom>/journal.txt` (le déroulé), puis de `<nom>/essai.json` (méthodes
essayées, avertissements, arrêt). Pour comprendre un arrêt avant la recette, `essai.json` porte la clé `arret` et le détail
de l'essai du plan. Ajouter un essai : une entrée dans `scripts/essais_reels.yaml` (un test lit la liste : `tests/test_rejouer_essais.py`).
