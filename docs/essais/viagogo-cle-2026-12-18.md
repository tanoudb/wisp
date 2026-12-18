# Viagogo — page de billets `E-162353257` : la clé `identifiant` (`data-listing-id`) donne 0 doublon sur 10 ; le contrôle reste BLOQUÉ pour `date` et `lieu` obligatoires vides (18/12/2026)

Carte `t_8c353c16` (suite de `t_df119854`, `docs/essais/viagogo-billet-2026-12-18.md`). Mesure **hors ligne** sur
la page gardée du 18/12 (`ecosysteme-hermes/cache/viagogo-billet-2026-12-18/pages/003-essai-M7-www.viagogo.fr.html`,
244 019 o, aucun réseau), recette écrite à la main. Aucun seuil changé, aucune valeur devinée.

## 0. Protocole écrit avant la mesure

1. **Lire le code** : `qualite._cle_de` (`src/wisp/qualite.py`), `qualite.specs_de_recette`, et la clé d'une recette
   (`src/wisp/recettes.py`, `RegleEnregistrement.cle` et `Executeur.enregistrements`) ; vérifier ce que `plan.py` / la
   fabrique fait de la `cle` pour les méthodes automatiques (M1–M9).
2. **Écrire à la main** une recette (`docs/recettes.md`) pour la page de billets, hors dépôt : `similaires:
   a.ensemble_listingCard__root`, `titre` (`h3.bway-cjDPbm`), `date` (`css: time`), `prix` (`div.bway-jciJBV`,
   `format: nombre`), `lieu` (`css: .salle`), `identifiant` (`css: a.ensemble_listingCard__root`, `attribut:
   data-listing-id`), **`cle: [identifiant]`**, moteur `navigateur`.
3. **Mesurer hors ligne** (`pages_gardees.activer_rejeu` dans le processus, prises réseau non locales refusées par
   un gardien) : lignes, doublons, retenues, complétude, verdict ; puis comparer la même page sans `identifiant`
   (empreinte `titre, date, prix, lieu` : 1 doublon). Un changement isolé à la fois, mesuré avant/après.

## 1. Ce que dit le code : la clé d'une recette écrite à la main n'est pas celle de `plan.py`

- `qualite._cle_de(ligne, spec)` (`src/wisp/qualite.py:249`) : si la recette donne **`spec.cle`**, la clé est
  `tuple(ligne.get(nom) for nom in spec.cle)` ; si une valeur est vide (`_vide`), la clé est `None` (aucune ligne
  écartée pour doublon, mais la ligne ne peut pas servir de clé). Sans `spec.cle`, la clé est le champ `lien` s'il
  est lu, sinon l'empreinte JSON des champs **obligatoires** (`titre, date, prix, lieu` pour l'essai M7).
- `qualite.specs_de_recette(recette)` (`qualite.py:490`) : `spec.cle = tuple(regle.cle)` ; **tous les champs d'une
  recette sont obligatoires** (`SpecChamp(..., "texte")` avec `obligatoire` par défaut vrai).
- `reg.Executeur.enregistrements` (`src/wisp/recettes.py:1707`) : pour chaque bloc, `cle = tuple(donnees[nom] for
  nom in regle.cle)` ; une clé vide → **enregistrement ignoré**, alerte « enregistrement « billets » ignoré : clé
  « identifiant » sans valeur ». Le champ `identifiant` est lu par `Executeur._champ` (`recettes.py:1822-1831`) :
  `portee.contexte.elements(champ.css)` puis `cible.attribut(champ.attribut)` — `css` + `attribut` est déjà
  accepté par `Champ.coherent` (`recettes.py:247`).
- `plan.py` et `fabrique._cle_de` (`src/wisp/fabrique.py:294`) **ne décident de la clé que pour les méthodes
  automatiques** (M1–M9 : lien lu, sinon empreinte des champs obligatoires) : une recette écrite à la main ne passe
  pas par cette clé ; la sienne est celle de `RegleEnregistrement.cle`, lue par `recettes.Enregistrement` et par
  `qualite._cle_de`. Le format porte déjà `cle` (liste de noms de champs, obligatoire) : **aucun changement de
  contrat ni décision humaine pour la clé**.

## 2. La recette écrite à la main et la mesure

Recette hors dépôt (`/Volumes/ssd 1 to /ecosysteme-hermes/cache/viagogo-cle-2026-12-18/apres/recette.yaml`, même
texte que `essai/recette.yaml`, écrite avant la mesure) :

