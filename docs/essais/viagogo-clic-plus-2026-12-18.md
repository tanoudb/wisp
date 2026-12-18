# Viagogo — le clic « Afficher plus » (`restGrid-see-more`) : la page reçue à 18:04 est la variante numérotée, aucun clic joué (18/12/2026, core, carte `t_4d51fcfb`)

Suite du cycle `t_b80d4b92` (`docs/essais/viagogo-pagination-2026-12-18.md`) : la page d'événements
`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets` est servie en **deux variantes** qui
alternent d'une lecture à l'autre (« Afficher plus » `button[data-testid="restGrid-see-more"]`, ou
pagination numérotée `restGrid-N` / « Page suivante »). La carte `t_a51047b6` (14:25) avait reçu la
variante numérotée ; la sonde du 15:17 avait reçu « Afficher plus » mais tentait « Page suivante ».

La carte demandait : **lecture publique d'UNE page avec Chrome** (`--essai --oui --robots --navigateur`,
autorisation, proxy local, `WISP_PROXY`), puis `lire_charge` avec
`{"cliquer": 'button[data-testid="restGrid-see-more"]', "element": "li.performerEventGridListItem__listItem", "lots_max": 3}`
(le même chemin que `fabrique._chargement_prouve`) ; si la page est la variante numérotée, le dire et
ne pas cliquer.

**Mesuré (18/12 18:04) : la page reçue est de nouveau la variante numérotée** — 9 cartes, aucun
`button[data-testid="restGrid-see-more"]`, cinq boutons numérotés, « Page suivante » 1 présente. La
sonde a refusé le clic avant de le tenter (`PiloteJournal.cliquer` → `cliquer_refuse`, aucun appel à
`DriverWisp.cliquer`). Aucun lot, aucun clic joué, aucune carte de suite : la condition de la carte
(« si le clic apporte des cartes ») n'est pas remplie. Aucun seuil ni code changé, aucune valeur devinée.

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
| taille | **236 014 o** (236 006 car.) |
| durée de la passe | 10,2 s |
| défi | **aucun** (ni CAPTCHA ni DataDome, statut 200) |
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
| 9,99 s | `compter` (cartes) | **9** | **0** | — |
| 10,04 s | `cliquer` (bouton « Afficher plus ») | 9 | 0 | **refusé avant clic** : `see_more` 0, `numeros` 5, `suivante` 1, `precedente` 1 |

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
- **le bouton reste-t-il après un lot** : il n'était pas là avant tout lot (`restGrid-see-more` 0) ;
- **`lots_max` (3) atteint** : non, 0 lot joué.

## 3. Ce qui reste non mesuré

- **Le clic « Afficher plus » lui-même** : il n'a pas été joué (bouton absent de la page reçue).
- **La variante numérotée** n'a pas été suivie (aucun clic sur « Page suivante » : la carte ne le
  demandait pas ; `sans_recette.lien_page_suivante` rend `None`, les boutons n'ont pas de `href`).
- **La cause de la variante servie** (déploiement, A/B, cache d'edge) n'est pas mesurée. Deux lectures
  publiques à des heures différentes (14:25 et 18:04) ont reçu la variante numérotée ; celle de 15:17
  avait reçu « Afficher plus ». Une carte ultérieure peut relire la page plus tard si la variante
  « Afficher plus » est servie : aucune relance en boucle aujourd'hui (une page = une lecture).

## 4. Ce qui n'est pas fait

- Aucun code, aucun seuil, aucune recette changés : `bouton._selecteur_de`, `fabrique._chargement_prouve`,
  `plan.dresser_plan`, `recettes.Chargement` inchangés ; aucune valeur devinée.
- **Aucune carte « essai le clic » créée** : la condition (« si le clic apporte des cartes ») n'est pas
  remplie, le clic n'a pas été joué.
- Aucune carte « Décision humaine » créée ni modifiée ; aucun défi contourné.

## 5. Fichiers et vérification

- `docs/essais/viagogo-clic-plus-2026-12-18.md` (ce rapport), `notes/ia/journal.md` (entrée datée),
  `PROGRESSION.md` de l'écosystème (une ligne).
- Hors dépôt (SSD, non gardés) : `ecosysteme-hermes/cache/viagogo-clic-plus-2026-12-18/` —
  `sonde_clic_plus.py`, `sonde.json`, `sonde.txt`, `apres-clic.html` (page reçue, 236 014 o).
- Changement de documentation seule : `uv run python -m pytest tests/test_documents_decision.py -q` (voir
  la sortie au journal) ; `ruff check` et `ruff format --check` sur `src` et `tests`.
