# Plan d'architecture — Wisp Ultimate (2026-12-10)

Ce document remplace et étend `docs/architecture-souveraine-2026-12-09.md`. Il répond à la vision **complète** de
Wisp : autonome, résilient, souverain, capable de passer les défis et de ne pas se faire détecter, **sans dépendre
d'aucune API externe pour le cœur**. Il est écrit pour être **exécutable** : chaque étape nomme les fichiers à créer
ou modifier, sa dépendance (avec licence), son test et son critère d'acceptation.

---

## 1. Ce qui change par rapport au plan du 09/12

Le plan du 09/12 excluait deux briques. Ta directive du 10/12 les réintègre, avec une sémantique précise :

| Brique | 09/12 (« hors périmètre ») | 10/12 (Wisp Ultimate) |
|---|---|---|
| **Résolution de défis / CAPTCHA** | aucun solveur, aucun service tiers | **deux voies** : (1) navigateur furtif pour que le défi ne se déclenche pas ; (2) résolution explicite quand le défi est inévitable, **déléguée à un solveur optionnel** (SurSolver, CapSolver) si l'utilisateur fournit une clé — le cœur n'en dépend jamais |
| **Empreinte / anti-détection** | pas de forge d'empreinte | **verrouiller un profil cohérent multi-couches** (TLS JA3/JA4, en-têtes, UA, Client Hints, WebGL, Canvas, timezone, locale, viewport) et le **maintenir** cohérent dans le temps |

