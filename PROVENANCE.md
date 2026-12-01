# Provenance des mécanismes repris

Règle : on étudie comment les grands projets font, on réimplémente le **mécanisme** dans le code de Wisp, on ne colle
jamais leur code. Les projets sous licence AGPL ou GPL sont étudiés, jamais repris. Chaque ligne dit ce qui a été lu,
ce qui a été réécrit et ce qui ne l'a pas été. Lectures faites le 01/12/2026 sur les fichiers bruts de GitHub, par un
outil de lecture de page qui rend un résumé : les littéraux de motifs ont été relevés par ce moyen, pas relus ligne à
ligne dans un éditeur.

## Détecteur de blocage et escalade (`src/wisp/blocage.py`, `src/wisp/escalade.py`)

| Projet | Fichier source | Licence | Réimplémenté dans Wisp |
|---|---|---|---|
| Crawl4AI | [`crawl4ai/antibot_detector.py`](https://github.com/unclecode/crawl4ai/blob/main/crawl4ai/antibot_detector.py) | Apache-2.0 | Le principe (un faux positif est bon marché, un faux négatif est grave) et les trois couches : statut (403/503 avec du HTML), signatures structurelles de fournisseurs qui valent seules à toute taille (Akamai, Cloudflare, PerimeterX/HUMAN, DataDome, Imperva/Incapsula, Sucuri, Kasada, « blocked by network security »), puis mots génériques seulement sur page courte ou en erreur, puis contrôle d'intégrité (pas de corps, peu de texte, aucun élément de contenu, coquille de scripts ; un signe seul ne suffit que sur une page de moins de 5 000 octets). Réécrit avec nos propres expressions, nos verdicts à cinq issues (`ok`, `bloque`, `defi`, `limite`, `vide`) et le fournisseur reconnu. |
| Scrapling | [`scrapling/spiders/engine.py`](https://github.com/D4Vinci/Scrapling/blob/main/scrapling/spiders/engine.py) | BSD-3-Clause | L'idée d'un crochet « est-ce un blocage ? » après chaque lecture, suivi d'une relance bornée plutôt que d'une réponse acceptée. Lu en extrait : la règle par défaut de détection n'était pas dans l'extrait. |
| Scrapling | `scrapling/spiders/session.py` | BSD-3-Clause | **Non lu.** |

Ce qui est à nous et ne vient pas de ces projets : les crans `rapide` → `navigateur` → `navigateur-identite` et leur
règle de montée (jamais sur `limite`, cran gardé pour la suite de la passe, arrêt avec alerte sur un défi au dernier
cran, aucun nouvel essai ; le clic sur la case d'un défi suit l'option `resoudre_defis`, vraie par défaut) ; la garde par le contenu attendu de la recette (un widget de formulaire n'est pas un défi quand le
contenu attendu est là) ; le retrait du texte cité dans `<pre>` et `<code>` ; les signatures « faibles » (`_pxAppId`,
`_Incapsula_Resource`) qui ne comptent que sur une page courte ou en erreur ; la lecture linéaire et bornée des pages
hostiles ; l'en-tête `X-Wisp-Refus`.

Signatures écrites d'après la connaissance publique des pages des fournisseurs, **pas** reprises de Crawl4AI, et non
vérifiées sur des pages réelles (aucun site tiers n'a été visité) : AWS WAF (`AwsWafIntegration`, `gokuProps`, script
`awswaf.com/…/challenge.js`, en-tête `x-amzn-waf-action`), CloudFront (« The request could not be satisfied »), Akamai
`errors.edgesuite.net`, Cloudflare « Attention Required », en-tête `cf-mitigated`, conteneur `px-captcha`. Le corpus de
`tests/corpus_blocage/` est écrit à la main d'après ces signatures : il prouve que le code les reconnaît, pas qu'elles
sont exactes chez le fournisseur.

## Débit adaptatif (`src/wisp/rythme.py`, `rapide.py`, `parcours.py`, `moteur.py`)

| Projet | Fichier source | Licence | Réimplémenté dans Wisp |
|---|---|---|---|
| Scrapling | [`scrapling/spiders/throttle.py`](https://github.com/D4Vinci/Scrapling/blob/main/scrapling/spiders/throttle.py) | BSD-3-Clause | Lecture de `Retry-After` en secondes ou en date HTTP (date sans fuseau lue en UTC, jamais négatif, valeur illisible ignorée) ; état de délai par hôte ; facteur 2 à chaque blocage consécutif. Réécrit : l'attente est `max(Retry-After, base × 2^n)` plafonnée (sauf le `Retry-After` du serveur, obéi en entier) avec une gigue qui ne fait qu'ajouter ; le retour au rythme normal se fait par un espacement qui se résorbe de moitié à chaque succès (Scrapling : moyenne avec la latence visée). |
| Scrapy | [`scrapy/extensions/throttle.py`](https://github.com/scrapy/scrapy/blob/master/scrapy/extensions/throttle.py) (AutoThrottle) | BSD-3-Clause | L'idée que l'espacement ne descend pas sous la latence mesurée : pendant un ralentissement, l'écart entre deux requêtes vers l'hôte vaut au moins la latence glissante. Non repris : le lissage du délai à chaque réponse (sans blocage, Wisp n'ajoute aucune attente au rythme choisi), la règle des réponses non 200. |
| Crawlee | [`autoscaling/`](https://github.com/apify/crawlee/tree/master/packages/basic-crawler/src/internals/autoscaling) | Apache-2.0 | **Non lu, rien repris.** Cité par l'étude de référence pour la concurrence adaptative ; non traité ici. |

Ce qui est à nous : le plancher (le rythme furtif de la recette reste un minimum, `Cadence.attendre` prend le plus long
des deux) ; une seule couche possède les reprises sur 429 et 503 (le parcours, sauf si le pilote retente lui-même) ;
une identité qui revient ne réessaie jamais ; au-delà de `ATTENTE_MAX_S` la passe rend la main au lieu de dormir.
