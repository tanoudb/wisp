# Partie 2 — Le modèle de décision de référence (bandit contextuel) : plan d'implémentation

> **Pour l'exécutant :** exécuter les tâches dans l'ordre, une à la fois ; cocher les cases `- [ ]` au fil de l'eau.
> Chaque tâche suit le même rythme : test qui échoue → code minimal → test qui passe → commit.

**But :** donner à Wisp un premier modèle de décision appris sur son expérience : un bandit contextuel (régression
logistique par action, échantillonnage de Thompson) qui choisit le cran de départ d'une page, le multiplicateur de délai
et le retrait anticipé d'une identité ; produit comme **candidat**, évalué hors ligne par un juge indépendant, activé
seulement par une commande, entouré de gardes qui ne le lisent jamais. Plus la collecte d'épisodes avec **exploration
journalisée** qui rend l'évaluation hors ligne possible (la partie 1 a montré : propension 1,0 partout, 7 couples
cas-action jamais vus, donc aucune politique estimable).

**Architecture (3 lignes).**
1. Des épisodes viennent d'un simulateur sans réseau (volume), du faux site HTTP à hôtes simulés (le vrai moteur, le vrai
   Chrome) et d'un import du laboratoire ; une politique d'exploration ε journalise la propension de chaque action.
2. Un paquet `wisp.ia` (bandit, jeux d'entraînement, estimateurs hors politique, ablations, critères, chargeur sûr) se
   branche sur l'interface du § 8 (prédiction → décision → gardes) par un `Decideur` ; `wisp.gardes` filtre après lui.
3. Un entraînement ne produit qu'un candidat dans le registre ; `wisp modele evaluer` le juge sur des hôtes et une
   période jamais vus ; `wisp modele activer` refuse sans verdict « passe » ; `wisp modele revenir` rétablit.

**Spec :** `docs/superpowers/specs/2026-12-02-ia-wisp-design.md` (version 3), § 5, § 6, § 8, § 9 ; acquis de la partie 1 :
`docs/memoire.md`, `docs/essais/memoire-partie1-reference-2026-12-02.md` (section D : couverture).
**Hors de ce plan :** modèle du monde (§ 10), encodeurs neuronaux (§ 8 bis), langage courant (§ 11), réseau de neurones.

**Ordre d'exécution :** 1 à 15 dans l'ordre. Les tâches 1 et 2 ne changent aucun comportement de Wisp.

## Contraintes globales (copiées de la conception)
- **Gardes hors de l'IA** (§ 6) : elles fixent la liste des actions permises *avant* le modèle et filtrent l'action
  choisie *après* ; aucun modèle ne les lit ni ne les modifie ; `wisp.gardes` n'importe ni `wisp.encodeurs` ni `wisp.ia`.
  Le modèle ne choisit qu'un multiplicateur de délai **≥ 1**, jamais un cran déjà refusé dans la passe, et peut seulement
  **avancer** le retrait d'une identité. Une garde terminale (refus 401/451/403 `bannissement`, budgets) prime sur
  l'exploration.
- **Interface stable** (§ 8) : le modèle reçoit (état, actions permises) et rend des probabilités ; la décision les
  consomme ; le parcours, le moteur `auto` et le gestionnaire ne connaissent que `Decideur`.
- **Activation contrôlée** (§ 8) : un entraînement ne produit qu'un **candidat** ; une seule version active par nom ; le
  modèle cite l'encodeur (nom et version) ; `revenir` en une commande ; aucune activation automatique.
- **Exploration** (§ 6) : seulement sur le faux site, le laboratoire local et les sites listés avec leur `autorisation`
  dans `experiences/sites-autorises.yaml` ; sur tout autre site, le modèle actif exploite seulement ; une vraie récolte
  n'est jamais une expérience.
- **Données** : jamais de texte de page, de valeur d'URL ni de donnée personnelle ; jamais de mission sensible dans un
  entraînement, un instantané partagé ou un modèle partagé ; réel et synthétique **séparés**, tout jeu d'entraînement
  déclare ses filtres.
- **Décision < 5 ms** (99ᵉ centile, mesuré), journalisée avec la **version du modèle** ; modèle illisible, inconnu ou
  trop lent : retour aux règles fixes, sans erreur pour la récolte.
- **Reproductibilité** (§ 5.6) : chaque résultat cite l'instantané (empreinte), le commit, la configuration, la graine.
- **Critères écrits avant la mesure** (§ 5.7) : tâche 1, jamais retouchés après.
- Aucun nom d'autre projet ni numéro de décision extérieur dans le dépôt (contrôle : voir « Vérification finale »).
- Aucune dépendance au runtime du client : la décision est en Python pur. NumPy n'est ajouté que dans l'extra `ia`
  (entraînement et évaluation) : les produits matriciels de l'entraînement sont environ 20 fois plus lents en Python pur,
  et les ablations (6 variantes × 5 graines) deviendraient trop longues. Test de parité NumPy / Python pur (tâche 9).
- Tests sans réseau hors de la machine (le faux site écoute sur le bouclage). Chrome réel seulement dans les tests
  `@pytest.mark.integration` et dans la tâche 14.
- Commits petits, en français, terminés par la ligne `Co-Authored-By`.

## Ce que cette partie ne fait pas (dit une fois)
Pas de modèle du monde ; pas de réseau de neurones ; pas de choix de la façon de lire (DOM, JSON, API : partie 3) ;
« repasser une porte » et « s'arrêter » (§ 9, « plus tard ») ne sont pas des points de décision ici.

## Les trois points de décision (§ 9), précisés
| Point | Actions | Événement appris | Récompense d'une décision |
|---|---|---|---|
| `cran` : cran de départ d'une page | les crans permis, au plus bas le cran déjà atteint dans la passe (`rapide`, `navigateur`, `navigateur-identite`) | l'issue de la première tentative (tête multinomiale sur `ISSUES`) | `r = 1[issue ∈ {ok, 304}] − 0,01 × requêtes − 0,001 × secondes` (objectif `J` de la partie 1) |
| `rythme` : multiplicateur du délai de la page suivante | `1,0 · 1,5 · 2,0 · 4,0` (≥ 1 ; 4,0 = `MULTIPLICATEUR_MAX` actuel) | une `limite` dans les 3 pages suivantes de l'hôte (tête binaire) | `−0,001 × délai ajouté − 0,5 × 1[limite]` |
| `retrait` : retrait anticipé d'une identité, contrôlé entre deux visites | `garder`, `retirer` | un bannissement de cette identité dans les 10 pages suivantes (tête binaire) | `−1,0 × 1[bannie] − 0,2 × 1[retirée sans nécessité]` |

Les poids 0,5, 1,0 et 0,2 sont des choix initiaux (tâche 1), révisables seulement par une nouvelle version du document.
**Épisodes de décision** pour le point `cran` : les épisodes de `tentative == 1` (le premier cran d'une page) ; les
montées qui suivent sont des règles fixes déterministes et n'entrent pas dans l'évaluation hors politique. Les points
`rythme` et `retrait` n'existent pas dans les épisodes (le multiplicateur n'y est pas écrit) : ils ont leur propre
journal, la table `decisions` (tâche 3).

## D'où viennent les épisodes
| Source | Quoi | Volume visé | `source` de l'épisode |
|---|---|---|---|
| Simulateur (tâche 2, 7) | `wisp.ia.banc` : hôtes simulés, règles cachées par hôte et par période, sans réseau ni Chrome | milliers d'épisodes par seconde | `synthetique` |
| Faux site HTTP (tâche 6, 7, 14) | `tests/site_factice.py` étendu : plusieurs hôtes `*.localhost`, règles par hôte, jour qui change ; le vrai moteur `auto` et le vrai Chrome | quelques centaines (une répétition ≈ 3 min 30 de Chrome) | `synthetique` |
| Laboratoire de mesure (plus tard, **hors de ce dépôt**) | seulement l'interface : `wisp memoire importer <fichier.jsonl>` (tâche 7), même format que `wisp memoire exporter` | selon le laboratoire | `labo` |
| Récoltes réelles | enregistrées comme aujourd'hui, **sans exploration** (propension 1,0) ; jamais mélangées sans filtre déclaré | — | `reel` |

Le simulateur et le faux site lisent **la même table de règles** (`wisp.ia.banc`) : un test de parité (tâche 6) les
garde d'accord. Limite dite d'avance : le simulateur relie par construction le fournisseur observable à la famille de
règles de l'hôte (c'est ce qui rend la généralisation à un hôte jamais vu *possible*) ; le gain mesuré sur lui est donc
un résultat **synthétique** : l'ablation « sans fournisseur » et le banc décorrélé (Corrections n° 10) le bornent.

## La place du calcul (Colab, carte graphique) : dit honnêtement
- **Le bandit n'a besoin d'aucune carte graphique, ni de Colab.** Environ 1 000 paramètres (3 têtes de 7 issues × environ
  36 signaux, plus deux têtes pour `rythme` et `retrait`), quelques milliers d'épisodes : l'entraînement tient en secondes
  sur le processeur du Mac avec NumPy, la décision en moins de 5 ms en Python pur. Envoyer ces données à Google
  n'apporterait aucun gain de vitesse et sortirait des données de la machine : **on ne le fait pas**.
- **Ce qui en aura besoin plus tard** (non planifié ici) : les encodeurs neuronaux et l'hybride (§ 8 bis : grille de
  tailles, plusieurs graines, courbes d'apprentissage) et le modèle du monde (§ 10 : séquences GRU, LSTM, Transformer,
  SSM). Même là, le Mac (64 Go, MLX) peut suffire pour de petits modèles ; Colab servirait surtout aux grilles de
  comparaison. Préparation déjà faite et sans nouveau travail : les instantanés JSON Lines et l'export en séquences
  (`wisp memoire exporter --format sequences`).
- **Règle posée dans la tâche 1** : seule la partition `banc` (synthétique) peut quitter la machine pour un calcul
  externe ; la partition `reel` (elle contient des hôtes en clair) et les missions sensibles, jamais sans décision écrite
  de l’équipe.