```yaml
recette: 1
nom: viagogo-billet
autorisation: "Essai hors ligne sur la page gardée du 18/12/2026 (échantillon de 5 lignes, robots.txt respecté)"
moteur: navigateur
hotes: [www.viagogo.fr]
rythme: libre
robots: {respecter: true}
depart:
  - {url: 'https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets/E-162353257', type: fiche}
pages:
  fiche:
    url: '^/Billets-de-concert/Pop-Rock/U2-Billets/E-162353257$'
    enregistrements:
      - collection: billets
        cle: [identifiant]
        similaires: 'a.ensemble_listingCard__root'
        champs:
          titre: {css: 'h3.bway-cjDPbm'}
          date: {css: 'time'}
          prix: {css: 'div.bway-jciJBV', format: nombre}
          lieu: {css: '.salle'}
          identifiant: {css: 'a.ensemble_listingCard__root', attribut: data-listing-id}
```

### 2.1 Avant le changement : le rejeu du moteur navigateur ne peut pas dire sa description

`recolte lancer` avec le rejeu activé (script hors dépôt `scratch/mesure_viagogo_cle.py`, prises réseau non
locales refusées) s'arrête **avant toute page** : `Erreur : 'DriverRejeu' object has no attribute 'name'`, code 1
(`avant.txt`). Cause : `demarrage` construit le `resume.json` avec `moteur.description()`
(`src/wisp/parcours/demarrage.py:169`), qui appelle `MoteurDriver.description()`
(`src/wisp/parcours/moteurs.py:139`) → `self.driver.name`, `self.driver.configuration()`,
`self.driver.versions()`. `DriverRejeu` (`src/wisp/navigateur.py:78`) n'avait que la surface de lecture (pas la
description), réservée à `DriverWisp` ; l'essai `wisp "<demande>" --rejouer-pages` ne l'appelait pas.

### 2.2 Le changement isolé (un seul) : la description du pilote de rejeu

`src/wisp/navigateur.py`, `DriverRejeu` :

- `name = "rejeu"` ;
- `configuration()` → `{"rejeu": True, "options": dict(self.options)}` (aucun navigateur, le HTML rendu gardé) ;
- `versions()` → `{}` (aucun navigateur lancé).

`resume.json` dit maintenant `moteur.nom = "navigateur"`, `pilote: "rejeu"`,
`configuration: {"rejeu": true, "options": {...}}`, `versions: {}` (`apres/sortie/passe-001/resume.json`).

### 2.3 Après le changement : la mesure hors ligne

Commande : `uv run python /Users/ethan/.hermes/profiles/core/cache/scratch/mesure_viagogo_cle.py apres` (le script
active `pages_gardees.activer_rejeu(<pages du 18/12>)` puis `wisp recolte lancer <recette> --sortie ... --robots` ;
`recolte lancer` n'a pas d'option `--rejouer-pages` : elle est sur `wisp "<demande>" ... --rejouer-pages`). Le
gardien des prises (`socket.socket.connect`) refuse toute adresse qui n'est pas `127.0.0.1`/`::1` : **aucune
connexion n'a été tentée**. `robots.txt` : 200, 504 règles, aucun `Crawl-delay`, lu depuis le dossier de rejeu
(`LecteurRobots._client` → `lire_rejeu` → `rejeu.trouver(url, moteur=ROBOTS)` ; le résumé le nomme `lecture:
réseau` par le même chemin `_depuis_le_reseau`, jamais une requête). `avant/après` :

| | avant (sans `DriverRejeu.name`) | après |
|---|---|---|
| `recolte lancer` hors ligne | code 1, `'DriverRejeu' object has no attribute 'name'` | 1 page (1 fiche), **10 billets**, 0 échec, 0 relocalisation, 0 interdite, 0,2 s |
| `resume.json` `moteur` | — | `nom: navigateur`, `pilote: rejeu`, `configuration.rejeu: true`, `versions: {}` |
| contrôle de qualité | (non atteint) | **BLOQUÉ** : `date` 0 %, `lieu` 0 % (obligatoires vides 10/10) ; **`doublons` 0** |
| lignes / retenues | — | 10 / 10 ; adresses écartées 0, douteuses 0, types 0 |
| complétude | — | `titre` 100 %, `prix` 100 %, `identifiant` 100 %, `date` 0 %, `lieu` 0 %, globale 60 % |

- **Verdict** : BLOQUÉ, mais **pas pour les doublons** : `billets.date : champ obligatoire vide sur 10 ligne(s)
  sur 10 (100.0%) : plus de 10%` et `billets.lieu : … (100.0%) : plus de 10%`. C'est le contrat actuel
  (`qualite.specs_de_recette` : « tous ses champs sont obligatoires »), inchangé ; une recette écrite à la main ne
  peut pas marquer un champ optionnel. Les données restent dans l'état (données non écrites, reprenables).
