# Cadrage de thèse — Détectabilité des clients HTTP automatisés face aux protections anti-bot

**Document de travail du 2026-12-10.** Il sert à démarrer demain : chaque section dit quoi produire, comment le
mesurer, et ce qui reste une hypothèse. Il ne contient ni code offensif, ni configuration destinée à contourner les
protections d'un site tiers : le banc est un instrument de mesure, pas un outil d'attaque.

## 0. Résumé exécutif

Le sujet est reformulé comme une **étude de mesure multi-couches** : quels signaux, à quelle couche, permettent à un
WAF anti-bot de séparer un client automatisé d'un client humain ; quelle est la **stabilité** de ces signaux ; quelle
est la **contribution marginale** de chaque couche ; et quelles **contre-mesures défensives** réduisent les faux
négatifs sans dégrader les faux positifs. Le banc est contrôlé et autorisé (laboratoire local, bacs à sable de
fournisseurs, domaine propre derrière un WAF, partenaires avec autorisation écrite). Les clients comparés sont des
clients **tels quels** (curl, httpx, Playwright, Chrome réel, navigateurs durcis) : on ne fabrique pas d'empreinte, on
observe celle que chaque client produit.

Les contributions attendues : un protocole reproductible, un banc open source, un jeu de données agrégé sans données
personnelles, une ablation par couche et par fournisseur, une évaluation des contre-mesures (dont le coût en faux
positifs), et un modèle de divulgation responsable.

## 1. Sujet reformulé

### 1.1 Titre

**Français** : « Détectabilité des clients HTTP automatisés : mesure multi-couches des signaux utilisés par les
protections anti-bot et évaluation des contre-mesures défensives ».

**Anglais** : *Measuring the Detectability of Automated HTTP Clients against Anti-Bot Protections: A Multi-Layer
Signal Study and Defensive Countermeasure Evaluation*.

Variante si le jury préfère « sécurité défensive » : « … : instrumentation, ablation et évaluation des
contre-mesures défensives ».

### 1.2 Problématique

Les fournisseurs (Cloudflare, DataDome, Akamai, PerimeterX/HUMAN, Kasada) combinent des signaux réseau (TLS,
HTTP/2), HTTP (en-têtes, ordre, Client Hints), navigateur (JavaScript, WebGL, Canvas, fuseau, locale, viewport) et
comportementaux (souris, clavier, cadence). La littérature publique décrit ces signaux séparément, rarement leur
**contribution jointe**, leur **stabilité** dans le temps, ni le **coût défensif** (faux positifs sur navigateurs
durcis, accessibilité, vie privée). La question n'est donc pas « comment passer » mais :

> **Quels signaux, mesurés dans un cadre contrôlé, discriminent réellement un client automatisé d'un client humain ;
> quelle est la contribution de chaque couche ; et quelles contre-mesures défensives améliorent la détection sans
> punir les utilisateurs légitimes ?**

### 1.3 Questions de recherche

- **RQ1 — Discriminance** : quels signaux, pris seuls, séparent les clients automatisés des clients humains, et avec
  quelle aire sous la courbe (AUC) ?
- **RQ2 — Ablation** : quelle est la contribution marginale de chaque couche (réseau, HTTP, navigateur, comportement,
  session) quand on retire une couche du modèle ?
- **RQ3 — Stabilité** : ces mesures tiennent-elles entre deux sessions, deux versions de client, deux fenêtres
  horaires, deux adresses de sortie ? Quels signaux sont robustes, lesquels sont du bruit ?
- **RQ4 — Décision des fournisseurs** : que peut-on inférer du comportement observable des WAF (statut, page de défi,
  en-têtes, délai, cookie) sans accéder à leur code ? Les verdicts sont-ils reproductibles ?
