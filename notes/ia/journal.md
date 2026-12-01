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