- **La clé** : 10 clés distinctes, celles des 10 cartes —
  `15175131250`, `15206049229`, `14603301889`, `15175135945`, `14522484764`, `14549121934`, `15148300199`,
  `14531391876`, `14546256457`, `14554966281`. Enregistrements dans l'état (`etat.sqlite3`) :
  `{"titre": "Section NA 18", "date": null, "prix": 91.0, "lieu": null, "identifiant": "15175131250"}`,
  `{"titre": "Section Box", "date": null, "prix": 115.0, "lieu": null, "identifiant": "15206049229"}`, …
  Les deux billets « Section NA 18 » à 91 € (rangées 19 et 21) restent **deux lignes** (`15175131250` et
  `15175135945`).
- **Sans `identifiant`** (même page, champs `titre, date, prix, lieu` seulement ; `SpecCollection` sans `cle`,
  `sonde_billet_qualite.py`, `avant-sans-cle.txt`) : `lignes` 10, **`doublons` 1**, `retenues` 9, 50 % →
  BLOQUÉ par `1 doublon(s) sur 10 lignes (10.0%)` (les deux « Section NA 18 » à 91 €). C'est la mesure de départ
  de `t_df119854`. Avec la clé : `doublons` 0.
- `extraire` seul (sans moteur, `mesure.json`) confirme : `conforme` vrai, 10 enregistrements, aucune alerte de
  lecture, `spec.cle = ('identifiant',)`, `doublons` 0.

## 3. Vérification

- `tests/test_recette_cle_attribut.py` : **3 verts** — la clé `[identifiant]` garde deux billets de même section
  et de même prix ; sans `identifiant` l'empreinte des champs obligatoires compte **1 doublon** ; un `identifiant`
  vide laisse la ligne de côté avec l'alerte `clé « identifiant » sans valeur`.
- `tests/test_pages_gardees.py` : **+1 vert** (`test_le_pilote_de_rejeu_dit_sa_description_sans_chrome`) — la
  description du moteur navigateur en rejeu dit `pilote: rejeu`, `configuration.rejeu: true`, `versions: {}`.
- Ciblés (`test_recette_cle_attribut.py test_pages_gardees.py test_bienici_bout_en_bout.py
  test_documents_decision.py test_appels_observes.py`) : **62 verts** (6,09 s).
- `uv run ruff check src tests`, `uv run ruff format --check src tests`, `uv run pyright` : 0 erreur, 499 fichiers
  formatés.
- Suite complète `-n 12` (temporaires sur le SSD, 13 min 31) : **3 996 passés, 0 échec**.

## 4. Ce qui ne change pas, et ce qui reste

- **Aucun seuil changé**, aucune valeur devinée : `data-listing-id` est l'identifiant de la carte (unique sur les
  10), `aria-label` porte « Section NA 18, Rangée 19, 91 € » (pas un titre de champ), `date` et `lieu` restent
  vides (aucun élément de la carte ne les porte).
- **Le verdict reste BLOQUÉ** pour `date` et `lieu` obligatoires vides (100 %) : la clé règle les doublons, pas
  les champs absents. Pour qu'une recette écrite à la main puisse dire un champ optionnel, il faudrait toucher le
  contrat des recettes (`obligatoire` dans `Champ`, `docs/recettes.md`, `qualite.specs_de_recette`) : une décision
  humaine séparée, non prise ici.
- `wisp recolte lancer` n'a pas d'option `--rejouer-pages` (contrairement à `wisp "<demande>" ...`) : la mesure
  hors ligne a activé `pages_gardees.activer_rejeu` dans un script hors dépôt ; le commentaire de
  `exemples/viagogo-api-post.yaml` qui citait `recolte lancer ... --rejouer-pages` est corrigé (il citait une
  option qui n'existe pas).
- Recette hors dépôt (jamais versionnée) :
  `/Volumes/ssd 1 to /ecosysteme-hermes/cache/viagogo-cle-2026-12-18/` — `essai/`, `apres/` (`recette.yaml`,
  `sortie/passe-001/{rapport.md,resume.json,qualite.csv}`), `avant.txt`, `apres.txt`, `avant-sans-cle.txt`,
  `mesure.json` ; scripts `scratch/mesure_viagogo_cle.py`, `sonde_billet_qualite.py`.

## 5. Fichiers et suite complète

- `src/wisp/navigateur.py` (`DriverRejeu.name`, `configuration()`, `versions()`).
- `tests/test_recette_cle_attribut.py` (3 tests), `tests/test_pages_gardees.py` (+1 test).
- `docs/recettes.md` (clé par `css` + `attribut`, tous les champs d'une recette obligatoires),
  `exemples/viagogo-api-post.yaml` (commentaire : `recolte lancer` sans `--rejouer-pages`).
- Rapport, journal `notes/ia/journal.md`, ligne `PROGRESSION.md`. Aucun `git push`.
- Suite complète `-n 12` (temporaires sur le SSD, 13 min 31) : **3 996 passés, 0 échec**.