Le reste de la vision (sessions, identités qui s'usent, proxies, parsing adaptatif, IA locale, multi-source, serveur)
était déjà planifié et est repris tel quel.

## 2. La ligne dure révisée (non négociable)

La réintégration des deux briques ne lève pas toutes les gardes. Ce qui suit reste **dur** :

1. **Le cœur ne dépend d'aucun service externe ni solveur.** Un solveur est un **adaptateur optionnel** derrière une
   interface, **désactivé par défaut**, activé **seulement** par une option explicite + une clé fournie par
   l'utilisateur (jamais en recette, jamais committée), et **tracé** dans le rapport (`resume.json`).
2. **Aucune licence copyleft dans le cœur distribué** (AGPL/GPL refusées). Les sources « source-available payantes » et
   « sans licence » sont écartées (voir §5).
3. **Cohérence d'empreinte ≠ contrefaçon.** On verrouille **un profil réel cohérent par identité** (vrai navigateur
   Patchright + UA↔Client Hints↔TLS↔WebGL↔Canvas↔timezone↔locale↔viewport alignés). On ne forge pas une empreinte pour
   imiter un appareil précis, et on ne fait pas tourner les IP pour esquiver un bannissement (rotation = infrastructure
   et répartition de charge ; un bannissement = arrêt propre + alerte, comme aujourd'hui).
4. **Tout se teste sur cibles autorisées uniquement** ; aucun test réel sur un site tiers non autorisé.
5. **`--godmode` ne touche jamais au solveur ni aux lignes dures.** Le point d'extension « solveur » que
   `godmode.py` laissait « non pris » est pris ici, mais **hors de la portée de godmode**.

## 3. Les quatre piliers (inchangés)

1. **Souveraineté** — le cœur (récolte, décision, état, recettes) ne dépend d'aucun service. Modèle local, Chrome
   local, SQLite local. Les intégrations externes sont des adaptateurs remplaçables, désactivés par défaut.
2. **Autonomie** — une mission (données + cibles + rythme + sources) se poursuit seule : planifier, récolter, réparer,
   reprendre, rendre compte. L'humain fixe l'objectif et les droits.
3. **Résilience** — état durable, reprise après coupure, réparation quand le site change, budget par hôte, arrêt propre.
4. **Preuve** — chaque capacité se mesure sur un lot autorisé avant d'être annoncée.

## 4. Architecture cible

```
Mission (objectif, cibles, champs, rythme, budget, sources)
   │
   ├── Assistant IA locale (NL → mission, schéma strict)        ← recette_llm.py, à étendre (P6)
   ├── Planificateur (cycles, backoff, budget/hôte, santé, arrêt)  ← à créer/consolider
   │       │
   │       ├── Sources (sélection, budget, recoupement)         ← sources.py + multisource.py, à brancher (P5)
   │       └── Parcours (état SQLite, reprise, qualité, réparation adaptative)
   │               │
   │               ├── Verrou d'empreinte (profil cohérent multi-couches, JA3/JA4, drift)  ← profils/ + furtivite/ (P1)
   │               ├── Transport (nu → empreinte curl_cffi)
   │               ├── StealthPlex (curl_cffi → wreq, HTTP only)     ← à fiabiliser (P2)
   │               └── Navigateur (Patchright Chromium + profil + identité)  ← déjà là
   │                       │
   │                       └── Résolution de défis : clic furtif → solveur optionnel → humain → arrêt  (P3)
   ├── Identités / sessions (profil Chrome, cookies, usure, renouvellement)
   ├── Piscine de proxies (ordonnés, santé, bascule)            ← à créer (P4)
   ├── Adaptateurs officiels (API marchande, sitemap, RSS, flux)  ← à créer (P8)
   └── Rapport (qualité, causes, routes de repli, solveur utilisé, bilan d'objectif)
```

Règle de conduite inchangée : à chaque réponse, `blocage.juger` tranche ; l'escalade ne monte qu'une fois par verdict ;
un défi ou un refus qui résiste **arrête** la passe — sauf la voie de résolution explicite du §6.2, bornée et tracée.

## 5. Les sources analysées — verdict licences (lecture du `LICENSE` au dépôt)

**Règle de licences** : *pas de licence (ou pas de fichier `LICENSE` matérialisant une licence déclarée) = pas acquis = écarté par défaut, jusqu'à preuve écrite d'une licence permissive.*

| # | Source | Licence (lue) | SPDX | Verdict pour Wisp |
|---|---|---|---|---|
| 1 | **Tilion / Fortress** | « Fortress Source Available License 1.1 » (source-available, **déclencheur payant en production**, clé de licence obligatoire) | NOASSERTION | ❌ **ÉCARTÉ**. Le Chromium sous-jacent est BSD-3, mais les patches/SDK Fortress actuels sont source-available payants : incompatible avec un cœur MIT/BSD/Apache. |
| 2 | **StealthPlex** | MIT (métadonnées PyPI) — **aucun fichier LICENSE dans le dépôt** | MIT | ❌ **ÉCARTÉ par défaut** (pas de fichier LICENSE = pas acquis). Réintégrable seulement si l'auteur matérialise une licence permissive. L'idée (chaîne HTTP) est réimplémentée en propre. |
| 3 | **TitanScraper-Pro** | **aucune licence déclarée**, pas de dépôt public | — | ❌ **ÉCARTÉ**. Sans licence, droits réservés. L'idée (« Disguise » = profil cohérent multi-couches) est **déjà implémentée** dans `profils/generateur.py` + `coherence.py`. |
| 4 | **ghostchrome** | MIT | MIT | ✅ OK. **Idée à transposer** (détection du blocage *avant* l'escalade, via la taille/contenu du corps), pas à copier (binaire Go). |
| 5 | **Crawl4AI** | Apache-2.0 | Apache-2.0 | ✅ OK. **Idée à transposer** (proxies ordonnés, retries, fallback). La « chaîne d'escalade » de la consigne relève surtout de Crawl4AI *Cloud* (service payant) ; on implémente la nôtre. |
| 6 | **SurSolver** | MIT (client) | MIT | ✅ OK comme **adaptateur optionnel**. C'est un client d'un **SaaS payant** (clé requise, facturé à la résolution), pas un solveur autonome — exactement la sémantique voulue. |
| 7 | **lbc** | MIT | MIT | ✅ OK. **Confirmation d'usage** (403 = DataDome, proxies résidentiels français), pas de copie (API non officielle, ToS Leboncoin). |

Aucun copyleft (GPL/AGPL) ni LGPL/MPL détecté dans ce lot. Deux sources sont donc écartées pour cause de licence,
ce qui répond à ta consigne « ne pas copier du code sous licence AGPL/GPL » et « vérifier les licences avant
d'intégrer ».

## 6. Les deux briques réintégrées, en détail

### 6.1 Empreinte cohérente (ne pas se faire détecter)

Le constat que tu poses est exact : **un WAF bloque sur l'incohérence entre couches, pas sur une couche seule.** Wisp
verrouille donc **un profil complet par identité** et le maintient :

- **Déjà en place** : `profils/generateur.py` (machine cohérente : OS, GPU, cœurs, mémoire, écran, fonts, timezone,
  locale, canvas_seed, audio_seed, webgl_extensions, UA, Client Hints), `profils/coherence.py` (validation GPU↔OS,
  résolution, fonts, DPR), `furtivite/` (patches JS injectés + UA appliqué en 3 couches : argument de lancement, CDP
  `setUserAgentOverride`, filtre réseau), `rapide.py` (curl_cffi `impersonate` = empreinte TLS/JA3).
- **À consolider (P1)** : un objet unique `ProfilVerrouille` qui **assemble toutes les couches** (y compris la cible
  TLS/JA4, absente aujourd'hui), qui **s'auto-vérifie**, dont l'**empreinte est stable** dans le temps (déjà le but de
  `profils/stockage.py`), et qui **détecte la dérive** (ex. mise à jour de Chromium qui change le renderer WebGL réel).

La cible TLS est la même des deux côtés : le chemin HTTP (`curl_cffi`) et le chemin navigateur (vrai Chrome) doivent
annoncer **le même profil Chrome** — c'est la cohérence JA3/JA4 ↔ UA ↔ Client Hints qui casse la détection.

### 6.2 Résolution de défis (passer les CAPTCHAs)

Deux voies, dans cet ordre, et **rien d'autre** :

1. **Navigateur furtif** (primaire) : un profil verrouillé + un comportement humain (`comportement/`, `sejour.py`,
   `lecture.py`) pour que le défi ne se déclenche pas. C'est déjà le chemin par défaut : `DriverWisp._resoudre_defis`
   clique la case Turnstile/reCAPTCHA et laisse le fournisseur juger le navigateur (jamais un token fabriqué).
2. **Résolution explicite optionnelle** (quand le défi est inévitable) : un **adaptateur solveur** (`solveurs/`) qui
   reçoit un `DeFi` structuré et rend un jeton/cookie, **seulement si** l'utilisateur a fourni une clé et activé
   l'option. Sans clé, Wisp **s'arrête proprement** (comportement actuel conservé).

L'ordre de résolution complet : clic furtif → solveur optionnel → pause humaine (`--humain`) → arrêt propre.

## 7. Modules à créer ou modifier

| Module | État | Rôle | Test |
|---|---|---|---|
| `src/wisp/profils/verrou.py` | **à créer** | `ProfilVerrouille` : assemble UA/CH/JA3-JA4/WebGL/Canvas/tz/locale/viewport/fonts/audio ; `verifier()` (réutilise `coherence`), `empreinte()` (digeste stable), `detection_derive()` | `tests/test_verrou_profil.py` |
| `src/wisp/empreinte/ja4.py` | **à créer** | table cible curl_cffi → JA3/JA4 ; verrouille le chemin HTTP sur la même cible Chrome que le navigateur | `tests/test_ja4.py` + sonde labo `/__signals` |
| `src/wisp/blocage.py` | à modifier | classifieur « fastfetch » : fournisseur + « défi JS ? » sur la taille/contenu du corps, en une requête HTTP bon marché (ghostchrome) | `tests/test_blocage.py` (corpus étendu) |
| `src/wisp/escalade.py` | à modifier | sur `defi` JS ou WAF reconnu, sauter le cran HTTP intermédiaire → navigateur ; corriger les bugs de `analyse-fallback` (cookies, débit, `indisponible`, doublon curl_cffi) | `tests/test_escalade.py`, `test_escalade_stealthplex.py` |
| `src/wisp/moteur_stealthplex.py` | à modifier | continuité de visiteur (cookies entrants/sortants), `indisponible()`, débit par sous-requête ; décision sur la dépendance (voir §8) | `tests/test_stealthplex_continuite.py` |
| `src/wisp/defis/descripteur.py` | **à créer** | `DeFi` structuré (type, fournisseur, sitekey, action, captchaUrl, iframes) émis quand un défi est détecté | `tests/test_defi_descripteur.py` |
| `src/wisp/solveurs/` (base, sursolver, capsolver) | **à créer** | interface `Solveur` (Protocol) ; adaptateurs optionnels à import paresseux, clé-gated, hors chemin critique | `tests/test_solveurs.py`, `test_solveur_gardes.py` |
| `src/wisp/reglage_defis.py` + `moteur.py` | à modifier | ordre de résolution (clic → solveur → humain → arrêt) ; tracé solveur/résultat/coût dans `resume.json` | `tests/test_defis_solveur.py` |
| `src/wisp/proxies.py` | **à créer** | piscine de proxies ordonnés, santé, bascule ; un proxy par identité (Crawl4AI) | `tests/test_proxies.py` |
| `src/wisp/identite.py` | à étendre | politique de clearance (persister dans le profil, ne jamais forger ni reprendre après un blocage frais) | `tests/test_clearance.py` |
| `src/wisp/sources.py` + `multisource.py` + `parcours/` + `recettes.py` + `boucle.py` | **branché le 19/12** | `sources:` dans la recette (`recettes.SourceDeclaree`), budget par hôte dans `parcours` (`Options.budget`, une page demandée comptée, `choisir_source` avant la page suivante, `statut` « budget » à son seuil), une seule commande multi-source (`wisp recolte lancer <recette>`, `boucle.lancer_sources`, recoupement `fusion.jsonl` / `divergences.md`), le bilan de qualité de la commande (`<sortie>/resume.json`, une ligne par source) ; le budget se garde entre deux passes par `scripts/recolter_sources.py --budget` | `tests/test_recettes_sources.py`, `tests/test_budget_parcours.py`, `tests/test_multisource_recolte.py`, `tests/test_budget_persistant.py`, `tests/test_bilan_multi_source.py` |
| `src/wisp/assistant.py` | **à créer** | NL → `Mission` via modèle local (schéma strict, validé par `demande.comprendre` + autorisations) ; boucle de repli structurée | `tests/test_assistant.py`, `test_assistant_repli.py` |
| `src/wisp/adaptateurs/` | **à créer** | sitemap, RSS/Atom, flux partenaire comme méthodes de première classe | `tests/test_adaptateurs.py` |
| `scripts/audit_licences.py` + `docs/licences.md` | à mettre à jour | ajouter le verdict des 7 sources (§5) | `tests/test_audit_licences.py` |
| `deploy/` | consolidé (09/12) | service systemd/Docker, SIGTERM, cycles | E2E local + conteneur |

## 8. Dépendances et licences

Politique (rappel) : **cœur** MIT/BSD/Apache-2.0/PSF seulement ; AGPL/GPL refusées ; **pas de licence (ou pas de
fichier `LICENSE`) = pas acquis = écarté par défaut** ; toute intégration externe est un **adaptateur optionnel**
désactivé par défaut ; tout ajout passe par `scripts/audit_licences.py` et est consigné.

### Cœur (déjà présent, à conserver)

| Dépendance | Licence | Usage |
|---|---|---|
| `httpx` | BSD-3-Clause | transport nu |
| `parsel` | BSD-3-Clause | sélecteurs |
| `pydantic` | MIT | schémas |
| `PyYAML` | MIT | recettes, missions |
| `patchright` | Apache-2.0 | navigateur furtif (Chromium patché) |
| `curl-cffi` | MIT | empreinte TLS (JA3) du chemin HTTP |

### À ajouter (optionnels, jamais dans le chemin critique)

| Dépendance | Licence | Usage | Défaut |
|---|---|---|---|
| `sursolver` (client) | MIT | adaptateur solveur optionnel (DataDome slider, Turnstile, reCAPTCHA) — **SaaS payant, clé requise** | désactivé |
| `cap-solver` (client) | à vérifier (MIT attendu) | adaptateur solveur générique (tokens) | désactivé |
| `wreq` | MIT/Apache-2.0 (à confirmer) | 2ᵉ moteur HTTP du repli `stealthplex` | désactivé |

### Inspiration seulement (aucune dépendance, aucune copie)

| Source | Licence | Idée retenue |
|---|---|---|
| Crawl4AI | Apache-2.0 | proxies ordonnés + retries + fallback final |
| ghostchrome | MIT | détection du blocage *avant* l'escalade (taille/contenu) |
| lbc | MIT | confirmation : 403 = DataDome, IP/proxies résidentiels FR |

### Écartés pour cause de licence (décision)

| Source | Licence | Raison |
|---|---|---|
| Tilion / Fortress | Source Available 1.1 (payant en prod) | incompatible cœur permissif ; l'idée « patch natif » est réalisée par Patchright + notre couche CDP/JS |
| TitanScraper-Pro | aucune | droits réservés ; l'idée « Disguise » est déjà implémentée dans `profils/` |
| StealthPlex | MIT déclaré, `LICENSE` absent | pas de fichier LICENSE = pas acquis ; la chaîne HTTP est réimplémentée en propre |

## 9. Ordre d'implémentation (chaque étape produit du code testable)

Chaque phase est **indépendante** là où c'est possible, testable hors ligne, et ne casse pas la précédente.

### P0 — Socle (déjà fait, à consolider)
Mission persistante (`mission.py`), multi-source partiel (`sources.py`, `multisource.py`), service 80 % (`deploy/`),
audit de licences (`scripts/audit_licences.py`).
*Action* : mettre à jour `docs/licences.md` avec le verdict des 7 sources (§5).
*Acceptation* : `scripts/audit_licences.py` refuse un paquet copyleft ou sans licence ; l'inventaire est écrit.

### P1 — Verrou d'empreinte cohérente (fondation anti-détection)
1. `profils/verrou.py` : `ProfilVerrouille` (assemble toutes les couches + digeste stable + `verifier()`).
2. `empreinte/ja4.py` : cible JA3/JA4 partagée HTTP/navigateur ; sonde labo `/__signals` pour vérifier.
3. `detection_derive()` : re-verrouillage à la mise à jour de Chromium.
*Acceptation* : génération déterministe, 0 anomalie de cohérence, digeste stable après serialize/deserialize,
JA3/JA4 du chemin HTTP = cible du profil navigateur (vérifié sur le labo T0).

### P2 — Détection avant escalade + chaîne de repli fiabilisée
1. `blocage.py` : classifieur « fastfetch » (fournisseur + « défi JS ? » sur la taille/contenu).
2. `escalade.py` : sauter le cran HTTP sur un défi JS / WAF reconnu ; corriger les bugs de `analyse-fallback`.
3. `moteur_stealthplex.py` : cookies, `indisponible()`, débit, décision de dépendance.
*Acceptation* : une page sans blocs rendus par JS atteint le navigateur ; un défi DataDome identifié en une requête
HTTP va directement au navigateur (aucune requête HTTP superflue) ; la continuité de visiteur est tenue.

### P3 — Résolution de défis (solveur optionnel)
1. `defis/descripteur.py` : `DeFi` structuré.
2. `solveurs/` : interface + `sursolver.py` + `capsolver.py` (imports paresseux, clé-gated).
3. `reglage_defis.py` + `moteur.py` : ordre clic → solveur → humain → arrêt ; tracé dans `resume.json`.
4. Gardes : godmode n'active jamais le solveur ; périmètre/autorisation avant tout appel ; clé hors recette.
*Acceptation* : sans clé, comportement identique à aujourd'hui (arrêt propre) ; avec clé + option, un faux solveur rend
le jeton et le rapport le trace ; un paquet `sursolver` absent ne casse rien (import paresseux).

### P4 — Sessions, identités, proxies (tenir dans le temps)
1. `proxies.py` : piscine ordonnée, santé, bascule (rotation = charge, jamais bannissement).
2. `identite.py` : politique de clearance explicite.
*Acceptation* : serveur local qui pose un cookie, coupure, reprise sans relire l'entrée ; un blocage n'ouvre aucune
autre identité ; un proxy en échec bascule, sans jamais esquiver un bannissement.

### P5 — Multi-source branché dans la récolte
Brancher `sources:` dans la recette et le budget dans `parcours` ; une ligne de rapport par source, divergence dite.
**Fait le 19/12** : `sources:` dans la recette (`recettes.SourceDeclaree`), budget par hôte dans `parcours`
(`Options.budget` : `BudgetVolume.enregistrer` à chaque page demandée, `sources.choisir_source` avant la page suivante,
la source à son seuil arrête sa passe en `statut` « budget »), une seule commande multi-source
(`wisp recolte lancer <recette>`, `boucle.lancer_sources`, `multisource.executer(..., compter=False)`), recoupement
`fusion/fusion.jsonl` + `fusion/divergences.md` (aucune valeur inventée), une ligne par source (`multisource.decrire`) ;
rapport `docs/essais/sources-recette-2026-12-19.md`. Fait le 19/12 : `--budget FICHIER.json` sur
`wisp recolte lancer <recette>` garde le budget entre deux commandes (`tests/test_budget_recette.py`, rapport
`docs/essais/budget-recette-2026-12-19.md`). Fait le 19/12 : le bilan de qualité de la commande (`<sortie>/resume.json` :
`sources` une ligne par source dans l'ordre de `selectionner` — `nom`, `hote`, `code`, `retenue`, `raison`,
`pages`, `enregistrements`, `qualite` relus dans le `resume.json` de la dernière passe, `null` sans passe —, `fusion`
`{entites, divergences}` ou `null` ; `tests/test_bilan_multi_source.py`, rapport
`docs/essais/bilan-multi-source-2026-12-19.md`).
*Acceptation* : deux faux sites, un bloqué → bascule ; le rapport nomme la source et la divergence ; aucune valeur
inventée.

### P6 — IA locale complète (interface + adaptateur)
1. `assistant.py` : NL → `Mission` (modèle local, schéma strict, validé). Le modèle ne choisit jamais moteur/solveur/
   autorisation/défi.
2. Boucle de repli : quand une passe bloque, le modèle propose une **route de repli structurée** (autre source, sitemap,
   API officielle, intervention humaine), jamais une action de contournement.
*Acceptation* : faux serveur OpenAI, réponse hostile/refusée, une seule relance ; la mission reste relue et bornée.

### P7 — Navigateur natif (Fortress) — **écarté pour cause de licence**
Fortress est sous licence source-available payante (§5) : **aucune intégration**. Patchright (Apache-2.0) reste le
navigateur ; les patches natifs sont réalisés par Patchright + la couche CDP/JS (`furtivite/`). Option future (hors
ce plan) : contribuer nos propres patches Chromium sous licence permissive. *Aucun code, une décision documentée.*

### P8 — Adaptateurs officiels (routes de repli légitimes)
`adaptateurs/` : sitemap, RSS/Atom, flux partenaire (JSON/CSV), API marchandes (`marchands.py`).
*Acceptation* : flux de test, pagination, champs, arrêt propre sur format inconnu.

### P9 — Matrice de test autorisée + preuve (à refaire à chaque phase)
Cibles : DataDome Bot Bounty, ScrapingCourse, books.toscrape, labo local (T0), sites personnels, faux sites locaux.
`scripts/bilan_objectif.py` : taux par cible, cause de chaque échec, routes de repli, non-régression.
*Acceptation* : rapport chiffré, aucune cible non autorisée ; « réussi » = code 0, ≥ 95 % des lignes attendues non
vides, 0 valeur fausse sur 20 lignes relues, et pour chaque cible bloquée une route de repli écrite.

**Parallélisation possible** : P1 et P4 sont indépendants ; P3 dépend de P3.1 seulement ; P5, P6, P8 sont
indépendants entre eux une fois P0 posé ; P2 s'appuie sur P1 pour la cohérence.

## 10. Ce que ça donne sur un site protégé

- **Autorisé et prévu pour** (DataDome bounty, ScrapingCourse) : on mesure la détection, l'escalade, l'arrêt, et —
  si et seulement si l'utilisateur a fourni une clé de solveur — la résolution explicite, bornée et tracée.
- **Autorisé par le propriétaire** (ton site, un partenaire) : session persistante, rythme, budget, reprise.
- **Non autorisé / protégé** : Wisp s'arrête, nomme le fournisseur et la nature, garde les données déjà lues, et
  propose la route de repli (API officielle, flux, dataset, intervention humaine).

## 11. Risques et décisions ouvertes (à trancher par l’équipe)

1. **Fortress écarté** : confirmer que Patchright + couche CDP/JS suffit, ou lancer un chantier de patches Chromium
   permissifs en propre (coût élevé, hors ce plan).
2. **StealthPlex** : pas de fichier `LICENSE` → pas acquis → s'en passer (réimplémenter `curl_cffi` + `wreq`
   directement), sauf si l'auteur matérialise une licence permissive.
3. **Solveurs** : valider la politique d'activation (option + clé, jamais par défaut) et le coût par résolution
   (SurSolver facture à la résolution).
4. **Sessions / clearance** : jusqu'où persister sans retenir un jeton de contournement ? Règle proposée : cookies de
   session d'un site autorisé dans le profil, jamais un `datadome`/`cf_clearance` repris après un blocage frais.
5. **IA locale** : une requête par site (jamais par page) ; le modèle ne choisit ni moteur, ni solveur, ni
   autorisation.
6. **F4/F5** (403 muet, 403 de défi classé « banni ») : décisions ouvertes du 09/12, à trancher après le prochain
   passage du banc des 43 cibles.