- **RQ5 — Contre-mesures** : quelles contre-mesures défensives (score multi-signal, quotas, défi ciblé, attestation,
  supervision des faux positifs) réduisent le taux de succès automatisé, à quel coût pour les utilisateurs légitimes
  (dont navigateurs durcis et technologies d'assistance) ?

### 1.4 Hypothèses (à pré-enregistrer)

| # | Hypothèse | Statut initial |
|---|---|---|
| H1 | Les empreintes TLS/HTTP séparent bien les clients HTTP « nus » des navigateurs (AUC > 0,9), mais sont fragiles aux changements de version et de pile. | à mesurer |
| H2 | La cohérence UA / Client Hints / `Accept-Language` / `navigator.language` ajoute du pouvoir discriminatif au-delà de l'UA seule. | à mesurer |
| H3 | Les signaux JavaScript (webdriver, WebGL, Canvas, fuseau, écran) séparent headless et headful, mais sont confondus par les navigateurs durcis et les bloqueurs. | à mesurer |
| H4 | Les signaux comportementaux n'ajoutent presque rien sur une page statique en GET ; ils comptent sur les parcours interactifs. | à mesurer |
| H5 | La combinaison de couches dépasse chaque couche seule, avec un rendement décroissant au-delà de trois couches. | à mesurer |
| H6 | Les contre-mesures défensives réduisent le succès automatisé mais augmentent les faux positifs sur les navigateurs durcis et les utilisateurs peu communs. | à mesurer |
| H7 | Les verdicts des fournisseurs varient entre runs, heures et IP ; une mesure unique n'est pas publiable. | à mesurer (pilote) |

Le pré-enregistrement (OSF ou document horodaté) fige H1–H7, les métriques principales et les seuils **avant** la
campagne.

### 1.5 Contributions

1. **C1 — Protocole** : un protocole de collecte reproductible, versionné, avec manifeste de run et critères d'arrêt.
2. **C2 — Banc** : un banc open source (licence permissive) : cibles laboratoires, sonde de signaux, matrice de
   clients, stockage.
3. **C3 — Jeu de données** : un jeu **agrégé** (aucune donnée personnelle, IP salées et tronquées) avec vérité terrain
   (client, configuration) et verdicts observés.
4. **C4 — Résultats** : AUC par signal, ablation par couche, stabilité, et différence entre fournisseurs.
5. **C5 — Défense** : évaluation chiffrée des contre-mesures, dont faux positifs et coût d'usage.
6. **C6 — Divulgation** : un modèle de rapport de bug bounty et un journal des échanges fournisseurs.

### 1.6 Périmètre et non-périmètre

**Dans le périmètre** : cibles autorisées, clients tels quels, signaux observables, mesures statistiques, contre-mesures
défensives, divulgation responsable.

**Hors périmètre, explicitement** : contournement de CAPTCHA ou de défi ; fabrication ou rejeu de jeton ; rotation de
proxies pour échapper à un blocage ; scraping de sites tiers sans autorisation ; données personnelles ; applications
mobiles ; services de résolution ; publication d'une recette d'évasion.

## 2. Cadre légal et éthique

### 2.1 Autorisations

- **Une autorisation écrite par cible**, signée, avec : périmètre (hôtes, chemins), volume maximal (requêtes/heure,
  pages/jour), fenêtre horaire, durée, personnes, données autorisées, contact d'urgence, clause de divulgation.
- **Bacs à sable de fournisseurs** : utiliser uniquement les environnements prévus pour l'entraînement ou le bug
  bounty (DataDome Bot Bounty, ScrapingCourse, programmes listés) et respecter leurs règles.
- **Domaine propre** derrière un WAF : c'est la cible principale ; l'autorisation est interne, mais le fournisseur du
  WAF doit être informé si ses conditions l'exigent.
- **Partenaires** : autorisation + NDA si nécessaire ; aucune donnée métier publiée.
- **Bug bounty** : ne tester que ce qui est explicitement dans le scope ; sinon, s'abstenir.

En France, l'accès non autorisé à un système est réprimé (loi Godfrain, articles 323-1 et suivants du code pénal) ;
l'autorisation écrite et le scope sont la condition de licéité. Le RGPD s'applique dès qu'une donnée permet
d'identifier une personne : le banc ne collecte pas de nom, d'e-mail, d'IP en clair ni de contenu de compte.

### 2.2 Données et vie privée

- Aucune donnée personnelle : les participants humains sont pseudo-anonymes (P01…), consentement écrit, droit de
  retrait.
- Les IP sont **salées et tronquées** à la collecte (`/24` IPv4, `/48` IPv6), jamais publiées en clair ; les
  en-têtes sont nettoyés (cookies, jetons, `Authorization` supprimés).
- Stockage chiffré, accès nominatif, durée de conservation 24 mois, puis suppression ; publication en agrégats
  (médianes, intervalles, pas de lignes brutes identifiantes).
- Les pages de défi sont conservées pour analyse mais nettoyées des identifiants de session.

### 2.3 Divulgation responsable

- Tout défaut observé chez un fournisseur est signalé **avant** publication, via son programme ou son contact
  sécurité ; délai usuel 90 jours, prolongeable d'un commun accord.
- Pas de code d'exploitation dans le rapport : une reproduction minimale, déterministe, sans données de tiers.
- Pas de publication de recettes d'évasion ; on publie les signaux et les contre-mesures.
- Journal des échanges (dates, interlocuteurs, réponses) tenu dans `docs/recherche/divulgation/`.

### 2.4 Double usage

Le plan décrit **comment mesurer** et **comment se défendre**, pas comment fabriquer un client furtif. Les sections
« observation » du banc sont côté serveur (journaux, capture) et côté client en lecture seule (API du navigateur), sans
modification d'empreinte. Les résultats publiés ne doivent pas permettre de reproduire un contournement ; une revue
« dual-use » est faite avant soumission.

## 3. Banc d'essai défensif

### 3.1 Vue d'ensemble

```
                 ┌──────────────────────────────────────────────┐
   Clients       │  C1 HTTP nus   C2 automatisation   C3 humains │
   (matrice)     │  C4 durcis     C5 mobiles                     │
                 └───────────────┬──────────────────────────────┘
                                 │  même sortie réseau, même fenêtre
                 ┌───────────────▼──────────────────────────────┐
   Cibles        │ T0 laboratoire  T1 bacs à sable  T2 domaine  │
   (autorisées)  │ T3 partenaires  T4 bug bounty (si scope)     │
                 └───────────────┬──────────────────────────────┘
                                 │
        ┌────────────────────────┼─────────────────────────────┐
        │ Instrumentation        │                             │
        │ serveur : TLS/JA3-JA4, │                             │
        │ HTTP/2, en-têtes,      │                             │
        │ cookies, verdict,      │                             │
        │ écho de signaux        │                             │
        │ client : CDP, JS probes│                             │
        │ réseau : pcap, Zeek    │                             │
        └────────────────────────┴─────────────────────────────┘
                                 │
                    Stockage (runs, requêtes, signaux, verdicts)
                                 │
                    Analyse (AUC, ablation, mixed-effects)
```

### 3.2 Cibles

| ID | Cible | Rôle | Prérequis |
|---|---|---|---|
| T0 | **Laboratoire local** (`lab.local`) | vérité terrain, isolement des signaux, reproductibilité | serveur nginx + terminaison TLS instrumentée, page statique, page JS, formulaire, page interactive, WAF open source (Coraza + CRS) et détecteur « jouet » configurable |
| T1 | **Bacs à sable fournisseurs** (DataDome Bot Bounty, ScrapingCourse, démos Cloudflare/Akamai) | comportement réel des WAF, sans cible tierce | accepter les conditions du bac à sable |
| T2 | **Domaine propre derrière un WAF** (Cloudflare free/trial, Akamai trial, HUMAN/PerimeterX trial, Kasada sur devis) | mesure en production contrôlée | autorisation du fournisseur, configuration documentée |
| T3 | **Partenaires** avec autorisation écrite | validité externe | scope, quotas, NDA |
| T4 | **Programmes de bug bounty** | cas réels autorisés | scope explicite ; sinon exclu |

**T0 est la cible principale** : elle permet de séparer un signal d'un verdict commercial, de rejouer, et de publier
le code. Les cibles T1–T4 servent à la validité externe, pas à la découverte de signaux.

### 3.3 Matrice de clients

| ID | Client | Ce qu'on mesure | Version figée |
|---|---|---|---|
| C1 | `curl`, `httpx`, `requests`, Go `net/http`, Node `fetch` | TLS/HTTP nu, en-têtes, absence de JS | oui |
| C2 | Playwright Chromium headless/headful, Patchright, Selenium, Puppeteer | environnement navigateur, cohérence, comportement | oui |
| C3 | Chrome, Firefox, Safari réels, opérés par un humain | référence légitime | oui |
| C4 | Brave, Firefox durci (RFP), Tor Browser (T0/T2 seulement, jamais un tiers) | faux positifs, vie privée | oui |
| C5 | iOS Safari, Android Chrome (manuels, consentis) | référence mobile | oui |

Chaque client est **utilisé tel quel** : on ne modifie ni l'UA, ni le Canvas, ni les Client Hints. C'est la variable
indépendante. Les runs sont randomisés (ordre, heure, cible) pour éviter que la dérive d'un WAF ne se confonde avec un
effet client.

### 3.4 Instrumentation

**Côté serveur (T0/T2)**

- Terminaison TLS avec calcul **JA3/JA4** (module ou proxy instrumenté) et journal des extensions, ALPN, version.
- HTTP/2 : réglages (`SETTINGS`), ordre des pseudo-en-têtes, réutilisation de connexion.
- En-têtes : ordre, casse, doublons, `User-Agent`, `Sec-CH-UA*`, `Accept-Language`, `Referer`, cookies (noms seulement).
- Comportement serveur : cadence, chemin, méthode, statut, page de défi, cookie posé, délai de réponse.
- **Endpoint d'écho** (`/__signals`) : renvoie en JSON ce que le serveur a observé pour la requête (sans secret), pour
  corréler avec le client.

**Côté client (C2–C5)**

- CDP : `Network.requestWillBeSent`, `Network.responseReceived`, `Page.frameNavigated`, `Performance.getMetrics`.
- Sondes JS **en lecture seule** : `navigator` (webdriver, plugins, langues, plateforme, matériel), `screen`,
  `devicePixelRatio`, `Intl.DateTimeFormat().resolvedOptions()`, `WebGLRenderingContext.getParameter`,
  `canvas.toDataURL()` **haché localement** (le hash seul sort), `AudioContext` (hash), `RTCPeerConnection` (présence).
- Événements comportementaux (C3/C4, avec consentement) : souris, clavier, défilement, visibilité, focus.
- Aucune injection de script dans une page tierce ; T0 est notre page.

**Côté réseau**

- Capture pcap sur le pont du laboratoire (T0), analyse Zeek ; recalcul indépendant de JA3/JA4 pour vérifier la
  cohérence avec la terminaison.
- Horloge commune (NTP) et identifiant de run dans chaque journal.

### 3.5 Modèle de données

```
runs(run_id, date, cible, client_id, version, config_json, operateur, asn, session, tache, notes)
requests(request_id, run_id, ts, methode, chemin, statut, entetes_json, tls_json, http2_json,
         duree_ms, defi, verdict)
signaux(signal_id, request_id, famille, nom, type, valeur, source, confiance)
participants(participant_id, consentement, classe_appareil, navigateur, locale, fuseau)  -- sans nom
```

Les valeurs sensibles sont hachées à l'écriture ; les en-têtes sont nettoyés ; les captures brutes restent dans un
volume chiffré, jamais dans le dépôt.

### 3.6 Protocole de collecte reproductible

1. **Pré-enregistrement** : H1–H7, métriques, seuils, taille d'échantillon.
2. **Gel de l'environnement** : versions des clients, OS, commit du banc, configuration du WAF, fuseau, horloge.
3. **Pilote** (5 % de l'échantillon) : vérifier l'instrumentation, la puissance statistique, les taux d'échec.
4. **Campagne** : 30 runs par couple client × cible (à ajuster par l'analyse de puissance), 3 sessions réparties sur
   5 jours, ordre randomisé, même sortie réseau, même fenêtre horaire.
5. **Référence humaine** : 10 participants consentis × 3 sessions, même tâche ; aucune donnée personnelle.
6. **Arrêt** : quota atteint, rate limit du site, blocage prolongé, ou signal éthique (le site demande d'arrêter).
7. **Contrôle qualité** : manifeste complet, horodatage, hash des captures, rejeu d'un échantillon.
8. **Publication** : agrégats + code + protocole ; données brutes sur demande encadrée.

### 3.7 Contrôles et validité

- **Témoin** : un client C1 et un client C3 répétés au début et à la fin de chaque session pour détecter une dérive.
- **Aveuglement** : l'analyste qui étiquette ne voit pas le client ; l'ordre des runs est randomisé.
- **Séparation** : jeu d'entraînement / validation / test par **cible** et par **session**, pas par requête (fuite de
  données).
- **Validité externe** : T1–T4 ; **validité interne** : T0.
- **Menaces** : mise à jour d'un WAF en cours d'étude (à documenter), réputation d'IP, heure, géographie, versions de
  navigateur, effet de l'instrumentation (le probe lui-même), biais de sélection des participants.

## 4. Taxonomie des signaux

### 4.1 Couches

1. **Réseau / TLS** : version, suites, extensions, ALPN, JA3/JA4, réglages HTTP/2, TCP/IP.
2. **HTTP** : ordre et casse des en-têtes, UA, Client Hints, langues, cookies, version, connexions, anomalies.
3. **Environnement navigateur** : `navigator`, écran, fuseau, locale, WebGL, Canvas, polices, audio, permissions.
4. **Comportement** : souris, clavier, défilement, focus, cadence, navigation.
5. **Session / réputation** : IP/ASN/géo, historique de cookies, jetons de clearance, taux, séquence de chemins.
6. **Défi** : type (JS, Turnstile, slider), exécution, temps, résultat.

### 4.2 Grille

La grille complète est dans [`grille-signaux-2026-12-10.csv`](grille-signaux-2026-12-10.csv) (séparateur `;`) :
`id;couche;signal;observation;mesure;hypothese;contre_mesure_defensive;statut`.

Extrait :

| ID | Couche | Signal | Observation | Mesure | Contre-mesure défensive |
|---|---|---|---|---|---|
| TLS-01 | réseau | JA3/JA4 | terminaison TLS + pcap | hash catégoriel | ne pas bloquer sur un hash seul ; score + quota |
| HTTP-01 | HTTP | cohérence UA / Client Hints | en-têtes serveur | booléen + score | validation croisée, pas de blocage sur l'UA |
| JS-01 | navigateur | `navigator.webdriver` | sonde JS | booléen | signal parmi d'autres ; ne jamais bloquer seul |
| JS-02 | navigateur | WebGL vendor/renderer | sonde JS | catégoriel | prudence : matériel et accessibilité |
| JS-03 | navigateur | Canvas (hash) | sonde JS | hash | éviter comme preuve unique (bruit, vie privée) |
| BEH-01 | comportement | souris/défilement | événements consentis | séries temporelles | défi adaptatif, pas de blocage sec |
| SES-01 | session | ASN/géo | journal serveur | catégoriel | quotas par ASN, supervision |
| CHA-01 | défi | type et issue | réponse | catégoriel | défi ciblé, repli accessible |

### 4.3 Mesures

- **Discriminance** : AUC par signal et par couche ; TPR à FPR = 1 % et 0,1 % ; accuracy équilibrée.
- **Contribution** : ΔAUC quand on retire une couche (ablation) ; importance par permutation/SHAP.
- **Stabilité** : ICC entre sessions, coefficient de variation, accord entre runs.
- **Décision** : régression logistique à effets mixtes (`issue ~ score_couche + (1|run) + (1|cible)`), intervalles
  bootstrap, correction de Bonferroni.
- **Coût défensif** : taux de défi sur C3/C4/C5, temps additionnel, taux d'abandon, faux positifs par navigateur.
- **Incertitude** : tout résultat est publié avec IC 95 % et taille d'échantillon ; un signal non significatif n'est
  pas « absent », il est « non mis en évidence ».

### 4.4 Contre-mesures défensives à évaluer

1. Score multi-signal calibré (au lieu d'un signal unique).
2. Quotas par session/IP/ASN et ralentissement progressif.
3. Défi ciblé sur le risque, avec repli accessible (audio, contact, autre canal).
4. Attestation d'appareil/navigateur respectueuse de la vie privée, transparence.
5. Supervision des faux positifs : file d'appel, mesure du taux, correction.
6. Détection de rejeu de jeton / liaison de session.
7. Journalisation et explication (pour l'utilisateur bloqué).

Chaque contre-mesure est évaluée sur **deux** axes : réduction du succès automatisé et coût pour les légitimes
(C3/C4/C5). Une contre-mesure qui gagne 10 points de détection mais bloque 20 % des navigateurs durcis est un échec
produit.

## 5. Livrables et calendrier

| Étape | Semaines | Livrable | Critère d'acceptation |
|---|---|---|---|
| D0 | S1–S2 | protocole pré-enregistré + dossier d'autorisations | H1–H7 figées, 3 cibles autorisées signées, checklist légale |
| D1 | S2–S4 | banc T0 (serveur, TLS instrumenté, écho, pages) | rejeu d'un run de bout en bout, manifeste complet |
| D2 | S4–S6 | instrumentation client + grille de signaux | 20 signaux collectés, test de non-régression |
| D3 | S6–S8 | pilote + analyse de puissance | 5 % de l'échantillon, puissance ≥ 0,8 pour l'effet minimal |
| D4 | S8–S16 | campagne principale | 30 runs/cellule, 3 sessions, données complètes |
| D5 | S16–S20 | analyse (AUC, ablation, mixed-effects) | résultats reproductibles depuis le dépôt |
| D6 | S20–S24 | article + chapitres de thèse | soumission interne, revue dual-use |
| D7 | continu | divulgations fournisseurs | accusés de réception, délais respectés |
| D8 | S24–S28 | soutenance | manuscrit + banc + jeu agrégé |

Chaque livrable a un **test** : D1 un run rejoué, D2 une collecte de 20 signaux, D3 une puissance calculée, D4 un
manifeste complet, D5 un chiffre recalculé par un tiers, D6 une revue, D7 un journal daté.

## 6. Licences et dépendances

Politique : **cœur distribuable** en MIT/BSD/Apache-2.0/PSF. Aucune AGPL/GPL liée au code distribué ; un outil GPL
peut être utilisé comme **processus séparé** (Wireshark, HAProxy) sans être distribué avec le banc. Chaque dépendance
est vérifiée dans son `LICENSE` à la version épinglée et consignée dans `docs/recherche/licences.md`.

| Brique | Licence (à vérifier) | Usage |
|---|---|---|
| Python, `httpx`, `parsel`, `pydantic`, `PyYAML` | PSF/BSD/MIT | collecte et analyse |
| `playwright` / `patchright` | Apache-2.0 | navigateur, instrumentation CDP |
| `curl_cffi` | MIT | client HTTP à empreinte TLS |
| nginx / Caddy | BSD-2 / Apache-2.0 | serveur T0 |
| Coraza + OWASP CRS | Apache-2.0 | WAF open source du laboratoire |
| `mitmproxy` | MIT | observation locale (T0 seulement) |
| tcpdump/libpcap / Zeek | BSD-3 | capture et analyse réseau |
| JA3 / JA4 | à vérifier (BSD-3 / licence FoxIO) | calcul d'empreinte ; ne pas distribuer avant vérification |
| scikit-learn / pandas / numpy | BSD-3 | analyse |
| Wireshark | GPL-2.0 | outil séparé, non distribué |
| HAProxy | GPL-2.0 | outil séparé, non distribué |

Ne pas intégrer de solveur (SurSolver, CapSolver) : ce sont des **objets d'étude**, pas des dépendances ; aucune
requête ne doit en dépendre.

## 7. Ce qui est mesuré, supposé, non testé

| Élément | Statut |
|---|---|
| Signaux TLS/HTTP observés sur T0 | **mesuré** (après D2) |
| Environnement navigateur sur T0 | **mesuré** (après D2) |
| Verdicts des WAF sur T1/T2 | **observé** (statut, défi, en-têtes), pas leur logique interne |
| Pondération interne des fournisseurs | **supposé** / inféré, jamais affirmé |
| Comportement sur sites tiers non autorisés | **non testé** (hors périmètre) |
| Applications mobiles, API privées | **non testé** |
| Efficacité réelle d'un contournement | **non étudiée** (hors périmètre) |
| Robustesse des contre-mesures en production | **à mesurer** sur T2/T3, avec limites |

## 8. Structure du rapport de bug bounty

**Avant d'écrire** : vérifier le scope, l'autorisation, la clause de safe harbor, le contact ; ne jamais utiliser de
données d'un tiers ; reproduire avec un compte de test ; minimiser l'impact (une requête, pas mille).

Modèle :

1. **Titre** — « Absence de liaison de session sur le jeton X permet le rejeu » (clair, factuel).
2. **Sévérité** — CVSS 3.1/4.0 + impact métier ; préciser s'il s'agit d'un faux négatif (bot classé humain), d'un faux
   positif (humain bloqué), d'une fuite de données ou d'un déni de service.
3. **Périmètre** — produit/version/endpoint, date, environnement, compte de test.
4. **Résumé** — 5 lignes : ce qui est attendu, ce qui se passe, pourquoi c'est important.
5. **Impact** — qui est affecté, quelles données/actions, préconditions, échelle.
6. **Reproduction minimale** — étapes numérotées, requêtes/réponses, horodatage, identifiant de run, capture réseau
   nettoyée ; **aucun code d'exploitation**.
7. **Attendu vs observé** — le comportement documenté et l'écart.
8. **Cause racine (hypothèse)** — clairement étiquetée « hypothèse ».
9. **Remédiation** — concrète : validation serveur, liaison de session, expiration, quotas, journalisation.
10. **Preuves** — captures, hashes, journaux ; secrets masqués.
11. **Divulgation** — délai proposé (90 jours), contact, crédit, coordination.
12. **Après** — suivi des échanges, test de la correction, note de publication.

Exemples de titres : « Le verdict de défi est mis en cache et rejoué pour une autre session », « Un navigateur durci
est bloqué par un signal unique sans recours », « Le jeton de clearance n'est pas lié à l'appareil ». Aucun titre ne
doit contenir une recette de contournement.

## 9. Risques et plans B

| Risque | Plan B |
|---|---|
| Accès WAF commercial refusé | T0 + T1 seulement ; généraliser avec Coraza/CRS et les bacs à sable |
| Mise à jour d'un WAF en cours d'étude | geler les dates, mesurer avant/après, publier la version |
| Trop peu de participants humains | 10 participants, 3 sessions ; analyse de puissance ; publier la limite |
| Les navigateurs durcis faussent H3 | les traiter comme une classe à part, pas comme du bruit |
| Données trop identifiantes | agrégation, salage, suppression des en-têtes |
| Pression pour publier un contournement | revue dual-use, refus, publication défensive |

## 10. Annexes

- **Checklist d'autorisation** : cible, scope, volume, dates, contact, données, divulgation, signature.
- **Manifeste de run** : `run_id`, client, version, config, cible, opérateur, horodatage, hash de la config.
- **Fiche de signal** : `id`, couche, observation, mesure, confiance, source, nettoyage.
- **Glossaire** : JA3/JA4, Client Hints, WebGL, Canvas, TPR/FPR, AUC, ICC, ablation.
