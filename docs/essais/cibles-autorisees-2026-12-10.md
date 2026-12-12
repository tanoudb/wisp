# Cibles autorisées — matrice de test anti-bot (2026-12-10)

Autorisations obtenues le 10/12 pour des sites protégés par des WAF commerciaux. C'est la **matrice de test réelle**
de P9 (plan Wisp Ultimate) : elle permet de mesurer la détection, l'escalade, la cohérence d'empreinte et (en option)
la résolution, sur de vrais fournisseurs — en complément du laboratoire local et des bacs à sable.

> **Règle de conduite inchangée** : ces cibles ne sont **jamais** visitées par l'IA ni ses sous-agents. C'est l’équipe
> qui rejoue (`scripts/rejouer_essais.py --a-blanc`, ou le banc ci-dessous), avec l'accord écrit de chaque site.

## Les 32 cibles, par fournisseur

Les noms « GitHub », « Wappalyzer » et « Camoufox » présents dans la liste d'origine sont des **outils** (détection de
techno, navigateur anti-détection, source de la liste), pas des cibles : ils sont écartés.

### DataDome — défi : captcha `datadome` (slider/interstitiel), en-têtes `x-datadome`
| Hôte | Récolte visée (exemple) |
|---|---|
| www.leboncoin.fr | annonces immobilières (déjà le cas d'usage pivot) |
| www.vinted.fr | annonces d'articles |
| www.seloger.com | annonces immobilières |
| www.idealista.com | annonces immobilières |
| www.leroymerlin.fr | produits |
| www.cultura.com | produits |
| www.airbnb.fr | annonces de séjour |
| www.etsy.com | produits |

### Cloudflare (Bot Management / Turnstile) — défi : « Just a moment… » + Turnstile, `cf_clearance`
| Hôte |
|---|
| www.crunchyroll.com |
| www.udemy.com |
| www.ikea.com |
| www.temu.com |
| www.upwork.com |
| www.canva.com |

### Akamai Bot Manager — défi : sensor JS (`_abck`, `bm_sz`), `Reference #`
| Hôte |
|---|
| www.nike.com |
| www.zara.com |
| www.uniqlo.com |
| store.steampowered.com |
| www.ebay.co.uk |
| www.dhl.com |

### HUMAN (ex-PerimeterX) — défi : `_px` + `px-captcha`, `captcha.px-cdn.net`
| Hôte |
|---|
| www.zillow.com |
| stockx.com |
| www.walmart.com |
| www.ssense.com |
| www.fiverr.com |

### Kasada — défi : `x-kpsdk-ct`, POST vers l'endpoint KASADA
| Hôte |
|---|
| www.ticketmaster.com |
| kick.com |
| www.costco.com |
| www.wizzair.com |
| www.realestate.com.au |

### AWS WAF Bot Control — défi : `x-amzn-waf-action: challenge|captcha`, `aws-waf-token`
| Hôte |
|---|
| www.amazon.fr |
| www.amazon.com |

## Ce qu'on mesure, par fournisseur (définition écrite avant toute mesure)

Pour chaque cible, une **passe bornée** (`--essai` d'abord, puis une récolte courte si le départ passe), et :

1. **Détection** — `wisp profiler <hôte>` nomme le bon fournisseur (verdict `defi`/`bloque` + fournisseur). *Réussi* :
   fournisseur exact.
2. **Escalade** — la chaîne monte au bon cran sans requête HTTP superflue : un défi JS va droit au navigateur
   (P2). *Réussi* : `escalade.montees` ne contient aucun cran HTTP intermédiaire sur un défi.
3. **Empreinte** — le profil verrouillé tient : nos sondes (`profils.verrou.verifier`) rendent 0 anomalie
   « erreur » avant la passe. *Réussi* : verrou sain.
4. **Arrêt propre (sans solveur)** — à défaut de clé, la passe s'arrête en nommant fournisseur + nature, garde les
   données déjà lues, rend le code 3 au départ. *Réussi* : arrêt nommé, rien d'inventé.
5. **Résolution (optionnelle, clé fournie)** — uniquement si l'utilisateur a fourni `--solver` + clé : le solveur rend
   un jeton/cookie (DataDome slider, Turnstile), la page est relue. *Réussi* : résolution tracée et bornée.

**Cible de couverture de la détection** : les 6 fournisseurs doivent être reconnus par `blocage.juger` (déjà couvert
par le corpus pour cloudflare, datadome, akamai, perimeterx/human, awswaf, kasada) ; la mesure réelle vérifie que le
corpus correspond aux pages **réelles** de 2026.

## Gabarit `autorisations.yaml` (à remplir par l’équipe, jamais commité)

Le registre de la commande (`WISP_AUTORISATIONS`, sinon `autorisations.yaml` à la racine) attend une ligne par hôte,
avec le **texte de l'accord**. À reporter, avec le texte exact de chaque accord :

```yaml
sites:
  - hote: www.leboncoin.fr
    autorisation: "accord écrit du propriétaire, daté, référence ..."
  - hote: www.vinted.fr
    autorisation: "…"
  # … une ligne par hôte, texte réel de l'accord …
```

## Prochaines étapes proposées

1. **Banc de mesure** `scripts/banc_autorise.py` (à écrire) : lit cette matrice, joue `profiler` + `--essai` borné sur
   chaque cible (hors ligne d'abord sur des faux sites, puis réellement par l’équipe), écrit `docs/essais/waf-autorise-<date>.md`.
2. **Sonde d'empreinte** : brancher `profils.verrou` + la sonde labo `/__signals` (JA3/JA4) pour vérifier la cohérence
   avant chaque passe réelle.
3. **Solveur** : tester la voie optionnelle sur les cibles DataDome (leboncoin, seloger) et Turnstile, **avec une clé
   fournie par l’équipe**, jamais par défaut.
4. Remplir `autorisations.yaml` avec le texte de chaque accord (étape de l’équipe).
