> **Baseline de robustesse — banc des 43 cibles (2026-12-09).** Bilan du lot `outputs/godmode-banc` (43 cibles
> autorisées, `--godmode`, `--pages-max 1`, recette générique `a[href]`), produit par `scripts/bilan_objectif.py`.
> C'est une baseline de robustesse (la passe va-t-elle au bout ?), **pas** la mesure de l'objectif : celle-ci se fera
> sans `--godmode`, avec plusieurs pages et les champs attendus. Aucun réseau n'a été appelé pour ce bilan.

# Bilan d'objectif — godmode-banc

Le 2026-12-09 · 43 cible(s) · seuil : aucun

**Taux de réussite : 91%** (39/43) — 1 bloquée(s), 3 défaut(s), 0 absente(s).

| cible | classe | pages | lignes | complétude | qualité | cause | fournisseur | repli |
|---|---|---|---|---|---|---|---|---|
| airbnb | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| amazon-com | reussi | 1 | 1 | 100% | ACCEPTÉ | — | awswaf | — |
| amazon-fr | reussi | 1 | 10 | 94% | ACCEPTÉ avec avertissements | — | awswaf | — |
| bot-sannysoft | defaut | 1 | 1 | 0% | BLOQUÉ | — | — | — |
| bounty-cloudfront | reussi | 1 | 1 | 100% | ACCEPTÉ | — | datadome | — |
| bounty-fastly | reussi | 1 | 1 | 100% | ACCEPTÉ | — | datadome | — |
| bounty-nginx | defaut | 0 | 0 | — | ACCEPTÉ | redirection vers un autre hôte : chromewebdata | datadome | — |
| bounty-nodejs | reussi | 1 | 1 | 100% | ACCEPTÉ | — | datadome | — |
| browserscan | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| canva | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| costco | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| crunchyroll | reussi | 1 | 1 | 100% | ACCEPTÉ | — | cloudflare | — |
| cultura | reussi | 1 | 1320 | 100% | ACCEPTÉ | — | cloudflare | — |
| dhl | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| ebay-uk | bloque | 1 | 1 | 100% | ACCEPTÉ | statut 403 sur une ressource de la page | — | — |
| etsy | reussi | 1 | 8 | 100% | ACCEPTÉ | — | datadome | — |
| fiverr | reussi | 1 | 1 | 50% | ACCEPTÉ avec avertissements | — | — | — |
| idealista | reussi | 1 | 96 | 100% | ACCEPTÉ | — | cloudflare | — |
| ikea | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| kick | reussi | 1 | 1 | 50% | ACCEPTÉ avec avertissements | — | — | — |
| leboncoin | reussi | 1 | 1 | 100% | ACCEPTÉ | — | datadome | — |
| leroymerlin | reussi | 1 | 1 | 100% | ACCEPTÉ | — | datadome | — |
| mobile-datashield | reussi | 1 | 32 | 98% | ACCEPTÉ avec avertissements | — | — | — |
| nike | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| realestate-au | reussi | 1 | 1 | 50% | ACCEPTÉ avec avertissements | — | kasada | — |
| sc-antibot-challenge | reussi | 1 | 1 | 100% | ACCEPTÉ | — | cloudflare | — |
| sc-cloudflare-challenge | reussi | 1 | 1 | 100% | ACCEPTÉ | — | cloudflare | — |
| sc-ecommerce | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| sc-pagination | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| seloger | reussi | 1 | 1 | 100% | ACCEPTÉ | — | datadome | — |
| ssense | reussi | 1 | 13 | 100% | ACCEPTÉ | — | — | — |
| steampowered | reussi | 1 | 5 | 100% | ACCEPTÉ | — | — | — |
| stockx | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| temu | reussi | 1 | 1 | 50% | ACCEPTÉ avec avertissements | — | — | — |
| ticketmaster | defaut | 1 | 4 | 0% | BLOQUÉ | — | — | — |
| udemy | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| uniqlo | reussi | 1 | 35 | 100% | ACCEPTÉ | — | — | — |
| upwork | reussi | 1 | 1 | 100% | ACCEPTÉ | — | cloudflare | — |
| vinted | reussi | 1 | 5 | 100% | ACCEPTÉ | — | — | — |
| walmart | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| wizzair | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| zara | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |
| zillow | reussi | 1 | 1 | 100% | ACCEPTÉ | — | — | — |

## Cibles bloquées sans route de repli
- **ebay-uk** (refus) : statut 403 sur une ressource de la page

## Ce que dit le lot
Blocages par fournisseur : sans fournisseur reconnu ×1

> Lot joué en `--godmode` : robots.txt, ligne d'autorisation, rythme et plafonds levés. Ce n'est pas la mesure de l'objectif (cibles autorisées, réglages normaux) : c'est un bilan de robustesse.
