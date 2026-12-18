# Viagogo — le clic « Afficher plus » (`restGrid-see-more`), seconde lecture : encore la variante numérotée, aucun clic joué (18/12/2026, core, carte `t_6d4f7626`)

Suite de `t_4d51fcfb` (`docs/essais/viagogo-clic-plus-2026-12-18.md` § 3) : la page d'événements
`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets` est servie en **deux variantes** —
pagination numérotée (`restGrid-N`, « Page suivante ») ou « Afficher plus »
(`button[data-testid="restGrid-see-more"]`). La carte demandait de relire la page **une fois** et, si la
variante « Afficher plus » est servie, de jouer le clic par `lire_charge` avec
`{"cliquer": 'button[data-testid="restGrid-see-more"]', "element": "li.performerEventGridListItem__listItem", "lots_max": 3}`
(le chemin de `fabrique._chargement_prouve`).

**Mesuré (18/12 22:53) : la page reçue est de nouveau la variante numérotée** — 9 cartes, aucun
`button[data-testid="restGrid-see-more"]`, cinq boutons numérotés (`restGrid-1` à `restGrid-4`, puis
`restGrid-` suivi de `10`), « Page suivante » 1 présente. La sonde a refusé le clic avant de le tenter
(`PiloteJournal.cliquer` → `cliquer_refuse`, aucun appel à `DriverWisp.cliquer`). Aucun lot, aucun clic
joué, aucune carte de suite : la condition de la carte (« si la variante « Afficher plus » est servie »)
n'est pas remplie. Aucun seuil ni code changé, aucune valeur devinée.

## 1. Gardes et lecture (une page, Chrome M7)

```text
robots : 200, 13 594 o, source réseau, sortie direct, Crawl-delay aucun, chemin permis
cible  : www.viagogo.fr, origine ligne de commande, autorisation écrite
WISP_PROXY=http://192.168.1.201:8888
lire_charge : {"cliquer": button[data-testid="restGrid-see-more"],
               "element": "li.performerEventGridListItem__listItem", "lots_max": 3}
```

| | mesure |
|---|---|
| statut | **200**, `text/html; charset=utf-8`, `server: CloudFront` |
| taille | **234 782 o** (page rendue gardée) |
| durée de la passe | 20,7 s (lecture du moteur : 18,1 s : `goto` 1,3 s, interaction 16,7 s) |
| défi | **aucun** (ni CAPTCHA ni DataDome, statut 200), `defi: false` |
| adresse finale | la même adresse (aucune redirection) |
| cartes `li.performerEventGridListItem__listItem` | **9** (`h3` : « U2 » ×9) |
| `button[data-testid="restGrid-see-more"]` | **0** (actif 0) |
| boutons numérotés (`button[data-testid^="restGrid-"]` hors see-more) | **5** : `restGrid-1`, `restGrid-2`, `restGrid-3`, `restGrid-4`, puis la page 10 (`restGrid-` suivi de `10`) |
| `button[aria-label="Page suivante"]` | **1** |
| `button[aria-label="Page précédente"]` | **1** |
| `attentes` du moteur | vide (aucun sélecteur attendu) |

## 2. Ce que `lire_charge` a joué (journal du pilote)

| instant | geste | cartes | bouton | résultat |
|---|---|---|---|---|
| 20,53 s | `compter` (cartes) | **9** | **0** | `bouton_actif` 0 |
| 20,58 s | `cliquer` (bouton « Afficher plus ») | 9 | 0 | **refusé avant clic** : `see_more` 0, `numeros` 5, `suivante` 1, `precedente` 1 |

`moteur.chargements` (une ligne, écrite par `MoteurNavigateur._apres_navigation`) :

| clé | valeur |
|---|---|
| `lots` | **0** |
| `avant` | **9** |
| `elements` | **9** |
| `arret` | « le bouton n'est plus là » |
| `secondes` | 0,0 |
| `type` | `essai` |

**Réponses à la carte :**

- **combien de cartes par lot** : aucun lot (0 clic, 9 → 9) ;
- **combien en tout** : **9 cartes** sur la page reçue ;
- **le bouton reste-t-il après un lot** : il n'était pas là avant tout lot (`restGrid-see-more` 0), donc aucune question de survie après un lot ; le test n'a pas été joué ;
- **`lots_max` (3) atteint** : non, 0 lot joué.

## 3. Ce qui reste non mesuré

- **Le clic « Afficher plus » lui-même** : il n'a pas été joué (bouton absent de la page reçue), comme le 18/12 à 18:04.
- **La variante numérotée** n'a pas été suivie (aucun clic sur « Page suivante » : la carte ne le demandait pas).
- **La cause de la variante servie** (déploiement, A/B, cache d'edge) n'est pas mesurée. Trois lectures publiques à des heures
  différentes (14:25, 18:04 et 22:50) ont reçu la variante numérotée ; celle de 15:17 avait reçu « Afficher plus ». La
  formulation « deux variantes qui alternent à chaque lecture » n'est **pas confirmée** par ces trois mesures : la variante
  « Afficher plus » reste rare ou liée à un état non identifié. Aucune relance en boucle (une page = une lecture), et aucune
  carte de suite pour le clic : la condition de la carte n'est pas remplie.

## 4. Ce qui n'est pas fait

- Aucun code, aucun seuil, aucune recette changés : `bouton._selecteur_de`, `fabrique._chargement_prouve`,
  `plan.dresser_plan`, `recettes.Chargement` inchangés ; aucune valeur devinée.
- **Aucune carte « essai le clic » créée** : la condition (« si la variante « Afficher plus » est servie ») n'est pas remplie.
- Aucune carte « Décision humaine » créée ni modifiée ; aucun défi contourné.

## 5. Fichiers et vérification

- `docs/essais/viagogo-clic-plus-2-2026-12-18.md` (ce rapport), `notes/ia/journal.md` (entrée datée),
  `PROGRESSION.md` de l'écosystème (une ligne).
- Hors dépôt (SSD, non gardés) : `ecosysteme-hermes/cache/viagogo-clic-plus-2-2026-12-18/` —
  `sonde_clic_plus.py`, `sonde.json`, `sonde.txt`, `apres-clic.html` (page reçue, 234 782 o).
- Changement de documentation seule : `uv run python -m pytest tests/test_documents_decision.py -q` → **11 passés**
  (0,40 s) ; `uv run ruff check src tests` → **0 erreur** ; `uv run ruff format --check src tests` → **501 fichiers
  déjà formatés**.
