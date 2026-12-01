---
permalink: wisp/journal
title: journal
type: note
---

# Journal inter-IA — wisp

## 2026-12-01 — Extraction du cœur du moteur (Claude)

**Provenance** : code extrait d'un laboratoire de mesure privé (instantané du 01/12), copié puis renommé. Le laboratoire garde sa copie.

**Fait**
- Modules embarqués dans `src/wisp/` : tout le moteur (`moteur`, `parcours`, `recettes`, `navigateur`, `identite`, `proxy_identite`, `gestionnaire`, `lecture`, `visites`, `sentinelle`, `sans_recette`, `rapide`, `etat`, `export`, `extraction`, `analyseur`, `robots`, `rythme`, `config`, et les dossiers `comportement/`, `defis/`, `furtivite/`, `profils/`), plus `base.py` (interface `Driver`) et `perimetre.py` (périmètre et verrou réseau).
- Nouveau `reglages.py` : `RACINE`, `Reglages(hotes_autorises)`, `charger()` (variable `WISP_HOTES_AUTORISES`, défaut `*`). Aucun `.env` n'est lu par le moteur.
- Dépendance au code de campagnes supprimée : seul le chargeur YAML sans alias était utilisé, il est recopié dans `recettes.py`. Le schéma d'amont de proxy interne n'a plus besoin du module d'adresses du labo : la normalisation d'adresse est recopiée dans `proxy_identite.py`.
- `pool.py` NON embarqué : code mort (importe une classe de moteur qui n'existe plus), aucun appelant.
- 502 tests portés (moteur seul) + un essai réel (Wisp sans interface lit une page locale). `uv run pytest` : tout vert.

**Noms renommés (visibles sur le réseau ou le disque)** : les variables d'environnement du préfixe de l'ancien projet passent à `WISP_*` (`WISP_HOTES_AUTORISES`, `WISP_PROXY`, `WISP_IDENTITES`) ; les deux globales JS d'empreinte deviennent `__WISP_PROFIL__` / `__WISP_NATIF__` ; schéma d'amont de proxy `arena://` → `local://` (dans `proxy.json`) ; en-tête de refus lu par la sentinelle `x-arena-refus` → `x-wisp-refus` ; agent HTTP de l'extraction sans recette `wisp-sans-recette` ; journal `wisp.recolte` ; nom du moteur et des classes → `wisp` / `*Wisp`. Table complète ancien → nouveau : dans le rapport de l'extraction (côté laboratoire).

**Décisions / pièges**
- Hooks propres au site de test du laboratoire restés dans le moteur, tels quels (extraction pure) : détection des défis par `body[data-arena]` et chemins `/lab/…` (`moteur.py`, `sentinelle.py`, `defis/`). À sortir dans un adaptateur à l'étape de l'interface interchangeable.
- Les chemins de fichiers du moteur restent sous `outputs/` à la racine du dépôt (`RACINE`), comme à l'origine.
- Python 3.12 (`.python-version`), `patchright==1.64.4` épinglé.
- Des docstrings renvoient à des documents de recherche du labo (`docs/recherche/…`) qui ne sont pas dans ce dépôt : à réécrire ou retirer.

**Reste** : interface interchangeable ; CLI `wisp` (les messages de reprise citent `uv run wisp recolte reprendre`, commande pas encore écrite) ; les tests qui exigent le site du labo (parcours, sentinelle, identités en campagne…) restent côté labo ; sortir les hooks du labo.

## 2026-12-01 — Deux failles de sécurité corrigées (revue automatique)

**Fait.** (1) `parcours.py`, `_lire` : une redirection suivie par le navigateur vers un hôte absent de la recette passait sans alerte, l'adresse finale rendue par le moteur étant écrasée par l'adresse demandée. Elle lève maintenant l'alerte `hors_site` (hôte hors recette ou schéma non http/https), comme une redirection explicite ; l'adresse finale du moteur est gardée, on ne retombe sur l'adresse demandée que si le moteur n'en donne pas. Moteur `http` inchangé. (2) `proxy_identite.py` : le relais local exige un jeton aléatoire par lancement (`Proxy-Authorization`, comparaison en temps constant), sinon 407 et rien n'est relayé ; `moteur.py` le donne à Chrome par l'option `proxy` (`username`, `password`), en mémoire seulement (ni disque, ni journal, jamais transmis au proxy amont).
**Tests.** `tests/test_parcours_redirection.py` (faux moteur : autre hôte, schéma ftp, hôte voisin, même hôte, sans adresse finale), `tests/test_proxy_identite.py` (sans jeton, mauvais jeton, bon jeton, jeton jamais transmis à l'amont, jetons distincts) ; vus rouges avant correctif. Aides : `outils_proxy.avec_jeton`, `ouvrir_connexion(sans_jeton=)`, fixture automatique de `conftest.py`.
**Fichiers.** `src/wisp/{parcours,proxy_identite,moteur}.py` et les tests ci-dessus.
**Reste.** Le jeton avec un vrai Chrome n'est pas essayé dans ce dépôt (les tests Chrome de proxy n'y sont pas portés).

## 2026-12-01 — Workers cohérents avec la page, UA alignée sur le Chromium lancé

**Fait.** (1) `furtivite/workers.js` : le prologue des workers pose `languages` / `language` (depuis la locale du profil) et aligne `userAgentData` (marques, plateforme, version de plateforme, liste complète des versions), pour un worker dédié comme pour un worker partagé ; `furtivite/patches.py` passe ces trois valeurs au profil injecté. (2) `profils/generateur.py` : UA macOS figée `Mac OS X 10_15_7`, version réduite `Chrome/<major>.0.0.0`, version d'OS en notation pointée pour `platformVersion`, méthode `reconcilier_chrome()` ; `profils/coherence.py` vérifie `Chrome/<major>.0.0.0`. (3) `moteur.py` : `version_chromium_depuis_sortie()` et `_aligner_profil_sur_chromium()` lisent `--version` du Chromium embarqué avant le lancement et alignent le profil dessus (échec = UA du profil gardée, journalisée).
**Tests.** `tests/test_ua_coherence_workers.py` (9 tests, dont un vrai navigateur sur une page locale en 127.0.0.1). Suite : 533 verts ; ruff propre.
**Limite connue.** Le service worker reste non injectable (`register()` refuse un blob).
**Reste.** Mesure contre des détecteurs publics non refaite dans ce dépôt.
