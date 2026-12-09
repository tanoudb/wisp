# Analyse du repli `rapide` → `stealthplex` → `navigateur` (worker C)

Date : 2026-12-09. Lecture seule de `parcours.py`, `escalade.py`, `moteur_stealthplex.py`.

> **État lu :** `escalade.py` était **en cours de modification** (non commité, +33/−7 contre `f8fcff8`, le worker A y
> intègre `stealthplex` ; les numéros de ligne ont bougé entre deux lectures). Ce rapport porte sur cette version de
> travail. `moteur_stealthplex.py` est non suivi. Le paquet `StealthPlex` n'est **pas installé** et n'est **pas** dans
> `pyproject.toml` : aujourd'hui `moteur_auto_de` construit encore la chaîne d'avant (`rapide` → `navigateur`).

## 1. Choix du moteur à chaque page

- `parcours.py` ne choisit pas de cran : `_lire_une` appelle `self.moteur.lire(...)` (avec `conditionnel`, `entetes`,
  `corps_post` ou `lire_borne` selon le cas) et rejoue seulement pannes réseau / 5xx / 429-503 avec `Retry-After`.
- Tout le choix est dans `MoteurAuto.lire` (`escalade.py`) :
  1. niveau de départ = `max(plancher, niveau du type de page)` (`_niveau_pour`) ;
  2. éventuellement relevé par le décideur appris / l'exploration (`_decision_de_depart`, filtré par
     `gardes.cran_permis`) ou par les règles de mémoire (`_partir_du_cran_conseille`), jamais vers le bas ;
  3. lecture, `blocage.juger` + `_verdict_avec_blocs` ;
  4. `refus_explicite` → jamais de montée ; `statuts_de_fin` → rendu tel quel ; sinon `_doit_monter` (verdict
     `bloque`/`defi`/`vide`, pas au dernier cran, pas de pénalité `trop_longue`) → `_monter` puis relecture de la
     même adresse au cran suivant.
- Le cran atteint est gardé : pour tout l'hôte (`_plancher`) dès qu'une protection est vue, sinon par type de page
  pour un `vide` (`_par_type_permis`, désormais entre le cran 0 et le premier navigateur).
- POST JSON et sitemap (`lire_borne`) : toujours `self._noms[0]` (`rapide`), jamais de montée.
- `parcours._alerte_escalade` arrête la passe sur `defi`/`bloque` au **dernier** cran.

## 2. Ce qui passe d'un cran à l'autre

