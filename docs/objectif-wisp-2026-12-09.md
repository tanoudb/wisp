# Objectif Wisp — ce que le produit doit faire, et être capable de faire

Document de travail du 2026-12-09. Il fixe la cible **concrète** : les capacités attendues, leur critère d'acceptation,
l'état réel du code, et le prochain jalon mesurable. Il ne remplace pas `docs/DECISIONS.md` : il dit où l'on va.

## Mission, en une phrase

À partir d'une adresse et d'une demande en français, **produire des données propres, reproductibles et vérifiées sur des
cibles autorisées, en choisissant seul la meilleure méthode** — et s'arrêter proprement, avec la cause nommée, quand un
contrôle d'accès s'y oppose.

Le succès n'est pas « passer partout ». Le succès est : **sur le périmètre autorisé, presque tout passe, rien n'est
faux, et ce qui bloque est expliqué avec une route de repli.**

## Les neuf capacités attendues

| # | Capacité | Critère d'acceptation | État (09/12) |
|---|---|---|---|
| C1 | **Comprendre la demande** : champs typés, ambiguïtés jamais devinées, inconnues dites | une demande en français donne des champs et des ambiguïtés explicites, sans modèle de langue | en place (`demande.py`) |
| C2 | **Auditer une cible sans la récolter** : méthode recommandée, protection nommée, plan | `wisp profiler` dit la méthode, le fournisseur et la raison en une sortie lisible | en place (`profil.py`, `plan.py`) |
| C3 | **Choisir la méthode** : API JSON → JSON embarqué (JSON-LD, Next.js) → HTML → liste puis fiches → page rendue → sitemap | la méthode retenue est la moins chère qui atteint le seuil de complétude, et elle est écrite dans la recette | en place (M1–M9) |
| C4 | **Écrire une recette reproductible**, la prouver sur un échantillon, la réparer quand le site change | recette YAML relue, essai sur échantillon, réparation qui retrouve un champ déplacé ou renommé | en place (`fabrique.py`, `reparation.py`) |
| C5 | **Récolter à l'échelle** : pagination, dédoublonnage, reprise, débit, mémoire des pages | 10 pages ou 10 000 lignes sans doublon, reprise sans relire, cadence tenue | en place (`parcours.py`, `pagination.py`, `etat.py`) |
| C6 | **Qualité** : complétude, formats, zéro faux plein, alertes lisibles | 20 lignes relues à la main : 0 valeur fausse ; alerte dès qu'un champ perd 20 points de complétude | en place, quelques cas ouverts (`qualite.py`) |
| C7 | **Blocages** : détecter (fournisseur, défi vs refus), monter ce qui peut l'être (transport, navigateur), s'arrêter sans insister, garder les données, expliquer, reprendre | un 403/défi donne un arrêt avec fournisseur et nature, les lignes déjà lues sont écrites, `reprendre` finit | **renforcé le 09/12** ; F4/F5 ouverts |
| C8 | **Routes de repli légitimes** : API officielle, sitemap, flux, dataset, intervention humaine | pour chaque cible bloquée du lot, une route est écrite et testée | partiel (APIs Shopify/Woo, sitemaps, `--humain`) |
| C9 | **Se mesurer** : banc reproductible, taux par cible, avant/après, non-régression | un rapport chiffré, mêmes cibles et mêmes graines, rejouable | scripts en place, pas encore de tableau de bord unique |

## Les quatre demandes du 09/12 (autonomie, service, multi-source, Linux)

| Demande | Ce que ça veut dire dans le produit | Aujourd'hui | Manque |
|---|---|---|---|
| **Un objectif, et Wisp fait tout ce qu'il faut** | à partir d'une demande, il choisit la méthode, récolte, répare, reprend et rend compte, seul | `wisp "<demande>"` + plan + fabrique + réparation + mémoire des méthodes | une **mission** persistante (objectif + cibles + budget + rapport) qui survit aux runs |
| **La même cible, indéfiniment** | relire une cible en boucle, filtrer les nouveautés, alerter, reprendre après un blocage | `wisp recolte veiller` (N recettes, cycles, backoff, journal, `--continuer-sur-alerte`, heures calmes `--heures-calmes` le 19/12, santé `sante.json` le 19/12, budget par hôte entre cycles `--budget FICHIER.json` / `--plafond HOTE=N` le 19/12) | supervision de service (systemd/Docker), dédup d'alertes après redémarrage |
| **Plusieurs sources à la fois** | choisir la source la moins protégée et la moins chère, borner le volume, recouper les valeurs | `sources.py` (sélection, budget, recoupement) **hors ligne** ; `marchands` ; veille multi-recettes | brancher `sources` dans la récolte et dans le rapport |
| **Linux, serveur** | tourner sans écran, redémarrer seul, journaliser, se mettre à jour sans perdre l'état | image Docker + `docs/serveur.md` + banc du conteneur ; unité systemd `deploy/` (09/12) | valider le service sur une vraie machine, Chromium sous systemd |

