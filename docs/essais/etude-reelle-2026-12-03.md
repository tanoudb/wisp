# Étude réelle de Wisp sur 32 cibles (03/12/2026)

Compte rendu du client, fait avec son agent sur `master` au commit `185c9a0`, sans modifier le code. Traces brutes :
`outputs/essais-2026-12-03/` (non versionnées). Détail jour par jour : entrées du 03/12 (17 h 48, 18 h 00, 18 h 08) de
`notes/ia/journal.md`. Recopié ici tel qu'il a été transmis, en version resserrée ; les chiffres sont ceux du client, non
revérifiés par la coordination.

## Enseignement central
Le socle furtif passe, selon ce compte rendu, Cloudflare Turnstile, FCaptcha v1.53, Google reCAPTCHA v3 (0,9 / 0,9), le mur
reCAPTCHA de PubMed et DataDome en HTTP. Ce qui bridait l'IA de la partie 2 : elle ne choisit qu'entre 3 crans de transport
(`rapide`, `navigateur`, `navigateur-identite`), alors que sur ces sites la réussite dépend de **9 méthodes d'acquisition
combinables** (API GET et POST, JSON embarqué, sitemaps, SSR, rendu JS, sous-domaines d'API…) et bute sur **12 défauts**.
Cela rejoint la mesure C3 de la consolidation : dans le simulateur, 96 % des pages n'offrent aucun choix de cran.

## Bancs de détection
- FCaptcha (webdecoy.com, v1.53.0) : « Verified » et jeton signé du premier coup.
- reCAPTCHA v3 (démo appspot) : 0,9 / 0,9.
- Défi Cloudflare (scrapingcourse.com) : défi franchi, mais la passe est coupée en 403 (défaut 1).
- tls.peet.ws : JA4 et empreinte HTTP/2 Akamai identiques entre le cran HTTP de `auto` et Chrome 158 macOS.
- QScrape, ScrapingTest, TryScrapeMe, Catalog108, CAPTCHArena : 200 en HTTP et Chrome ; utilisables comme terrain externe.
- ScrapeMe.dev : arrêt avant départ, `robots.txt` lu par httpx reçoit un 503 (défaut 4).
Protections libres à étudier pour le labo : WebDecoy/FCaptcha (MIT, conteneur prêt : intégrable), Aero-sentry et Predator
(GPL-3.0 : idées seulement).

## Plateformes et méthode gagnante
eWRC (HTTP + sitemaps), Open Food Facts (JSON embarqué), PubMed (montée Chrome), OpenAlex (API `api.openalex.org` +
sitemaps), TED Europe (API POST JSON ou sitemap), SEC EDGAR (API `efts.sec.gov`, User-Agent déclaré exigé), data.gouv.fr
(SSR ou API REST), Wikidata (HTTP / API d'entités), Europeana (sitemaps, `/search` interdit par robots.txt et respecté),
Internet Archive (sitemaps ou Chrome).
Récoltes complètes : Bien'ici API (74 annonces, 7,1 s, sans navigateur) ; Bien'ici SPA avec `--cerveau` (montée HTTP →
Chrome, puis −33 % de requêtes à la 2ᵉ passe grâce à la mémoire) ; Foncia par sitemap et `depuis_lastmod` (passe 2 en 0,3 s) ;
AfBShop `montant: premier` (16 prix remisés sur 16).

## Les 12 défauts relevés
**A. Furtivité, détection, escalade**
1. `moteur.py` : statut 403 gardé après la résolution d'un vrai défi ; la sentinelle arrête la passe.
2. `blocage.py` : un 429 avec l'en-tête `x-kpsdk-ct` (Kasada) est pris pour une limite de débit ; `auto` ne monte pas.
3. `blocage.py` : faux positifs « défi » sur des pages 200 pleines (script AWS WAF passif sur ted.europa.eu, coquille Nuxt
   d'openalex.org).
4. `robots_lecteur.py` : lecture de `robots.txt` par httpx (User-Agent `python-httpx`, TLS OpenSSL) : 403/503 sur des
   protections, et signal de l'adresse avant la récolte.
5. `profil.py` : recommande HTTP sur des SPA vides, s'arrête sur des 301/308 internes, interroge encore le sitemap après un 403.
**B. Découverte de méthodes et extraction**
6. `api_json.py` : ignore les API des sous-domaines (`api.*`, `efts.*`) et classe les API au volume brut.
7. API en POST JSON non prises en charge (recherche GraphQL / Elasticsearch).
8. `sans_recette.py` bloqué sur localhost en ligne de commande ; seuil `confiance_faible` trop laxiste quand prix ou URL manquent.
9. `recette_llm.py` fragile sur de vrais DOM (préfixe de conteneur redondant, IDs dynamiques, motifs refusés par
   l'anti-ReDoS) ; manque un `.strip()` avant la conversion numérique dans `recettes.py`.
**C. Vitesse**
10. Aucune concurrence HTTP en mode rapide : 3,6 pages/s contre 19,8 avec le même curl_cffi en `AsyncSession(16)`.
11. Flânerie humaine (~6–7 s/page) imposée même sur un site JS sans anti-bot.
12. Attente fixe `ATTENTE_FILE_S = 30 s` entre navigateurs partagés (`gestionnaire.py`).

## Proposition du client pour l'IA
Un laboratoire adaptatif qui simule et combine ces vraies familles (API GET/POST sur `api.*`, JSON embarqué, sitemaps, SPA
vides, Kasada 429, Cloudflare 403 → 200, AWS WAF passif contre actif, FCaptcha en conteneur, mutation du DOM en cours de
récolte), pour que le modèle apprenne quelle stratégie d'acquisition complète tenter, dans quel ordre, et quand en changer.