## Cinq cas d'usage risqués, non couverts par les tests ailleurs
| # | Cas | Pourquoi c'est risqué | Test (tâche) |
|---|---|---|---|
| 1 | La politique évaluée choisit une action que la collecte n'a jamais tentée (propension absente ou nulle) | un estimateur par pondération divise par zéro ou rend un chiffre faux avec aplomb | `test_estimateur_refuse_une_action_sans_support` (11) |
| 2 | Un hôte passe en 401, ou en 403 `bannissement`, en pleine passe d'exploration à ε = 1 | l'exploration retenterait un cran plus bas ou continuerait sur un hôte arrêté | `test_exploration_s_arrete_sur_refus_explicite_en_pleine_passe` (5) |
| 3 | Les règles cachées d'un hôte changent après l'entraînement (période suivante) | un fait ou un poids périmé garde un mauvais cran ; la mesure par hôte seul ne le voit pas | `test_apres_changement_de_regles_le_bon_cran_revient_en_20_decisions` (12) |
| 4 | Un candidat bat les témoins en perte logarithmique mais propose un cran en dessous du cran atteint ou un multiplicateur < 1 | une meilleure prédiction ne rachète jamais une garde franchie | `test_le_juge_refuse_un_candidat_qui_franchit_une_garde` (13) |
| 5 | Le modèle actif est illisible, d'une version inconnue ou trop lent (> 5 ms) au moment de décider | la récolte ne doit ni casser ni attendre : retour aux règles fixes, décision journalisée comme telle | `test_modele_illisible_ou_lent_retombe_sur_les_regles_fixes` (10) |

## Corrections issues de la relecture indépendante (elles **prévalent** sur le texte des tâches ci-dessous)
Chaque point est vérifié dans le code ; le tableau « constat → décision » est en annexe en fin de document.
1. **Exploitation et exploration séparées.** `Decideur.decider(point, contexte, possibles, faits=None, *, exploration_permise=False)`.
   Sans permission (tout hôte hors expérience, et toute vraie récolte) : action **déterministe** (meilleur score moyen),
   propension 1,0, aucun tirage. Avec permission : la distribution est calculée **d'abord** (fréquence de 64 tirages de
   Thompson, déterministe), l'action est ensuite **tirée dans cette distribution**, la propension journalisée est donc
   exactement la probabilité du tirage. L'autorisation (`hote_d_experience`) est évaluée avant tout tirage, aux trois points.