### Le contrat d'autonomie

« Absolument tout ce qu'il faut » se lit dans ce contrat, pas au-delà.

**Wisp décide seul :**

1. la méthode (API, JSON embarqué, HTML, liste puis fiches, page rendue, sitemap) ;
2. le transport et le cran (nu, empreinte, `stealthplex`, navigateur), dans les limites de la recette ;
3. le rythme, les pauses, les reprises (`Retry-After`, backoff, `trop_longue`) ;
4. la réparation d'une recette cassée, ou le retour au plan complet ;
5. la pagination, le dédoublonnage, la reprise, la lecture d'avance ;
6. la source, quand plusieurs sont déclarées (moins protégée, moins chère, dans le budget) ;
7. l'arrêt : contrôle d'accès qui résiste, qualité qui chute, budget atteint ;
8. le rapport : cause, fournisseur, données gardées, prochaine action.

**Wisp ne décide jamais seul :**

1. franchir un CAPTCHA, forger un jeton, résoudre un défi par un service tiers ;
2. changer d'identité ou d'IP pour échapper à un bannissement ;
3. sortir du périmètre autorisé, ou ignorer l'absence d'autorisation hors `--godmode` explicite ;
4. inventer une valeur, ou masquer un échec pour « faire passer » la passe ;
5. dépasser un budget d'hôte ou une limite de débit fixée.

**Ce qui déclenche une alerte humaine** : défi non franchi, 401/403/407/451, bannissement, qualité bloquée, budget
atteint, site changé et irréparable.



## Les niveaux de maturité (où en est le produit)

