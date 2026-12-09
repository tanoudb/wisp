# Veille : moteurs de récupération standards

*9 déc. 2026. Versions et licences relevées sur PyPI le jour même. Aucun code modifié.*

**Hors périmètre :** tout outil de masquage, d'empreinte ou de contournement anti-robot (tilion, netweir, modes
« stealth », imitation TLS…). Seuls des clients qui s'annoncent tels qu'ils sont.

## Le contrat à tenir

`Moteur` (src/wisp/parcours.py), synchrone :

- `ouvrir()`, `fermer()`, `lire(adresse) -> Reponse`, `relire() -> Reponse | None`, `description() -> dict`.
- Facultatifs : `lire_borne(adresse, octets)` (sitemaps), `regler_lecture`, `refus_ressources`.
- Règles de la maison : `verifier_url` (périmètre) avant **chaque** saut, redirections suivies à la main
  (`location`), `pages_gardees.noter`, Crawl-delay par hôte.
- Deux voies : classe autonome (comme `MoteurRapide`) ou un `Driver` (base.py) enveloppé par `MoteurDriver`.

## Tableau

| Moteur | Version | Licence | Dépendance | Contrat | Coût | Avis |
|---|---|---|---|---|---|---|
| httpx | 0.29.0 | BSD-3 | déjà là | complet, `relire` → None, `lire_borne` via `stream` | faible | **maintenant** |
| Playwright | 1.65.3 | Apache-2.0 | nouvelle + navigateurs | complet via `MoteurDriver`, `relire` réel | moyen | **plus tard** |
| niquests | 3.21.3 | Apache-2.0 | nouvelle | complet (API type requests) | faible-moyen | **plus tard** |
| aiohttp | 3.14.5 | Apache-2.0 / MIT | nouvelle | async seulement | élevé | écarter |
| requests | 2.34.2 | Apache-2.0 | nouvelle | complet, HTTP/1.1 | faible | écarter |
| Selenium | 4.54.0 | Apache-2.0 | nouvelle + pilotes | via `Driver` | élevé | écarter |

## Détail

**httpx — maintenant.** Déjà en dépendance et déjà utilisé (transport `NU` de rapide.py, robots, recette_llm).
Un `MoteurHttpx` autonome = la branche `NU` de `MoteurRapide` sortie seule : `follow_redirects=False`,
`verifier_url` à chaque saut, `client.stream()` pour `lire_borne`, HTTP/2 en option (`h2`, à ajouter si voulu).
Gain : un moteur « http » simple, testable, sans curl_cffi. Zéro dépendance nouvelle.

**Playwright standard — plus tard.** Utile pour les pages rendues en JS sur des sites sans protection. Un `Driver`
calqué sur moteur.py avec `playwright.sync_api` au lieu de `patchright`. Coûts : nouvelle dépendance (à valider),
navigateurs à télécharger, chevauchement avec patchright (deux pilotes Node embarqués). À faire seulement si un besoin
JS « honnête » apparaît.

**niquests — plus tard.** Sync, HTTP/2 et HTTP/3, multiplexage. Intérêt seulement si HTTP/3 ou le débit deviennent un
sujet ; sinon doublon de httpx.

**aiohttp — écarter.** Le contrat est synchrone : il faudrait une boucle asyncio par fil, pour un gain nul face à
httpx (qui a aussi une API async).

**requests — écarter.** Pas de HTTP/2, doublon de httpx.

**Selenium — écarter.** Plus lourd que Playwright, sans avantage ici.

## Recommandation

1. Maintenant : `MoteurHttpx` autonome (aucune dépendance ajoutée).
2. Plus tard, sur besoin : Playwright standard comme moteur navigateur sans furtivité.
3. Toute nouvelle dépendance passe par l’équipe avant ajout.

Sources : pypi.org/project/{httpx, playwright, aiohttp, niquests, requests, selenium}.