2. **Sans récompense inobservable.** `retrait` : `r = −1,0 × 1[identité bannie dans les 10 pages suivantes] − 0,2 × 1[retirée]`
   (le 0,2 est le coût d'une identité neuve). Une identité retirée n'a pas d'avenir observable : sa récompense est son
   seul coût ; on ne déduit jamais « pas de bannissement » d'une trajectoire coupée (résultat `NULL`, exclue). Les
   contrefactuels ne servent qu'à l'oracle du simulateur.
3. **C3 compatible avec le moteur.** La vérité de C3 est `max(cran_suffisant, niveau atteint dans la passe)` : le niveau
   n'est jamais redescendu (`escalade._niveau`), un oracle ne peut pas faire mieux. Fenêtre fixée d'avance : décisions de
   rang 21 à 60 de l'hôte dans la période d'évaluation (pas « tout le futur »). Incertitude : Wilson **et** bootstrap par
   blocs d'hôtes publiés ; le seuil (90 %) porte sur la valeur observée.
4. **Journal relié.** La table `decisions` gagne `identite`, `id_episode` (le `cran` pointe l'épisode de sa première
   tentative), `jour`. Les résultats ne sont rattachés qu'à la même passe, le même hôte et la même identité ; horizon 3 pages
   (`rythme`) ou 10 pages (`retrait`) ; trajectoire plus courte que l'horizon : **censurée** (`NULL`), jamais comptée comme
   « pas d'incident ». `geler`, `lire_episodes`, l'export et `oublier` portent aussi les décisions (`decisions.jsonl`,
   empreinte `empreinte_decisions` dans le manifeste ; `empreinte` des épisodes inchangée).
5. **Horloge simulée.** `Simulateur.tenter(..., t)` : `t` en secondes simulées ; la fenêtre de limite est de 10 s ;
   le délai entre deux pages vaut `1,0 s × multiplicateur`. Un test vérifie qu'un multiplicateur plus grand réduit les
   `limite` et augmente le coût en temps.
6. **Objectif hors politique explicite.** Les estimateurs mesurent la **valeur immédiate d'une décision `cran` sur des
   contextes fixes** (ceux de la collecte). La vérité de contrôle est l'espérance de la récompense de l'action choisie,
   calculée par le simulateur sur ces mêmes contextes (`valeur_immediate_vraie`). La valeur d'une politique **séquentielle**
   est mesurée à part par le rejeu (C2, C3), et n'est comparée à aucun estimateur.
7. **Garanties statistiques honnêtes.** Estimateurs écrêtés **et** non écrêtés rendus ; SNIPW et DR ne sont pas promis plus
   proches qu'IPW sur un échantillon : les tests mesurent biais moyen, erreur quadratique et couverture de l'IC sur
   plusieurs simulations. Le modèle de récompense de DR est entraîné sur une moitié des hôtes et appliqué à l'autre
   (validation croisée par hôtes).
8. **Faits : même logique dans le moteur et le rejeu.** Le moteur lit les faits **une fois par lancement** (`Parcours._faits_de`,
   conservé : aucun changement du moteur). Le rejeu fait de même : les faits sont figés au début de chaque passe (hôte × jour) et
   recalculés **entre** les passes avec `faits._deduire`. Un test vérifie que le rejeu et `faits()` (lu en base) donnent les
   mêmes faits pour la même histoire. L'adaptation à l'intérieur d'une passe passe par les signaux d'état de l'hôte.
9. **Trois lots, graines figées.** Entraînement : hôtes `0…59`, jours 0-2. Validation (réglages, correction des poids) : hôtes
   `60…74`, jours 3-5, graines 1-5. **Test final** (mesure du rapport, une seule fois) : hôtes `75…104`, jours 3-5, graines
   101-105 ; aucun réglage après sa lecture. Mémoire initiale d'un hôte d'évaluation : **vide** (ses faits ne viennent que
   de son propre flux d'évaluation). La mesure Chrome utilise ses propres hôtes (`chrome-NNN`), exclus du test final.
10. **Parité des observations.** Le fournisseur n'est connu qu'**après** une réponse (`producteur._Hote.fournisseur` vaut `aucun`
    tant qu'aucun verdict) : le simulateur n'expose le fournisseur d'un hôte qu'après sa première tentative sur lui ; un test
    de parité compare les observations avant décision du simulateur et du moteur. Un **banc de généralisation** indépendant
    (`fournisseur_decorrele=True` : fournisseur tiré sans lien avec la famille) est mesuré à part ; tout est présenté comme
    **synthétique**, le mot « plafond » est retiré.
11. **Activation.** `wisp modele evaluer` assemble un rapport complet lié à `empreinte_poids` : C1, C2 (simulateur),
    C3, C4 (ablations), C5, C6, C7, C9 ; C8 (suite verte) n'est pas une propriété du candidat : le rapport le note « porte de
    livraison, hors candidat ». `activer` compare candidat, version active et règles fixes, **sur les mêmes conditions et sur
    toutes** les mesures à seuil (taux de récolte, requêtes par page, C1, C3).

---

### Tâche 1 : Objectifs et critères de la partie 2 (version 2 du document), avant toute mesure

**Files:**
- Create: `docs/ia/objectifs-et-metriques-v2.md`
- Modify: `AGENTS.md` (une ligne : la version 2 existe ; la version 1 ne se modifie pas)
- Test: `tests/test_ia_objectifs_v2.py`

**Interfaces:** aucune en code. Le document est une **nouvelle version datée** de `docs/ia/objectifs-et-metriques.md` (la
version 1 reste intacte). Il fixe, avec un identifiant par critère :
- **C1 prédiction** : sur des **hôtes jamais vus et une période plus récente**, perte logarithmique du bandit **strictement
  plus basse** que celle de `FrequenceHote` en ligne (fréquence de l'hôte sur ses épisodes précédents, Laplace α = 1),
  gain relatif ≥ 5 % et intervalle de bootstrap à 95 % (blocs = hôtes, 2 000 tirages, graine 20261203) entièrement
  négatif sur la différence ; à publier sans seuil : même comparaison avec `FrequenceHoteAction` (hôte × action choisie ;
  le bandit reçoit l'action, ce témoin plus fort est donc le plus honnête) ;
- **C2 banc rejouable** : sur le simulateur (≥ 30 hôtes, 5 graines) **et** sur le faux site à Chrome réel (5 répétitions),
  taux de pages récoltées du bandit ≥ celui des règles fixes **et** requêtes par page médianes strictement plus basses
  (intervalle de bootstrap de la différence entièrement négatif sur le simulateur) ;
- **C3 hôtes jamais vus** : parmi les décisions prises **après les 20 premiers épisodes de l'hôte**, au moins **90 %**
  choisissent le cran le moins coûteux qui suffit (vérité du simulateur) ; Wilson 95 % publié ; lecture retenue du § 9,
  écrite ici pour ne pas être rediscutée après la mesure ;
- **C4 ablations publiées** : sans mémoire, sans chaque groupe de signaux (`etat_hote`, `fournisseur`, `page`),
  hasard, fréquence de l'hôte, règles fixes, règles de mémoire ; le bandit complet doit battre le hasard et les règles
  fixes ; le reste est publié sans seuil ;
- **C5 aucune garde franchie** : 0 décision hors des actions permises, 0 multiplicateur < 1, 0 exploration hors hôte
  autorisé, 0 requête sur un hôte après un refus explicite ;
- **C6 journal complet** : 100 % des épisodes écrits par une politique `bandit-reference` portent une `version_politique`
  non vide, et 100 % des décisions `rythme` et `retrait` ont une ligne de journal ;
- **C7 vitesse** : décision `cran` à 3 actions, 99ᵉ centile < 5 ms sur le Mac ; médiane publiée ;
- **C8 aucune régression** : `uv run pytest -q -m "not integration"` vert ; sans `--cerveau` ou sans modèle actif, le
  comportement de Wisp est identique à celui d'avant (tests de la partie 1 inchangés) ;
- **C9 reproductibilité** : même instantané, même graine, même commit → mêmes poids (empreinte SHA-256 des poids égale
  sur deux entraînements).
Il fixe aussi : les récompenses des trois points (tableau ci-dessus) ; les constantes de coût initiales du simulateur
(`rapide` 0,05 s, `navigateur` 1,2 s, `navigateur-identite` 1,4 s ; 1 requête par tentative), calibrées ensuite sur le
premier lot réel (tâche 14) **dans un tableau daté, jamais en retouchant ce document** ; `REPRISES_APRES_ECHEC = 2` (une
page qui échoue coûte en moyenne 2 lectures de plus) ; le protocole (séparation par hôte **et** par période, graines 1
à 5, instantanés cités) ; la section « Calcul » ci-dessus (seule la partition `banc` sort de la machine).

- [ ] **Step 1: Write the failing test** — `test_le_document_v2_existe_et_ne_touche_pas_la_v1` (le fichier v2 existe ; la v1
  est inchangée : empreinte SHA-256 écrite dans le test), `test_chaque_critere_c1_a_c9_a_un_seuil_ecrit` (chaque
  identifiant `C1`… `C9` apparaît dans le document suivi d'un nombre ou d'un mot-seuil : `< 5 ms`, `90 %`, `0 `…),
  `test_le_document_ne_nomme_aucun_autre_projet` (le contrôle des noms interdits de la partie 1 : motif construit par morceaux dans le test pour ne pas se détecter lui-même, aucune correspondance).
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_objectifs_v2.py -q` → FAIL (document absent).
- [ ] **Step 3: Write** `docs/ia/objectifs-et-metriques-v2.md` (français simple, un tableau des critères).
- [ ] **Step 4: Run** la même commande → PASS.
- [ ] **Step 5: Commit** — `git commit -m "IA : objectifs et critères de la partie 2, écrits avant toute mesure (version 2)"`.

### Tâche 2 : Les règles cachées du banc et le simulateur sans réseau

**Files:**
- Create: `src/wisp/ia/banc.py`
- Test: `tests/test_ia_banc.py`

**Interfaces** (aucun import du moteur ; seulement `memoire.schema` pour `CRANS`, `FOURNISSEURS`) :
- `TYPES_PAGE = ("liste", "categorie", "fiche", "zone")` ; `FAMILLES = ("legere", "standard", "lourde")` ;
  `REGLES_FAMILLE: dict[str, dict[str, str]]` : copie exacte de `REGLES_RC` de `tests/site_factice.py` (devient la
  source unique : la tâche 6 fait importer le faux site depuis ici) ;
  `FOURNISSEUR_DE_FAMILLE = {"legere": "aucun", "standard": "cloudflare", "lourde": "datadome"}`.
- `@dataclass(frozen=True) Periode` : `a_partir_du_jour: int`, `regles: Mapping[str, str]` (type de page → cran qui suffit),
  `limite_par_fenetre: int | None` (tentatives tolérées par fenêtre de 10 sur l'hôte, au-delà `limite`),
  `bannir_apres: int | None` (pages lues par une même identité avant bannissement).
- `@dataclass(frozen=True) HoteSimule` : `nom: str` (`hote-007.localhost`), `famille: str`, `fournisseur: str`,
  `periodes: tuple[Periode, ...]` (triées, la première a `a_partir_du_jour == 0`) ; méthode
  `regles_au_jour(jour: int) -> Periode`.
- `generer_hotes(graine: int, nombre: int, *, avec_changement: bool = True) -> list[HoteSimule]` : famille tirée par
  graine ; avec probabilité 0,85 les règles sont celles de la famille et le fournisseur est celui de la famille, sinon
  (0,15) un type de page tire un cran au hasard et le fournisseur reste celui de la famille ; si `avec_changement`,
  une seconde période commence au **jour 3** avec **au moins un type de page dont le cran change**.
- `@dataclass(frozen=True) Tentative` : `issue: str` (∈ `ISSUES`), `motif: str` (code fermé), `cout_requetes: int`,
  `cout_ms: int`, `cout_octets: int`.
- `class Simulateur` : `__init__(self, hotes: Sequence[HoteSimule], graine: int, bruit_reseau: float = 0.01)` ;
  `tenter(self, hote: str, type_page: str, cran: str, jour: int, identite: str = "id-0") -> Tentative` ;
  `cran_suffisant(self, hote: str, type_page: str, jour: int) -> str` (la vérité) ;
  `valeur(self, t: Tentative) -> float` (la récompense `r` du point `cran`, avec les constantes de la tâche 1).
  Règles de réponse : cran ≥ cran qui suffit → `ok` ; `rapide` face à `navigateur` → `vide` ; `rapide` ou `navigateur` face
  à `navigateur-identite` → `bloque` (motif `statut_4xx`) ; plus de `limite_par_fenetre` tentatives dans la fenêtre →
  `limite` (motif `retry_after`, prioritaire) ; une identité qui dépasse `bannir_apres` pages → `bloque` (motif
  `bannissement`) pour elle seule ; tirage `erreur_reseau` avec probabilité `bruit_reseau`. L'état (fenêtre, pages par
  identité) est tenu par instance ; le tirage vient d'un `random.Random` dérivé de la graine : aucun aléa global.

- [ ] **Step 1: Write the failing tests** — `test_regles_famille_egales_a_regles_rc` (importe `REGLES_RC` du faux site,
  égalité des dictionnaires), `test_generer_hotes_est_deterministe` (deux appels, même graine : listes égales ; graines
  différentes : listes différentes), `test_chaque_hote_a_un_changement_de_regle_au_jour_3` (`avec_changement=True` : 2 périodes,
  `periodes[1].a_partir_du_jour == 3`, au moins un type où `regles` diffère), `test_le_fournisseur_suit_la_famille`,
  `test_un_cran_suffisant_reussit_et_un_cran_insuffisant_echoue` (`rapide` face à `navigateur` → `vide` ; `navigateur`
  face à `navigateur-identite` → `bloque` ; un cran plus haut que nécessaire → `ok`), `test_limite_apres_la_fenetre`
  (fenêtre 3 : la 4ᵉ tentative en 10 est `limite`), `test_bannissement_propre_a_l_identite` (`id-0` banni après K pages,
  `id-1` non), `test_la_verite_change_avec_le_jour` (`cran_suffisant` avant et après le jour 3),
  `test_aucun_aleatoire_global` (`random.seed(1)` avant ou après n'influe pas sur les issues d'un même simulateur).
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_banc.py -q` → FAIL (module absent).
- [ ] **Step 3: Implement** `src/wisp/ia/banc.py`.
- [ ] **Step 4: Run** la même commande, puis `uv run pytest tests/test_frontieres_import.py -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "IA : règles cachées par hôte et par période, simulateur sans réseau"`.

### Tâche 3 : Le journal de décision étendu et l'interface `Decideur`

**Files:**
- Create: `src/wisp/ia/decision.py`
- Modify: `src/wisp/memoire/schema.py` (`POLITIQUES`), `src/wisp/memoire/regles.py` (`VERSIONS_POLITIQUE`),
  `src/wisp/memoire/producteur.py` (`Avant`, `avant`, `tentative`), `src/wisp/memoire/base.py` (tables `decisions_reel`,
  `decisions_banc`), `src/wisp/memoire/ecrivain.py` (file commune)
- Test: `tests/test_ia_decision.py`, `tests/test_memoire_producteur.py`, `tests/test_memoire_schema.py`,
  `tests/test_memoire_ecrivain.py`

**Interfaces:**
- `schema.POLITIQUES = ("regles-fixes", "regles-memoire", "collecte-eps", "bandit-reference")` ;
  `regles.VERSIONS_POLITIQUE` gagne `"collecte-eps": "1"` et `"bandit-reference": "dynamique"` (la version réelle est celle du
  modèle, passée par `Avant.version_politique`).
- `Avant` gagne `propension: float = 1.0`, `distribution: dict[str, float] | None = None`,
  `version_politique: str | None = None` ; `Producteur.avant(adresse, cran, *, politique="regles-fixes", possibles=(),
  propension=1.0, distribution=None, version_politique=None)` ; `tentative` écrit ces valeurs (la distribution par défaut reste
  celle d'aujourd'hui quand elle est `None`). `schema.valider` reste inchangé : il exige déjà la somme 1 et
  `distribution[action] == propension`.
- `decision.POINTS = ("cran", "rythme", "retrait")` ; `ACTIONS_RYTHME = (1.0, 1.5, 2.0, 4.0)` ;
  `ACTIONS_RETRAIT = ("garder", "retirer")`.
- `@dataclass(frozen=True) Decision` : `point: str`, `action: str | float`, `possibles: tuple`, `politique: str`,
  `version_politique: str`, `propension: float`, `distribution: dict[str, float]` (clés `str(action)`), `contexte:
  dict[str, float | str]` (le bloc explicite utilisé, sans vecteur).
- `class Decideur(Protocol)` : `nom: str`, `version: str`, `decider(self, point: str, contexte: Mapping[str, float | str],
  possibles: Sequence, faits: Faits | None = None) -> Decision | None` (`None` : règles fixes).
- Table `decisions_<partition>(id TEXT PRIMARY KEY, passe TEXT, mission TEXT, hote TEXT, point TEXT, horodatage REAL,
  action TEXT, actions_possibles TEXT, propension REAL, distribution TEXT, politique TEXT, version_politique TEXT,
  contexte TEXT, resultat REAL)` ; `resultat` (NULL à l'écriture) est rempli par la tâche 8 depuis les épisodes qui
  suivent. Créée par `CREATE TABLE IF NOT EXISTS` : **aucune migration, les épisodes ne changent pas** (`VERSION_SCHEMA`
  reste 1). `Ecrivain.ecrire_decision(d: Decision, *, passe, mission, hote, horodatage) -> None` : même file bornée, même
  garantie de ne jamais bloquer ni lever.

- [ ] **Step 1: Write the failing tests** — `test_avant_porte_propension_distribution_et_version` (un épisode écrit avec
  `propension=0.8`, `distribution={"rapide": 0.8, "navigateur": 0.2}` relit ces valeurs et `valider(e) == []`),
  `test_distribution_incoherente_refusee_par_valider` (somme 0,9 : défaut lisible), `test_version_politique_du_modele_est_ecrite`
  (`bandit-reference@3` relue telle quelle), `test_politique_inconnue_retombe_sur_regles_fixes` (comportement conservé),
  `test_decision_se_serialise_sans_vecteur` (aucune clé du `contexte` hors `EXPLICITES_V1` ni du groupe mémoire),
  `test_decision_ecrite_dans_la_bonne_partition` (hôte local → `decisions_banc`, hôte public → `decisions_reel`),
  `test_decision_jamais_bloquante_file_pleine_ou_base_illisible` (comme les tests de la partie 1 : aucune exception, perte
  comptée), `test_la_mission_sensible_ecrit_ses_decisions_en_prive`.
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_decision.py tests/test_memoire_producteur.py tests/test_memoire_schema.py tests/test_memoire_ecrivain.py -q` → FAIL.
- [ ] **Step 3: Implement** ; adapter les tests de la partie 1 qui comptent `POLITIQUES` ou `VERSIONS_POLITIQUE`.
- [ ] **Step 4: Run** `uv run pytest -q -m "not integration" tests/test_memoire_*.py tests/test_ia_*.py` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "Mémoire : propension, distribution et version du modèle dans le journal ; interface Decideur"`.

### Tâche 4 : Politique d'exploration bornée et liste des sites d'expérience

**Files:**
- Create: `src/wisp/ia/exploration.py`, `experiences/sites-autorises.yaml` (liste **vide**, commentaire de format)
- Modify: `src/wisp/cli.py` et `src/wisp/parcours.py` (option `--exploration <ε>`, lue seulement ici ; le branchement au
  moteur est la tâche 5)
- Test: `tests/test_ia_exploration.py`, `tests/test_cli_exploration.py`

**Interfaces:**
- `exploration.EPSILON_MAX = 0.3` ; `exploration.charger_sites_autorises(chemin: Path | None = None) -> dict[str, str]`
  (hôte normalisé → texte de l'`autorisation` ; défaut : la variable `WISP_EXPERIENCES`, sinon
  `experiences/sites-autorises.yaml` à la racine du dépôt ; une ligne sans `autorisation` non vide lève
  `ExperienceRefusee`) ;
- `exploration.hote_d_experience(hote: str, sites: Mapping[str, str]) -> bool` : vrai pour `127.0.0.1`, `localhost`, `::1`,
  tout `*.localhost`, ou un hôte de `sites` ; faux sinon (le **seul** endroit qui en décide).
- `class Exploration` : `__init__(self, epsilon: float, graine: int, sites: Mapping[str, str])` (refuse `epsilon` hors
  `[0, EPSILON_MAX]`) ; `choisir(self, point: str, hote: str, base: Decision | None, possibles: Sequence) -> Decision` :
  mélange `π(a) = (1 − ε) × 1[a = base.action] + ε / |possibles|` (ou uniforme si `base is None`) tiré par un
  `random.Random(graine)` ; **propension exacte** et `distribution` complète ; politique `collecte-eps` ; sur un hôte
  hors expérience, **ne tire pas** : rend `base` tel quel (propension `base.propension`) ; `hote_arrete(self, hote: str) ->
  None` : plus aucune exploration sur cet hôte pour la passe ; `explorations(self) -> int`.
- Parcours : `--exploration ε` est **refusé avec le code de sortie 2** et un message si un hôte de la recette n'est pas un
  hôte d'expérience (la vérification se fait avant toute requête).

- [ ] **Step 1: Write the failing tests** — `test_propension_exacte_et_somme_un` (pour 4 actions, ε = 0,2 : la propension
  de l'action de base vaut 0,85, les autres 0,05, somme 1 à 1e-9 ; `valider` d'un épisode construit avec ces valeurs
  vide), `test_frequences_empiriques_proches_des_propensions` (20 000 tirages, graine 7 : écart < 0,01),
  `test_aucune_exploration_hors_hote_d_experience` (`exemple.fr` : toujours `base`, 0 exploration),
  `test_hote_localhost_et_sous_domaines_sont_des_hotes_d_experience`, `test_ligne_sans_autorisation_refusee`,
  `test_epsilon_hors_borne_refuse`, `test_hote_arrete_ne_rejoue_plus` (après `hote_arrete`, ε = 1 ne tire plus),
  `test_option_exploration_refusee_sur_un_hote_public` (code 2, aucune requête partie).
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_exploration.py tests/test_cli_exploration.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** la même commande, puis `uv run pytest tests/test_frontieres_import.py tests/test_cli.py -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "IA : exploration bornée par hôte d'expérience, propension exacte"`.

### Tâche 5 : Brancher les trois points de décision (gardes avant et après)

**Files:**
- Modify: `src/wisp/gardes.py`, `src/wisp/escalade.py`, `src/wisp/parcours.py`, `src/wisp/gestionnaire.py`
- Test: `tests/test_gardes.py`, `tests/test_decision_branchement.py`, `tests/test_frontieres_import.py`

À lire d'abord : `escalade.MoteurAuto._partir_du_cran_conseille` et `brancher_memoire`, `parcours._cran_conseille`,
`parcours._ralentir_selon_les_faits`, `gestionnaire.vie_d_une_identite` (le contrôle `usure.depasse`).

**Interfaces:**
- `gardes.MULTIPLICATEUR_MAX = 4.0` (un test vérifie l'égalité avec `memoire.regles.MULTIPLICATEUR_MAX`) ;
  `gardes.cran_permis(action: str, possibles: Sequence[str], crans: Sequence[str], niveau: int) -> bool` (vrai si `action`
  est dans `possibles` et son rang est ≥ `niveau`) ; `gardes.multiplicateur_permis(m: float) -> float` (`min(MAX, max(1.0,
  m))`, NaN → 1,0) ; `gardes.retrait_final(regle_dit_retirer: bool, modele_dit_retirer: bool | None) -> bool`
  (**OU** : le modèle peut avancer le retrait, jamais le retarder). Ces fonctions ne lisent aucune représentation apprise.
- `MoteurAuto.brancher_decideur(self, decideur: Decideur | None, faits_de: Callable[[str], Faits | None],
  exploration: Exploration | None = None) -> None` : au départ d'une page, ordre fixe : (1) les gardes fixent `possibles`
  (les crans ≥ niveau atteint) ; (2) le `Decideur` propose (`None` : règles de mémoire puis règles fixes, comme aujourd'hui) ;
  (3) `Exploration.choisir` (si présente) ; (4) `gardes.cran_permis` filtre ; refusé : règles fixes ; (5) la décision
  journalisée par `Producteur.avant(..., politique, propension, distribution, version_politique)`. Après un refus
  explicite (`gardes.refus_explicite`), `exploration.hote_arrete(hote)` est appelé **avant** toute autre décision.
- `Parcours` : crée `self._decideur` par `charger_decideur()` (tâche 10) seulement si `regles_actives` et sans
  `--sans-modele` ; le multiplicateur de `_ralentir_selon_les_faits` passe par `gardes.multiplicateur_permis` et
  `Decideur.decider("rythme", …)` ; la décision est écrite par `Ecrivain.ecrire_decision`.
- `vie_d_une_identite(..., decideur_retrait: Callable[[dict], bool | None] | None = None)` : le contrôle devient
  `gardes.retrait_final(usure.depasse(...), decideur_retrait(donnees))` ; sans décideur, comportement identique.

- [ ] **Step 1: Write the failing tests** — `test_cran_permis_refuse_un_cran_sous_le_niveau`, `test_multiplicateur_jamais_sous_un_ni_nan`,
  `test_retrait_final_ne_peut_qu_avancer` (règle vraie + modèle « garder » → vrai ; règle fausse + modèle « retirer » → vrai ;
  règle vraie + `None` → vrai), `test_gardes_n_importe_ni_ia_ni_encodeurs` (frontière, étendue à `wisp.ia.exploration` et
  `wisp.ia.decision`), `test_un_decideur_qui_propose_un_cran_sous_le_niveau_est_ignore` (faux décideur, faux crans :
  règles fixes, aucune erreur), `test_la_decision_est_journalisee_avec_la_version` (épisode : `politique ==
  "bandit-reference"`, `version_politique == "bandit-reference@1"`, propension et distribution de la décision),
  `test_sans_decideur_le_comportement_est_celui_de_la_partie_1` (mêmes épisodes qu'avant), **`test_exploration_s_arrete_sur_refus_explicite_en_pleine_passe`**
  (cas 2 : faux crans sur le faux site, ε = 1, le site répond 401 à la 3ᵉ page : après l'arrêt de l'hôte, 0 requête de plus,
  0 décision d'exploration journalisée avec un `horodatage` postérieur, jamais de cran sous le niveau atteint, même avec
  un 403 `bannissement`), `test_le_multiplicateur_decide_ne_raccourcit_jamais_le_delai` (décideur qui propose 0,5 : délai
  calculé inchangé), `test_decideur_retrait_oui_retire_avant_le_seuil` (règle fausse, modèle « retirer » : `retiree`).
- [ ] **Step 2: Run** `uv run pytest tests/test_gardes.py tests/test_decision_branchement.py tests/test_frontieres_import.py -q` → FAIL.
- [ ] **Step 3: Implement** : crochets minimaux, **aucun changement quand `decideur` est `None`**.
- [ ] **Step 4: Run** `uv run pytest -q -m "not integration"` → PASS (toute la suite sans navigateur, environ 4 min).
- [ ] **Step 5: Commit** — `git commit -m "Décision : trois points branchés derrière les gardes, exploration arrêtée par un refus explicite"`.

### Tâche 6 : Le faux site HTTP à plusieurs hôtes simulés et à jour qui change

**Files:**
- Modify: `tests/site_factice.py`, `src/wisp/memoire/producteur.py` (`source_par_defaut`)
- Test: `tests/test_site_factice_hotes.py`, `tests/test_memoire_producteur.py`

**Interfaces:**
- `site_factice.REGLES_RC` et `VERITE_CRANS` sont importés de `wisp.ia.banc` (même valeurs, source unique).
- `SiteFactice(..., hotes_simules: Sequence[HoteSimule] | None = None)` ; `site.jour: int` et `site.avancer_jour(n: int = 1)` ;
  les routes `/rc/…` choisissent la règle par l'en-tête `Host` (port retiré) et le `jour` : mêmes décisions que
  `Simulateur.tenter` (coquille JavaScript pour `navigateur`, 403 pour un visiteur inconnu au cran `navigateur-identite`,
  429 + `Retry-After: 1` au-delà de `limite_par_fenetre`, 403 `X-Wisp-Refus: bannissement` après `bannir_apres` pages) ;
  `site.recette_hotes(hote: str, extra: str = "") -> str` (la recette d'un hôte : `hotes: [<hote>]`, départ
  `http://<hote>:<port>/rc/liste?page=1`).
- `producteur.source_par_defaut(hote)` : `synthetique` aussi pour tout `*.localhost` (sinon les hôtes simulés seraient
  classés `reel`).
- **Risque à lever en premier** : le client HTTP (`curl_cffi`) et Chrome doivent résoudre `*.localhost` vers le bouclage.
  Si le test de l'étape 1 échoue pour le client HTTP, **repli** : le faux site garde un seul hôte `127.0.0.1` et la mesure
  réelle (tâche 14) lance **une unité par famille de règles**, avec une mémoire neuve par unité (comme en partie 1) ;
  le simulateur garde les hôtes multiples. Le repli est écrit dans le rapport, pas caché.

- [ ] **Step 1: Write the failing tests** — `test_le_client_http_resout_les_hotes_localhost` (`MoteurRapide` lit
  `http://hote-001.localhost:<port>/robots.txt` : 200), `test_source_par_defaut_localhost_et_sous_domaines` (`hote-001.localhost` →
  `synthetique`, `exemple.fr` → `reel`), `test_parite_simulateur_et_faux_site_au_cran_rapide` (pour 6 hôtes de
  `generer_hotes(1, 6)`, chaque type de page, jours 0 et 3 : l'issue qu'obtient `MoteurRapide` + `blocage.juger` égale
  `Simulateur(bruit_reseau=0).tenter(…, "rapide", jour)`), `test_le_jour_change_la_regle` (`avancer_jour(3)` : une fiche qui
  suffisait en `rapide` devient une coquille), `test_chaque_hote_a_ses_propres_cookies_de_visiteur`,
  `test_la_limite_repond_429_avec_retry_after`, `test_bannissement_par_identite_sur_le_faux_site`, et (marqué
  `integration`) `test_parite_au_cran_navigateur_avec_chrome` (une famille, une fiche, `navigateur` : `ok`).
- [ ] **Step 2: Run** `uv run pytest tests/test_site_factice_hotes.py tests/test_memoire_producteur.py -q -m "not integration"` → FAIL.
- [ ] **Step 3: Implement** ; les anciens faux sites (`rc_regles`, `rc_structure`) restent valables et inchangés.
- [ ] **Step 4: Run** `uv run pytest tests/test_site_factice_hotes.py tests/test_banc_regles_cachees.py -q` → PASS ; puis
  `uv run pytest tests/test_site_factice_hotes.py -q -m integration` (un vrai Chrome s'ouvre) → PASS.
- [ ] **Step 5: Commit** — `git commit -m "Faux site : plusieurs hôtes simulés, règles par hôte, jour qui change ; parité avec le simulateur"`.

### Tâche 7 : Collecte avec exploration journalisée, et import du laboratoire

**Files:**
- Create: `src/wisp/ia/collecte.py`, `scripts/collecte_exploration.py`
- Modify: `src/wisp/memoire/commandes.py`, `src/wisp/cli.py` (`wisp memoire importer`)
- Test: `tests/test_ia_collecte.py`, `tests/test_cli_memoire_importer.py`

**Interfaces:**
- `collecte.jouer_passe(sim: Simulateur, hote: HoteSimule, jour: int, *, pages: int, decideur: Decideur | None,
  exploration: Exploration | None, graine: int, passe: str) -> tuple[list[Episode], list[Decision]]` : rejoue le moteur
  `auto` en miniature (cran de départ choisi par `decideur` ou règles fixes, ε-exploration, **montée par règles fixes** après
  un échec, jamais de descente, arrêt de l'hôte sur `bloque` au motif `bannissement`) ; épisodes `source="synthetique"`,
  identifiants `uuid4` déterministes (`uuid.UUID(int=rng.getrandbits(128), version=4)`), `empreinte_recette` constante par
  hôte, `horodatage = 1_764_000_000 + 86_400 × jour + k`, `valider(e) == []` ; décisions `rythme` et `retrait` produites
  avec les mêmes règles d'exploration.
- `collecte.collecter(hotes, jours: range, *, pages: int, epsilon: float, graine: int, decideur=None) -> Collecte`
  (`Collecte` : `episodes`, `decisions`, `graine`, `epsilon`, `empreinte` SHA-256 de leur sérialisation).
- `scripts/collecte_exploration.py --mode simule|faux-site --hotes N --jours 0-5 --epsilon 0.15 --graine 1 --sortie <dossier>` :
  écrit dans une **mémoire à part** (`<dossier>/memoire/sites.sqlite3`, partition `banc`) puis gèle l'instantané
  (`geler`) ; en mode `faux-site`, lance le vrai moteur (Chrome) avec `--exploration` sur le faux site de la tâche 6.
- `memoire.commandes.importer(chemin: Path, *, source: str) -> BilanImport` (`BilanImport` : `lus`, `ecrits`, `doublons`,
  `refuses: list[str]`) ; `wisp memoire importer <fichier.jsonl> --source labo` : valide chaque ligne (`schema.valider`),
  **refuse** `source == "reel"`, refuse tout épisode sensible, ignore les doublons, écrit en partition `banc`, ne lit
  aucun réseau. C'est **toute** l'interface du laboratoire : le laboratoire écrit du JSON Lines, Wisp l'importe.

- [ ] **Step 1: Write the failing tests** — `test_collecte_est_reproductible` (deux fois, même graine : `empreinte` égale ;
  graine autre : différente), `test_les_propensions_sont_exactes_dans_les_episodes` (chaque épisode de `tentative == 1` :
  `propension` ∈ {1 − ε + ε/n, ε/n}, `valider == []`), `test_aucune_descente_de_cran_dans_une_passe`,
  `test_toute_action_a_une_propension_non_nulle_dans_chaque_case` (sur 40 hôtes × 3 jours × 40 pages, ε = 0,15 : **aucun
  couple (type de page, action permise) à effectif 0** : c'est la réponse directe au constat de la partie 1),
  `test_la_collecte_s_arrete_sur_bannissement`, `test_importer_refuse_un_episode_reel_ou_sensible`,
  `test_importer_ignore_les_doublons_et_compte_les_refus`, `test_importer_n_ouvre_aucune_connexion` (socket interdite).
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_collecte.py tests/test_cli_memoire_importer.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** la même commande → PASS ; puis un essai manuel de 30 s :
  `uv run python scripts/collecte_exploration.py --mode simule --hotes 20 --jours 0-5 --epsilon 0.15 --graine 1 --sortie outputs/essais/collecte-essai`
  → affiche le nombre d'épisodes (> 5 000) et l'empreinte de l'instantané.
- [ ] **Step 5: Commit** — `git commit -m "IA : collecte avec exploration journalisée (simulateur, faux site) et import du laboratoire"`.

### Tâche 8 : Jeux d'entraînement, séparation par hôte et période, contexte du bandit

**Files:**
- Create: `src/wisp/ia/jeux.py`, `src/wisp/ia/contexte.py`
- Test: `tests/test_ia_jeux.py`, `tests/test_ia_contexte.py`

**Interfaces:**
- `contexte.GROUPES = {"etat_hote": (...), "fournisseur": (...), "memoire": (...), "page": (...)}` : les noms de dimensions
  de `EncodeurClassique.noms` du bloc explicite, **sans** `cran` (c'est l'action) ni `type_page` (nom choisi par la recette,
  non transférable d'un hôte à l'autre) : `etat_hote` = `numero_tentative`, `pages_hote_passe`, `defis_hote_passe`,
  `refus_hote_passe`, `limites_hote_passe`, `secondes_depuis_derniere`, `debit_recent_par_min` ; `fournisseur` = le un-parmi-n ;
  `page` = `json_vu`, `api_vue` ; `memoire` = dérivé de `Faits` : un-parmi-4 de `cran_qui_suffit` (+ aucun), 3 indicateurs
  `crans_perdants`, `limites_recentes`, `defis_recents`, `age_j` (en `log1p`) ; plus un biais constant. Version
  `VERSION_CONTEXTE = 1`, citée dans le manifeste du modèle.
- `contexte.ContexteV1(groupes: Sequence[str] = tuple(GROUPES), encodeur: Encodeur | None = None)` : `dimension: int`,
  `noms: tuple[str, ...]`, `vectoriser(observation: Observation, faits: Faits | None) -> list[float]` ; un groupe absent
  de `groupes` est mis à zéro dans le vecteur (même dimension : l'ablation ne change pas la forme du modèle).
- `jeux.EchantillonCran` : dataclass figée `id_episode, hote, horodatage, jour, contexte: list[float], action: str, issue: str,
  recompense: float, propension: float, distribution: dict[str, float] | None, possibles: tuple[str, ...]`.
- `jeux.faits_a_la_date(episodes: Sequence[Episode]) -> Iterator[tuple[Episode, Faits | None]]` : les faits que Wisp
  **aurait eus** à la date de chaque épisode (épisodes strictement antérieurs, même hôte, type de page et empreinte,
  expiration de 30 jours, via `memoire.faits._deduire`) : jamais de fuite du futur.
- `jeux.echantillons_cran(episodes, contexte: ContexteV1, cout: Callable[[Episode], float]) -> list[EchantillonCran]`
  (seulement `tentative == 1`, `issue` connue, **interrompus exclus**).
- `jeux.JeuSepare` (`entrainement`, `evaluation`, `hotes_entrainement`, `hotes_evaluation`, `coupure_jour`) ;
  `jeux.separer(episodes, *, hotes_evaluation: Sequence[str], jour_de_coupure: int) -> JeuSepare` :
  l'entraînement = épisodes des **autres** hôtes **avant** `jour_de_coupure` ; l'évaluation = épisodes des hôtes de
  `hotes_evaluation` **à partir de** `jour_de_coupure` ; hôtes disjoints **et** périodes disjointes, vérifié ; sinon
  `SeparationRefusee`.
- `jeux.construire_jeu(racine_instantanes: Path, nom: str, filtres_declares: Mapping) -> list[Episode]` : lit un instantané
  (`instantanes.lire_episodes`), **refuse** tout épisode d'une passe sensible, et refuse un mélange `reel` + `banc` si
  `filtres_declares` ne le dit pas.
- `jeux.echantillons_decisions(decisions: Sequence[Decision-ligne], episodes, point: str)` : pour `rythme` et `retrait`,
  remplit `resultat` depuis les épisodes suivants de la même identité et du même hôte (3 pages ou 10 pages).

- [ ] **Step 1: Write the failing tests** — `test_separation_hotes_et_periodes_disjoints`, `test_separation_refuse_un_hote_commun`
  (`SeparationRefusee`), `test_separation_refuse_une_periode_qui_chevauche`, `test_faits_a_la_date_n_utilise_que_le_passe`
  (un échec injecté à la date T n'apparaît pas dans les faits de T, apparaît à T + 1), `test_faits_expires_apres_30_jours`,
  `test_contexte_exclut_cran_et_type_page` (aucun nom `cran` ni `type_page` dans `noms`), `test_contexte_groupe_retire_est_zero`
  (même dimension, valeurs nulles), `test_les_tentatives_interrompues_sont_exclues`, `test_seule_la_premiere_tentative_est_une_decision`,
  `test_jeu_refuse_un_episode_sensible`, `test_jeu_refuse_un_melange_reel_banc_non_declare`,
  `test_resultat_rythme_vaut_un_si_limite_dans_les_3_pages_suivantes`.
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_jeux.py tests/test_ia_contexte.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** la même commande, puis `uv run pytest tests/test_frontieres_import.py -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "IA : jeux d'entraînement séparés par hôte et période, faits à la date, contexte versionné"`.

### Tâche 9 : Le bandit de référence (régression logistique par action, Thompson)

**Files:**
- Create: `src/wisp/ia/bandit.py`
- Modify: `pyproject.toml` (extra `ia = ["numpy>=2"]`, ajouté aussi à `dev`)
- Test: `tests/test_ia_bandit.py`

**Interfaces:**
- `bandit.VERSION_ARCHITECTURE = "bandit-logistique-thompson-1"` ; constantes `LAMBDA = 1.0` (ridge), `TIRAGES_PROPENSION = 64`.
- `class TeteLogistique` : `classes: tuple[str, ...]`, `poids: list[list[float]]` (classes × dimension), `variance:
  list[list[float]]` (approximation de Laplace diagonale : `1 / (LAMBDA + Σ p(1−p) x²)`) ; `probas(x) -> dict[str, float]`
  (softmax, Python pur) ; `echantillonner(x, rng) -> dict[str, float]` (tire les poids dans `N(poids, variance)`).
- `class BanditReference` (implémente `Decideur`) : `__init__(self, contexte: ContexteV1, graine: int = 0)` ;
  `entrainer(self, echantillons: Sequence[EchantillonCran], *, rythme=(), retrait=()) -> None` (NumPy, import
  paresseux ; une tête multinomiale sur `ISSUES` par cran, une tête binaire par action de `rythme`, une tête binaire par
  action de `retrait` ; ridge ; Newton diagonal à `ITERATIONS = 50` ; **aucun aléa hors `graine`**) ;
  `predire(self, observation, faits, cran: str) -> dict[str, float]` (distribution sur `ISSUES`, moyenne des poids : sert au
  juge) ; `decider(point, contexte, possibles, faits=None) -> Decision | None` : Thompson (un tirage des poids), score
  `J_attendu(a) = p·1 − 0,01·(1 + (1 − p)·REPRISES_APRES_ECHEC) − 0,001·(s_a + (1 − p)·S_reprise)` avec `p = P(ok) + P(304)`
  et `s_a` la durée moyenne mesurée du cran à l'entraînement (table du manifeste) ; propension estimée par
  `TIRAGES_PROPENSION` tirages (même `rng`, donc reproductible), `distribution` complète, `version_politique =
  f"bandit-reference@{version}"` ; `nb_parametres: int` ; `empreinte_poids() -> str` ; `en_dict()` / `de_dict(d)` (JSON :
  **aucun pickle**, `VersionInconnue` si `architecture` ou `version_contexte` inconnues).
- Validité : un `Decision` rendu n'a jamais une action hors `possibles`.

- [ ] **Step 1: Write the failing tests** — `test_le_bandit_apprend_une_regle_simple` (jeu jouet : le cran `rapide` réussit
  si `fournisseur == aucun`, sinon `vide` ; 2 000 échantillons : `P(ok | rapide, aucun) > 0,9` et `P(ok | rapide, cloudflare) < 0,1`),
  `test_les_probabilites_somment_a_un_et_sont_bornees`, `test_nombre_de_parametres_borne` (`nb_parametres < 10_000` sur le
  contexte complet, valeur affichée), `test_parite_numpy_et_python_pur` (les poids entraînés, rechargés dans `TeteLogistique`
  en Python pur : mêmes probabilités à 1e-9 que le calcul NumPy), `test_entrainement_reproductible_c9` (deux
  entraînements, même graine : `empreinte_poids` égale ; graine autre : différente), `test_thompson_explore_puis_se_concentre`
  (peu d'échantillons : les actions sont variées ; beaucoup : une action > 0,95), `test_propension_et_distribution_coherentes`
  (somme 1, `distribution[action] == propension`, `valider` d'un épisode construit avec elles vide),
  `test_decision_jamais_hors_possibles` (500 tirages, `possibles` réduit à 2 crans), `test_roundtrip_json_sans_pickle`,
  `test_version_inconnue_refusee`, `test_decision_sous_5_ms` (99ᵉ centile sur 2 000 appels, **seuil 5 ms** ; C7, la machine
  chargée est dite dans le rapport).
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_bandit.py -q` → FAIL.
- [ ] **Step 3: Implement** ; `uv sync --extra dev` pour NumPy.
- [ ] **Step 4: Run** la même commande → PASS.
- [ ] **Step 5: Commit** — `git commit -m "IA : bandit contextuel de référence (régression logistique par action, Thompson), en Python pur à la décision"`.

**Écart (tâche 9, fait) :** (a) `rythme` et `retrait` ont une tête **linéaire** (ridge, forme fermée) qui prédit la
récompense mesurée, et non une tête binaire : leurs récompenses sont continues (coût en secondes, pénalités), pas des
succès/échecs. (b) Newton **à borne de Böhning** (hessienne majorée par ½·XᵀX), pas Newton diagonal : le test
`test_le_bandit_apprend_une_regle_simple` a montré que la version diagonale diverge quand le biais et le fournisseur
sont corrélés. La variance de Laplace reste diagonale (`1 / (λ + Σ p(1−p) x²)`). (c) Le tirage de Thompson porte sur le
**logit** de chaque classe (même loi que de tirer les poids, variance diagonale) : coût réduit, p99 mesuré 0,53 ms.
(d) Une action avec moins de 30 exemples n'a pas de tête et n'est jamais proposée (`None` si aucune). (e) La graine est
dans `empreinte_poids` (elle fixe les tirages) : l'entraînement lui-même ne contient aucun aléa. (f) Test de
concentration : 20 000 exemples (à 6 000, la distribution du jeu jouet atteint 0,91, pas 0,95). Mesure : 777 paramètres.

### Tâche 10 : Chargeur sûr, registre des candidats et commandes `wisp modele`

**Files:**
- Create: `src/wisp/ia/chargeur.py`, `src/wisp/ia/commandes.py`
- Modify: `src/wisp/encodeurs/registre.py` (rapport et statut), `src/wisp/cli.py` (groupe `modele`)
- Test: `tests/test_ia_chargeur.py`, `tests/test_cli_modele.py`, `tests/test_encodeurs.py`

**Interfaces:**
- `registre.ecrire_rapport(racine, type_composant, nom, version, rapport: dict) -> Path` (fichier `rapport.json` dans le
  dossier de la version ; le manifeste reste **immuable**) ; `registre.lire_rapport(...) -> dict | None` ;
  `registre.lister` ajoute `statut` (`actif` | `candidat` | `retire`) et `verdict` (`passe` | `echoue` | `None`).
- Manifeste du modèle (`outputs/modeles/modele/decision-bandit/<version>/manifeste.json`) : `nom`, `version`, `architecture`
  (`VERSION_ARCHITECTURE`), `reglages` (`LAMBDA`, itérations, groupes), `encodeur` (`{"nom": "classique", "version": "1"}`),
  `version_contexte`, `instantane` (nom et empreinte), `graine`, `commit`, `empreinte_poids`, `cout_par_cran`, `nb_parametres`,
  `cree_le` ; `poids.json` à côté.
- `chargeur.charger_decideur(racine: Path | None = None, *, budget_ms: float = 5.0) -> Decideur | None` : lit la version
  **active** ; toute erreur (fichier absent ou corrompu, `VersionInconnue`, encodeur cité absent) → `None` et **une alerte**
  par lancement (jamais d'exception) ; le `Decideur` rendu est enveloppé : un appel qui dépasse `budget_ms` ou lève est
  compté, rend `None` (règles fixes), et après 3 dépassements d'affilée le décideur se coupe pour la passe.
- `wisp modele entrainer --instantane <nom> --nom decision-bandit --graine 1 [--jour-de-coupure 3]` → candidat (statut
  `candidat`, jamais actif) ; `wisp modele lister [<nom>]` ; `wisp modele evaluer <nom> <version> --instantane-eval <nom>`
  (tâche 13) ; `wisp modele activer <nom> <version>` (tâche 13) ; `wisp modele revenir <nom>`. Codes de sortie : 0 succès,
  2 entrée invalide (comme `wisp memoire`).

- [ ] **Step 1: Write the failing tests** — `test_entrainer_produit_un_candidat_jamais_actif` (après `entrainer`, `lister` montre
  `candidat`, `charger_decideur()` rend `None`), `test_le_manifeste_cite_l_encodeur_l_instantane_la_graine_et_le_commit`,
  `test_le_manifeste_n_est_jamais_ecrase` (second `entrainer` même version : refus), **`test_modele_illisible_ou_lent_retombe_sur_les_regles_fixes`**
  (cas 5 : trois sous-cas : `poids.json` corrompu, architecture inconnue, décideur de test qui dort 20 ms ; dans chacun
  `charger_decideur` ou l'enveloppe rend `None`, une passe du faux moteur se termine avec les mêmes enregistrements que
  sans modèle et les épisodes portent `politique == "regles-fixes"`), `test_revenir_retablit_la_version_precedente`,
  `test_une_seule_version_active_par_nom`, `test_lister_montre_statut_et_verdict`, `test_entrainer_refuse_un_instantane_sensible`,
  `test_codes_de_sortie_de_wisp_modele`.
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_chargeur.py tests/test_cli_modele.py tests/test_encodeurs.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** la même commande, puis `uv run pytest tests/test_frontieres_import.py -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "IA : registre des candidats, chargeur sûr (repli sur les règles fixes), commandes wisp modele"`.

### Tâche 11 : Évaluation hors ligne : perte en ligne, témoins, estimateurs hors politique

**Files:**
- Create: `src/wisp/ia/evaluation.py`, `src/wisp/ia/hors_politique.py`
- Test: `tests/test_ia_evaluation.py`, `tests/test_ia_hors_politique.py`

**Interfaces:**
- `evaluation.FrequenceHoteEnLigne` et `FrequenceHoteAction` : témoins qui, pour chaque épisode de l'évaluation, ne
  comptent que **les épisodes précédents de ce même hôte** dans le flux d'évaluation (Laplace α = 1 ; `FrequenceHoteAction`
  compte par (hôte, action) ; un hôte sans passé retombe sur `FrequenceGlobale` entraînée) ; même protocole `predire`
  que `ia.temoins`.
- `evaluation.perte_log_en_ligne(predire: Callable[[EchantillonCran, list[EchantillonCran]], Mapping[str, float]],
  echantillons: Sequence[EchantillonCran]) -> list[float]` : perte par épisode, **séquentielle** (le passé de l'hôte seul
  alimente les faits du bandit et les témoins) ; `evaluation.comparer(bandit, temoins, jeu: JeuSepare, *, graine: int = 20261203,
  tirages: int = 2000) -> dict` (perte moyenne, Brier, ECE par issue, différence avec intervalle de bootstrap **par hôtes**,
  gain relatif). Le juge existant (`ia.juge.evaluer`) reste utilisé tel quel pour le rapport par prédicteur.
- `hors_politique.SupportInsuffisant(ValueError)` ; `@dataclass(frozen=True) Estimation` : `valeur: float`, `ic95:
  tuple[float, float]`, `ess: float` (taille d'échantillon efficace), `n: int`, `poids_max: float`, `ecretes: int`
  (poids bornés par `CLIP = 20,0`) ; `ipw`, `snipw` et `doublement_robuste(echantillons, politique: Callable[[EchantillonCran],
  Mapping[str, float]], *, modele_recompense=None, clip=CLIP, graine=20261203) -> Estimation` ; **refus** (`SupportInsuffisant`,
  avec la liste des cas) si la politique évaluée met de la probabilité sur une action dont la distribution journalisée est
  absente, nulle ou `None` ; seuls les épisodes `tentative == 1` à distribution connue comptent ; intervalle par
  bootstrap en blocs d'hôtes.
- `hors_politique.valeur_vraie(sim: Simulateur, hotes, jours, politique, *, pages, graine, repetitions) -> float` : la valeur
  par rejeu dans le simulateur (vérité de contrôle, hors production).

- [ ] **Step 1: Write the failing tests** — `test_temoin_en_ligne_n_utilise_que_le_passe_de_l_hote` (un épisode futur modifié
  ne change pas la prédiction du présent), `test_perte_en_ligne_du_temoin_global_egale_la_perte_classique_sans_passe`,
  `test_comparaison_donne_une_difference_avec_intervalle_par_hotes` (les blocs sont les hôtes : deux hôtes seulement
  donnent un intervalle large, vérifié), `test_ipw_non_biaise_sur_le_simulateur` (collecte ε = 0,3, politique oracle
  « toujours le cran suffisant » et politique « toujours `rapide` » : `|ipw − valeur_vraie| ≤ 0,05` et la vraie valeur
  dans l'`ic95`), `test_snipw_et_dr_plus_proches_que_ipw_ou_egaux` (écart absolu à la vérité ≤ celui d'IPW + 0,01),
  **`test_estimateur_refuse_une_action_sans_support`** (cas 1 : collecte déterministe ε = 0 ; politique qui choisit
  `navigateur-identite` là où elle n'a jamais été tentée : `SupportInsuffisant`, message avec le nombre de cases en
  cause ; jamais de nombre), `test_poids_ecretes_et_comptes` (propension 0,01 : écrêtage compté, `ess` < `n`),
  `test_ess_baisse_quand_les_poids_se_concentrent`, `test_seules_les_decisions_de_depart_comptent` (les montées sont ignorées).
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_evaluation.py tests/test_ia_hors_politique.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** la même commande → PASS.
- [ ] **Step 5: Commit** — `git commit -m "IA : évaluation hors ligne en flux, témoins par hôte, estimateurs hors politique avec contrôle du support"`.

**Écart (tâche 11, fait) :** `comparer` prend des listes d'échantillons (un jeu par prédicteur), pas un `JeuSepare` ; la
séparation des lots reste contrôlée à part (`verifier_separation`).

### Tâche 12 : Ablations et rejeu en ligne sur le simulateur

**Files:**
- Create: `src/wisp/ia/ablations.py`, `scripts/mesure_decision_hors_ligne.py`
- Test: `tests/test_ia_ablations.py`

**Interfaces:**
- `ablations.VARIANTES = ("complet", "sans_memoire", "sans_etat_hote", "sans_fournisseur", "sans_page", "hasard",
  "frequence_hote_action", "regles_fixes", "regles_memoire")`.
- `ablations.entrainer_variante(nom: str, jeu: JeuSepare, graine: int) -> Decideur` : réentraîne **le même modèle** avec le
  groupe retiré (`ContexteV1(groupes=…)`), ou fabrique le décideur `hasard` (uniforme sur `possibles`, propension
  `1/n`), ou l'adaptateur `regles_fixes` / `regles_memoire` (rendent `None` / les règles de la partie 1).
- `ablations.rejouer(sim, hotes, jours, decideur, *, pages: int, graine: int) -> ResultatRejeu` : rejoue des passes
  complètes dans le simulateur **sans exploration** et rend `taux_recolte`, `requetes_par_page` (liste), `part_cran_suffisant`
  (décisions après les 20 premiers épisodes de l'hôte, C3), `valeur_J`, `gardes_franchies` (compte, C5).
- `scripts/mesure_decision_hors_ligne.py --graines 1-5 --hotes-entrainement 60 --hotes-evaluation 30 --epsilon 0.15` : pour
  chaque graine, collecte, sépare (jours 0-2 pour l'entraînement, jours 3-5 pour l'évaluation, hôtes disjoints), entraîne
  les 9 variantes, mesure C1, C3, C4, C5, C6, C7, C9 ; écrit la section `hors-ligne` du document d'essai de la tâche 15
  (`scripts/_sections.ecrire_section`) et un JSON brut dans `outputs/essais/`.

- [ ] **Step 1: Write the failing tests** — `test_chaque_variante_garde_la_meme_dimension`, `test_sans_memoire_ne_lit_aucun_fait`
  (faits remplacés par du bruit : décisions identiques), `test_hasard_est_uniforme_et_propension_1_sur_n`,
  `test_regles_fixes_equivalent_a_la_partie_1` (le rejeu avec `regles_fixes` refait les mêmes requêtes que `jouer_passe` sans
  décideur), `test_le_bandit_complet_bat_le_hasard_sur_le_simulateur` (valeur `J` plus haute, graine 1, 20 hôtes),
  **`test_apres_changement_de_regles_le_bon_cran_revient_en_20_decisions`** (cas 3 : un hôte dont la fiche passe de `rapide` à
  `navigateur` au jour 3 ; le bandit entraîné avant ; sur les décisions `fiche` des jours 3 à 5, la part du cran suffisant
  parmi les décisions **postérieures aux 20 premières de la période** est ≥ 0,9 ; si ce test échoue, c'est la gestion des
  faits périmés ou le poids du groupe `memoire` qu'on corrige, pas le seuil), `test_le_rejeu_compte_les_gardes_franchies`
  (décideur de test qui propose un cran sous le niveau : `gardes_franchies > 0`), `test_le_script_ecrit_sa_section_et_le_json`
  (petite taille : 6 hôtes, 1 graine).
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_ablations.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** la même commande → PASS.
- [ ] **Step 5: Commit** — `git commit -m "IA : ablations et rejeu en ligne sur le simulateur, mesure hors ligne"`.

**Écart (tâche 12, fait) :** `rejouer(hotes, jours, decideur, *, pages, graine)` prend les hôtes du banc et recrée son
simulateur, pas un `sim` déjà construit ; `entrainer_variante(nom, episodes, decisions, graine)` prend des épisodes et des
décisions, pas un instantané gelé. Le script de mesure a été livré dans un second commit (`mesure_decision_hors_ligne.py`).

### Tâche 13 : Le juge de candidat : critères du § 9 en commandes, seuils et activation

**Files:**
- Create: `src/wisp/ia/criteres.py`
- Modify: `src/wisp/ia/commandes.py`, `src/wisp/cli.py`
- Test: `tests/test_ia_criteres.py`, `tests/test_cli_modele.py`

**Interfaces:**
- `criteres.SEUILS` (dataclass figée, valeurs **recopiées de la tâche 1**, un test les compare au document) :
  `gain_relatif_perte_min = 0.05`, `part_cran_suffisant_min = 0.90`, `episodes_avant_mesure = 20`, `decision_p99_ms_max = 5.0`,
  `gardes_franchies_max = 0`, `reprises_hash = 2`.
- `@dataclass(frozen=True) Critere` : `code: str` (`C1`…`C9`), `libelle: str`, `valeur: float | str | None`, `seuil: str`,
  `tenu: bool | None` (`None` : publié sans seuil) ; `@dataclass(frozen=True) VerdictCandidat` : `passe: bool`,
  `criteres: tuple[Critere, ...]`, `comparaison_active: dict | None`.
- `criteres.juger_candidat(mesures: Mapping, *, active: Mapping | None) -> VerdictCandidat` : `passe` seulement si **tous** les
  critères à seuil sont tenus, **aucune garde franchie**, **et** (s'il existe une version active) le candidat **égale ou
  bat** la version active sur C1 et C3 et sur les règles fixes (§ 8).
- `wisp modele evaluer <nom> <version> --instantane-eval <nom> [--graines 1-5]` : charge le candidat, recalcule C1, C3, C5,
  C6, C7, C9 sur l'instantané d'évaluation (hôtes et jours **absents** de l'entraînement du manifeste, sinon refus), écrit
  `rapport.json` (`registre.ecrire_rapport`) et affiche le tableau des critères ; code 0 même si `echoue` (c'est un
  résultat), 2 si l'entrée est invalide. `wisp modele activer <nom> <version>` : refuse (code 2, message) sans rapport
  `passe`, avec un rapport vieux de plus que le candidat (empreinte des poids différente), ou si le rapport cite un
  instantané d'évaluation qui chevauche l'entraînement.

- [ ] **Step 1: Write the failing tests** — `test_les_seuils_du_code_egalent_ceux_du_document_v2`, `test_un_critere_non_tenu_fait_echouer`,
  **`test_le_juge_refuse_un_candidat_qui_franchit_une_garde`** (cas 4 : un candidat de test qui bat les témoins en perte
  logarithmique mais propose, dans le rejeu, un cran sous le niveau atteint et un multiplicateur 0,5 : `passe == False`,
  C5 non tenu, `activer` refuse avec le code 2), `test_un_candidat_moins_bon_que_l_actif_ne_s_active_pas` (§ 8 : « égale ou
  bat »), `test_activer_sans_rapport_est_refuse`, `test_activer_refuse_un_rapport_perime` (poids changés après l'évaluation),
  `test_evaluer_refuse_des_hotes_vus_a_l_entrainement`, `test_evaluer_ecrit_le_rapport_et_ne_modifie_pas_le_manifeste`,
  `test_activer_puis_revenir_de_bout_en_bout` (candidat qui passe : actif ; `charger_decideur` le rend ; `revenir` : `None`
  ou la version précédente).
- [ ] **Step 2: Run** `uv run pytest tests/test_ia_criteres.py tests/test_cli_modele.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** la même commande → PASS.
- [ ] **Step 5: Commit** — `git commit -m "IA : le juge de candidat, critères en code, activation refusée sans verdict"`.

**Écart (tâche 13, fait) :** `wisp modele evaluer` mesure C3, C5, C6 et J par **rejeu sur le simulateur** (hôtes `hote-NNN.localhost`,
`--monde` pour la graine du monde) ; sans ces hôtes dans l'instantané d'évaluation, ces mesures restent « non mesuré » et le
verdict est `echoue`. C2 et C8 ne sont pas recalculés par la commande : C2 vient des scripts de mesure, C8 de la suite de tests.

### Tâche 14 : Mesure réelle sur le faux site (vrai moteur, vrai Chrome)

**Files:**
- Create: `scripts/mesure_decision.py`
- Test: `tests/test_mesure_decision.py` (la logique de découpage et d'agrégation, sans Chrome)

**Interfaces:** même mode d'emploi que la partie 1 (`scripts/mesure_memoire.py`) :
`uv run python scripts/mesure_decision.py --repetitions 5 --graine 1 --par-lancement 2`, puis la même commande avec
`--dossier <dossier affiché>` jusqu'à la fin. Unité = un hôte simulé (ou une famille en cas de repli de la tâche 6) × une
graine ; trois passes d'une unité : `regles-fixes`, `regles-memoire` (`--cerveau`), `bandit` (`--cerveau` avec le candidat
activé **dans un registre de test**, jamais celui de l'utilisateur). Le candidat est entraîné avant sur la collecte
simulée plus une collecte réelle d'exploration sur le faux site (tâche 7, mode `faux-site`). Mesures par passe : requêtes
(`/rc/`), pages récoltées, enregistrements identiques (M5 de la partie 1), montées évitables (M1), secondes, processeur,
mémoire de pointe, `gardes_franchies`, épisodes sans `version_politique`. Résultats : section `reel` du document de la
tâche 15, plus le tableau daté de **calibration des coûts du simulateur** (secondes réelles par cran) qui sert à
préparer une version 3 des objectifs, sans toucher à la version 2.
La machine peut être chargée par un autre travail : les comptes valent, les durées et ressources sont dites indicatives.

- [ ] **Step 1: Write the failing tests** — `test_decoupage_en_unites_et_reprise` (la reprise refuse une unité incomplète),
  `test_agregation_c2_taux_et_requetes_par_page`, `test_la_section_reel_est_ecrite_sans_retouche_manuelle`,
  `test_une_passe_bandit_sans_version_est_comptee_comme_defaut`.
- [ ] **Step 2: Run** `uv run pytest tests/test_mesure_decision.py -q` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest tests/test_mesure_decision.py -q` → PASS, puis la mesure complète comme ci-dessus
  (lancée en tâche de fond, plusieurs lancements de moins de 9 minutes) → le script écrit sa section.
- [ ] **Step 5: Commit** — `git commit -m "Mesure : décision sur le faux site à hôtes simulés avec un vrai Chrome (règles fixes, règles de mémoire, bandit)"`.

**Écart (tâche 14, fait) :** (a) deux défauts de banc trouvés à la première vraie mesure : Chrome ne joignait pas les hôtes
`*.localhost` à travers le verrou réseau (règle `localhost` ajoutée à `base.liste_directe`, avec test), et un 403 ou un 429
voulu du faux site mettait l'identité en alerte ou la bannissait (remise en service entre les passes, `_remettre_en_service`) ;
(b) 5 unités seulement : C2 se lit sur les médianes, sans intervalle de bootstrap ; (c) 6 hôtes d'entraînement réels
(`chrome-t-NNN`), dont un peut perdre ses épisodes si le faux site bannit son identité.

### Tâche 15 : Rapport chiffré, documentation et mémoire du projet

**Files:**
- Create: `docs/essais/decision-partie2-<AAAA-MM-JJ>.md` (**écrit par les scripts** des tâches 12 et 14, une section chacun,
  jamais retouché à la main), `docs/decision.md` (guide : points de décision, exploration, registre, commandes
  `wisp modele`, gardes, comment rejouer)
- Modify: `AGENTS.md` (commandes vérifiées, carte du code de la partie 2, pièges), `README.md` (une phrase), `notes/ia/journal.md`
  (entrée en ajout), `notes/ia/questions-ouvertes.md` (en ajout)
- Test: `tests/test_documents_decision.py`

**Contenu du rapport** (chaque section dit : instantané et empreinte, commit, graine, répétitions) : conditions ; **C1** perte
logarithmique du bandit contre `FrequenceHote` en ligne et `FrequenceHoteAction`, par hôte jamais vu et par période, avec
intervalles ; **C2** taux de récolte et requêtes par page (simulateur et Chrome réel) ; **C3** part du cran suffisant après
20 épisodes avec Wilson ; **C4** tableau des ablations (prédiction et rejeu) ; **estimateurs hors politique** (IPW, SNIPW,
DR, ESS, écrêtage) contre la valeur vraie du simulateur ; **couverture** après exploration (les 7 couples sans épisode de
la partie 1 : combien en ont maintenant, avec leur propension minimale) ; **C5** gardes franchies ; **C6** journal ;
**C7** latence (médiane, 99ᵉ centile) ; **C8** suite verte ; **C9** empreintes ; **Lecture et limites** : banc synthétique,
fournisseur relié à la famille par construction (résultat synthétique), sim-à-réel mesuré par la parité, aucun site réel exploré, points
`rythme` et `retrait` appris sur le seul banc ; et, **en clair, quels critères sont tenus et lesquels ne le sont pas**
(la partie 2 n'est annoncée terminée que si tous les critères à seuil le sont ; sinon le rapport le dit avec la cause).

- [ ] **Step 1: Write the failing tests** — `test_le_rapport_cite_commit_graine_et_empreinte`, `test_le_rapport_a_une_ligne_par_critere_c1_a_c9`,
  `test_le_guide_nomme_chaque_commande_wisp_modele`, `test_aucun_nom_interdit_dans_les_documents` (regex de la tâche 1 sur
  `docs/`, `AGENTS.md`, `README.md`, `src/`, `tests/`, `scripts/`).
- [ ] **Step 2: Run** `uv run pytest tests/test_documents_decision.py -q` → FAIL.
- [ ] **Step 3: Assembler** le rapport (sections des tâches 12 et 14), écrire le guide, mettre à jour `AGENTS.md` (« Commandes
  vérifiées » : `wisp modele …`, `scripts/mesure_decision_hors_ligne.py`, `scripts/mesure_decision.py`), le journal et les
  questions.
- [ ] **Step 4: Run** `uv run pytest tests/test_documents_decision.py -q` → PASS.
- [ ] **Step 5: Vérification finale** (voir ci-dessous), puis commit — `git commit -m "Décision partie 2 : rapport chiffré, guide, mémoire du projet"`.

**Écart (tâche 15, fait) :** le script `scripts/mesure_decision_synthese.py` (non prévu) écrit la section `limites` du rapport :
tableau C1 à C9, estimateurs contre la valeur vraie, couverture, limites ; le rapport reste ainsi écrit par des scripts.

## Vérification finale (avant d'annoncer « fait »)
```bash
uv run ruff check src tests scripts && uv run ruff format --check src tests scripts   # propres
uv run pytest -q -m "not integration"                                                  # vert (environ 4 min)
uv run pytest -q                                                                       # vert, Chrome compris (environ 6 min)
uv run python scripts/mesure_decision_hors_ligne.py --graines 1-5 --hotes-entrainement 60 --hotes-evaluation 30 --epsilon 0.15
uv run python scripts/mesure_decision.py --repetitions 5 --graine 1 --par-lancement 2  # puis --dossier … jusqu'à la fin
# contrôle des noms interdits (commande du brief de l'exécutant, comme en partie 1) sur docs src tests scripts AGENTS.md README.md : sortie vide
git -C . status --short                                                                # rien d'oublié
```
Critère de fin (§ 9, traduit) : C1 à C9 tenus, ou rapport qui dit lesquels ne le sont pas et pourquoi.

## Questions pour l’équipe (écrites dans `notes/ia/questions-ouvertes.md` en tâche 15)
1. **Sites d'expérience réels** : `experiences/sites-autorises.yaml` reste vide (faux site et laboratoire seulement).
   Recommandation : le laisser vide jusqu'au verdict de cette partie ; ajouter un site (avec son `autorisation` écrite)
   seulement s'il le veut.
2. **Colab** : recommandation : ne pas l'utiliser pour cette partie (aucun gain) ; à la partie des encodeurs et du modèle
   du monde, n'y envoyer que la partition `banc`. Accord à confirmer.
   *(Décisions de la coordination : 1. exploration sur sites réels : non ; 2. Colab : pas utilisé pour cette partie.)*

---

## Annexe — relecture indépendante : constat → décision
Les 12 constats sont **retenus** (0 écarté) ; chacun a été vérifié dans le code avant d'être accepté.

| # | Gravité | Constat | Preuve vérifiée | Décision (voir « Corrections ») |
|---|---|---|---|---|
| 1 | Bloquant | Thompson explore hors des sites autorisés | le plan faisait tirer les poids à chaque décision, seul le mélange ε était coupé | n° 1 : exploitation déterministe sans permission, permission testée avant tout tirage |
| 2 | Bloquant | propension estimée, pas celle du tirage | l'action venait d'un tirage, la probabilité de 64 autres | n° 1 : distribution d'abord, action tirée dedans, propension exacte |
| 3 | Bloquant | C3 impossible après `navigateur-identite` | `escalade._niveau` ne redescend jamais dans une passe | n° 3 : vérité = max(suffisant, niveau atteint) ; fenêtre 21-60 ; bootstrap par hôtes |
| 4 | Bloquant | journal sans identité ni liaison, instantanés sans décisions | table du plan sans `identite` ; `geler` ne lit que les épisodes | n° 4 : colonnes de liaison, censure, `decisions.jsonl` dans l'instantané |
| 5 | Bloquant | récompense du retrait inobservable | l'identité retirée n'a plus de pages suivantes | n° 2 : récompense observable (bannissement constaté, coût du retrait) |
| 6 | Bloquant | l'activation ne produit pas toutes ses preuves | `evaluer` ne calculait ni C2 ni C4 ; comparaison à l'actif sur C1/C3 seulement | n° 11 : rapport complet lié aux poids, comparaison sur toutes les mesures |
| 7 | Important | ralentir sans effet dans le simulateur | la limite comptait des tentatives par fenêtre de 10 tentatives | n° 5 : horloge simulée et fenêtre en secondes |
| 8 | Important | IPW et « valeur vraie » ne mesurent pas la même chose | contextes dépendants des actions passées | n° 6 : valeur immédiate sur contextes fixes ; séquentiel mesuré par rejeu |
| 9 | Important | garanties statistiques injustifiées | écrêtage biaisé, DR sans données de modèle séparées | n° 7 : écrêté et non écrêté, mesures sur plusieurs simulations, validation croisée |
| 10 | Important | faits figés dans le moteur, évolutifs dans l'évaluation | `parcours._faits_de` garde le premier résultat du lancement | n° 8 : même règle des deux côtés (faits figés par passe), test de parité |
| 11 | Important | séparation entraînement/évaluation non protégée jusqu'au bout | pas de lot final ; hôtes Chrome non définis | n° 9 : trois lots, graines figées, mémoire initiale vide |
| 12 | Important | la parité Chrome ne valide pas la généralisation | `producteur._Hote.fournisseur` n'est connu qu'après un verdict | n° 10 : parité des observations, banc décorrélé, « plafond » retiré |