| Élément | `rapide` → `stealthplex` | `stealthplex` → `navigateur` |
|---|---|---|
| Cookies | **Perdus.** `stealthplex` part avec `_cookies = {}` ; il n'a pas `recevoir_cookies` et `_ouvrir_a_la_place` ne verse des cookies qu'au cran `navigateur`. | Ceux de **`rapide`** (resté ouvert). Les cookies reçus par `stealthplex` (`self._cookies`) sont **jetés** : il n'expose pas `cookies()`. |
| En-têtes | `entetes_du_chrome_local()` : même base. Les **en-têtes de recette** (`entetes=`) et le **conditionnel** ne sont pas envoyés (pas d'`accepte_entetes`/`accepte_conditionnel`). | Chrome envoie les siens. |
| Empreinte TLS | `rapide` = curl_cffi `impersonate` Chrome. Sous-moteur 1 de `stealthplex` = **curl_cffi encore** (réglage d'impersonation inconnu, dépend de `create_engine`) ; sous-moteur 2 = `wreq` (autre empreinte). | Vrai Chrome. |
| Transport `nu`/`empreinte` | Non repris (`regler_transport` absent). | — |
| Paramètres ignorés | `sans_parametres` s'applique dès `niveau >= 1` : `stealthplex` relit **sans** le jeton déclaré ignoré (changement de comportement, plutôt voulu). | Idem. |
| Identité / IP | Pas d'identité ; même sortie réseau que `rapide`. | Le cran `navigateur-identite` garde son propre profil (inchangé). |

Conclusion : la continuité de visiteur n'est **pas** tenue sur le cran `stealthplex` (cookies absents, 2 à 3 empreintes
TLS différentes sur le même hôte en quelques secondes). C'est précisément ce que le commentaire de `_par_type_permis`
veut éviter (« mélanger HTTP et Chrome sur un hôte protégé fait reconnaître le visiteur »).

## 3. Gaspillage et blocages

1. **Bug : régression sur les pages à blocs rendus par JavaScript.** `rapide` lit une page `ok` sans blocs →
   `_verdict_avec_blocs` la passe en `vide` et note le type dans `_types_montes_pour_blocs` → montée vers
   `stealthplex`. `stealthplex` (pas de JS) rend aussi une page sans blocs → le type est déjà dans
   `_types_montes_pour_blocs` → classé `_types_vides_confirmes`, verdict `ok` rendu. **Le navigateur n'est jamais
   essayé** et le type est tenu pour vide pour toute la passe. Avant, `rapide` → `navigateur` direct.
2. **Débit contourné.** Une lecture `stealthplex` peut faire **2 requêtes** (curl_cffi puis wreq) pour un seul
   `DebitHote.attendre` / `noter` et une seule tentative en mémoire. Les compteurs `lectures_par_niveau` sous-comptent.
3. **`defi` inutilement relayé.** Un défi JS (Turnstile, etc.) ne peut pas passer avec un client HTTP : sur `defi`,
   le cran `stealthplex` coûte 1 à 2 requêtes de plus sur un hôte déjà méfiant avant d'arriver au navigateur.
4. **Doublon curl_cffi.** Le sous-moteur 1 refait en gros la requête de `rapide`, sans ses cookies : forte chance
   d'avoir le même verdict. Seul `wreq` apporte quelque chose.
5. **Recettes à en-têtes.** Une page qui exige des en-têtes de recette (API) sera `bloque`/`vide` au cran
   `stealthplex` par construction : montée gaspillée.
6. **Ouverture qui échoue.** Paquet présent mais aucun sous-moteur installé → `ouvrir()` lève `RuntimeError` dans
   `_monter` : l'exception sort de `lire`, `_lire_une` la rejoue comme une panne réseau (2 essais) puis échoue au lieu
   de sauter au navigateur. `MoteurStealthplex` n'a pas de sonde `indisponible()` pour `_crans_ouvrables`.
7. **Ressources.** `rapide` reste ouvert à côté du navigateur après `stealthplex` (voulu pour les cookies) : sans gravité.
8. **Tests dépendants de l'environnement.** Si `StealthPlex` est installé, `moteur_auto_de` a 3-4 crans :
   `test_escalade.py` l.214, 310, 318 (`crans == ["rapide", "navigateur"…]`) échoueront.

## 4. Tests

Existants (liés) : `test_escalade.py`, `test_auto_cookies.py`, `test_auto_montee_sans_jeton.py`,
`test_auto_identite_commune.py`, `test_blocs_attendus.py`, `test_niveau_par_type.py`, `test_defis.py`. Aucun test ne
mentionne `stealthplex`.

À ajouter (faux crans, sans réseau) :
- chaîne `[rapide, stealthplex, navigateur]` : page sans blocs JS → doit **atteindre `navigateur`** (bug 1) ;
- cookies : `rapide` → `stealthplex` reçoit les cookies ; `stealthplex` → `navigateur` passe les cookies **fusionnés** ;
- débit : une lecture `stealthplex` à 2 sous-requêtes attend/note le débit 2 fois ;
- `defi` au cran `rapide` → saute `stealthplex` (si recommandation 2 retenue) ;
- `ouvrir()` de `stealthplex` en échec → montée directe au navigateur, sans exception ;
- `moteur_auto_de` avec `MoteurStealthplex.manque` forcé à `None` puis à un texte : chaînes attendues ;
- POST / sitemap : toujours `rapide` même avec `stealthplex` présent ;
- en-têtes de recette : pas de montée vers `stealthplex` pour un type qui en déclare (ou envoi des en-têtes).

## Recommandation

Ne pas activer `stealthplex` tel quel. Minimum avant activation :
1. **Corriger le bug 1** : ne compter « monté pour blocs » qu'à l'arrivée sur un cran qui exécute du JS (ou faire
   sauter `stealthplex` sur un `vide` venu des blocs).
2. **Ne passer par `stealthplex` que sur `bloque`** (refus HTTP non explicite) ; `defi` et `vide` vont directement au
   navigateur.
3. **Cookies** : `recevoir_cookies` + `cookies()` sur `MoteurStealthplex`, et fusion vers le navigateur.
4. **Débit** : un `attendre`/`noter` par sous-requête (passer le débit au moteur, ou ne garder que `wreq`).
5. Retirer `curl_cffi` des sous-moteurs par défaut (doublon de `rapide`) ; ajouter une sonde `indisponible()`.
6. Déclarer la dépendance dans `pyproject.toml` (avec accord) et rendre les tests de chaîne indépendants de
   l'environnement.