- **N1 — Site classique** (HTML, API, JSON embarqué, pagination, liste puis fiches) : acquis.
- **N2 — Site écrit en JavaScript** (page rendue par Chrome, chargement par lots, appels d'API observés) : acquis.
- **N3 — Site protégé** (Cloudflare, DataDome, Akamai, PerimeterX, Imperva, AWS WAF, Kasada) : détection acquise,
  montée de cran acquise, arrêt expliqué acquis ; **le franchissement d'un vrai CAPTCHA reste hors produit**.
- **N4 — Site changeant** (réparation, mémoire des méthodes, décision apprise) : acquis, mesures en cours.
- **N5 — Portefeuille de cibles** (plusieurs sources pour la même donnée, budget, recoupement) : conçu
  (`docs/conception-multi-source-2026-12-08.md`, `sources.py`), **pas encore branché**.

## La ligne dure (hors objectif, non négociable)

Les cinq points du contrat ci-dessus sont la ligne dure. Raison : un défi est un contrôle d'accès ; le franchir
automatiquement engage l'utilisateur (CGU, droit) et fabrique des succès qui ne tiennent pas. Un arrêt net et nommé vaut
mieux qu'un faux résultat.

## Le prochain jalon, mesurable (J1)

**« Mesurer, puis corriger les trois premières causes d'échec qui ne sont pas de l'anti-bot. »**

1. Rejouer un lot de référence de cibles **autorisées** (le lot des 43 cibles du 09/12, ou la liste que tu fournis),
   avec les mêmes réglages que le banc : `scripts/banc_sites_reels.py` + `scripts/rejouer_essais.py --a-blanc`.
2. Écrire `docs/essais/objectif-<date>.md` : taux par cible, cause de chaque échec, et la définition de « réussi »
   ci-dessous.
3. Corriger les **trois** causes les plus fréquentes hors anti-bot (recette, lien, pagination, JS, qualité), chacune avec
   son test.
4. Rejouer et publier l'écart, sans changer les seuils après avoir vu le résultat.

**Définition de « réussi »** (à valider) : passe `code=0`, aucune alerte de blocage, ≥ 95 % des lignes attendues avec
les champs demandés non vides, 0 valeur fausse sur 20 lignes relues, et pour chaque cible bloquée une route de repli
écrite.

### J2 — Tenir une cible en service sous Linux (écrit le 09/12)

`deploy/wisp-veille.service` + `deploy/wisp-veille.sh` + `/etc/wisp/wisp.env` : veille en boucle, `Restart=always`,
`--continuer-sur-alerte`, `--robots`, journal systemd, état hors du dépôt. **Fait le 09/12** : lanceur joué de bout en
bout sur un site local (deux cycles, vraie commande, journal à deux entrées), `SIGTERM` arrête proprement après la passe
en cours, et une passe `limitee` ne bloque plus le cycle suivant (`Options.nouvelle_passe`). Reste : une vraie machine,
Chromium sous systemd, et un cycle de 24 h.

### J3 — Plusieurs sources pour la même donnée

Brancher `sources.py` (choix de la source, budget, recoupement) dans la récolte et dans le bilan : une ligne de rapport
par source, la divergence dite, jamais une valeur inventée. **Le budget persistant entre deux passes est fait le 19/12**
(`scripts/recolter_sources.py --budget`, `sources.sauver_budget` / `charger_budget`, `tests/test_budget_persistant.py`).
**La déclaration `sources:` dans la recette et le budget par hôte dans `parcours` sont faits le 19/12**
(`recettes.SourceDeclaree`, `Options.budget`, `parcours/pages.py` : chaque page demandée comptée, `choisir_source`
avant la page suivante, la source à son seuil arrête sa passe ; `wisp recolte lancer <recette>` joue toutes les
sources en une seule commande, `boucle.lancer_sources`, recoupement `fusion.jsonl` / `divergences.md` ; tests
`tests/test_recettes_sources.py`, `tests/test_budget_parcours.py`, `tests/test_multisource_recolte.py`, rapport
`docs/essais/sources-recette-2026-12-19.md`). **Le budget gardé entre deux commandes pour la recette est fait le
19/12** (`wisp recolte lancer <recette> --budget FICHIER.json`, relu avant la première source et écrit à la fin ;
tests `tests/test_budget_recette.py`, rapport `docs/essais/budget-recette-2026-12-19.md`). **Le bilan de qualité de
la commande multi-source est fait le 19/12** (`<sortie>/resume.json` : `sources` une ligne par source dans l'ordre
de `selectionner` — `nom`, `hote`, `code`, `retenue`, `raison`, `pages`, `enregistrements`, `qualite` relus dans
le `resume.json` de la dernière passe de la source, `null` sans passe —, `fusion` `{entites, divergences}` ou
`null` ; tests `tests/test_bilan_multi_source.py`, rapport `docs/essais/bilan-multi-source-2026-12-19.md`).
**Le budget de volume par hôte entre deux cycles de la veille est fait le 19/12**
(`wisp recolte veiller --budget FICHIER.json --plafond HOTE=N` : un seul `sources.BudgetVolume` par
commande, relu avant toute page et écrit dans un `finally` ; avant chaque cycle, un hôte à son seuil n'est
pas relu, la veille attend sa fenêtre — ligne `budget` au journal, `BilanVeille.attentes_budget`,
`SIGTERM` réveille —, `veille.attente_du_budget`, `BudgetVolume.attente_pour`, aucun plafond par défaut ;
tests `tests/test_budget_veille.py`, rapport `docs/essais/budget-veille-2026-12-19.md`). La question du
plafond par défaut par hôte (décision de conduite) reste dans `notes/ia/questions-ouvertes.md`.
L'appariement des entités sans clé commune est fait le 19/12 aussi (`docs/appariement-entites.md`).

## Ce qu'il me faut de toi pour lancer J1

1. **La liste des cibles autorisées** (ou confirmer le lot des 43) et, pour chacune, le droit d'accès (la ligne
   `autorisation`).
2. **Ce qu'est une récolte réussie** pour ton usage : nombre de lignes attendu, champs obligatoires, fraîcheur.
3. **Le volume et l'usage** : une fois, tous les jours, pour un client ? Cela décide du budget par hôte et du rythme.

Sans ces trois réponses, J1 se limite au banc local (faux sites) : utile, mais il ne prouve pas le produit.
