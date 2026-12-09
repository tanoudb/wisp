# Audit anti-blocage — 403, défis, contournements (2026-12-09)

But : dire ce que Wisp fait déjà bien quand un site refuse, ce qui manquait, ce qui a été corrigé, et ce qui reste
**volontairement** hors de portée. Aucune cible réelle n'a été appelée pour cet audit : lecture du code, du corpus et des
tests.

## La ligne rouge, dite d'abord

Wisp **ne résout pas les CAPTCHA** et ne forge aucun jeton : pas de solveur tiers, pas de service de résolution, pas de
`cf_clearance` inventé, pas de rotation de mandataires pour échapper à un bannissement. Ce n'est pas un oubli : c'est une
règle du produit, écrite dans `godmode.py` (lignes dures), `moteur_stealthplex.py` (sous-moteurs `cloudscraper`,
`scrapling`, `seleniumbase` refusés à la construction) et `docs/DECISIONS.md`. Elle a deux raisons : le droit (un défi est
un contrôle d'accès ; le franchir automatiquement engage l'utilisateur) et la sûreté du produit (un faux succès vaut moins
qu'un arrêt net et expliqué).

Ce qui est renforcé ici, c'est la **chaîne de décision** : reconnaître plus tôt et plus précisément, s'arrêter sans
insister, nommer la cause, garder les données déjà lues et permettre une reprise propre.

## La chaîne, de la réponse à l'arrêt

| Étape | Module | Ce qu'elle fait | Tests |
|---|---|---|---|
| 1. Juger la réponse | `blocage.py` | statut, en-têtes, signatures de fournisseurs, mots génériques, intégrité ; verdict `ok`, `bloque`, `defi`, `limite`, `vide` | `test_blocage.py` (corpus), `test_blocage_structure.py` |
| 2. Choisir le transport | `transport.py` | client nu seulement s'il est prouvé ; au premier refus, empreinte Chrome pour toute la passe | `test_transport_*.py` |
| 3. Monter d'un cran | `escalade.py`, `moteur_stealthplex.py` | `rapide` → `stealthplex` → `navigateur` → `navigateur-identite`, une montée par verdict, jamais de retour | `test_escalade.py`, `test_defis.py` |
| 4. Arrêter | `sentinelle.py`, `parcours.py` | premier signe d'alerte = arrêt, aucun nouvel essai ; code 3 au départ | `test_defi_depart.py`, `test_godmode.py` |
| 5. Ralentir | `rythme.py` | 429, 503, `limite` et `bloque` : `max(Retry-After, base × 2^n)`, plafond, `trop_longue` | `test_rythme*.py` |
| 6. User l'identité | `usure.py`, `identite.py` | score (défis, alertes, pages), retrait avant bannissement, alerte = 1 h de repos | `test_usure.py`, `test_identite.py` |
| 7. Garder et reprendre | `etat.py`, `parcours.py` | page d'alerte remise en file, données déjà lues écrites, `reprendre` | `test_reprise*.py` |

## Ce qui est déjà solide

- **Couverture fournisseurs** : Cloudflare (`cf-mitigated`, `cf-error-code`, `orchestrate`, `__blnChallengeStore`),
  DataDome (`captcha-delivery.com`, `x-datadome`, cookie), Akamai (`Reference #`, `errors.edgesuite.net`, « Pardon Our
  Interruption »), PerimeterX/HUMAN (`px-captcha`, `captcha.px-cdn.net`, `_pxAppId`), Imperva (`Incapsula incident ID`,
  `_Incapsula_Resource`), AWS WAF (`x-amzn-waf-action`, structure `challenge-container`), Kasada (`x-kpsdk-ct`),
  CloudFront, Sucuri. Le corpus couvre les cinq verdicts et chaque fournisseur.
- **Faux positif bon marché, faux négatif grave** : `juger` est conçu pour signaler dans le doute ; une erreur interne du
  détecteur rend `bloque`, jamais `ok` (filet `except` en tête de `juger`). Une page qui cite une signature dans un
  `<pre>`/`<code>` ne compte pas.
- **Pas de tempête** : la sentinelle s'arrête au premier signe ; `escalade` ne monte qu'une fois par verdict et ne
  redescend jamais ; la montée est verrouillée pour toute la passe dès qu'une protection est vue (`_voir_une_protection`).
- **Pas d'acharnement sur le débit** : `DebitHote` obéit à `Retry-After` (plafonné à un jour), double l'attente à chaque
  blocage, et rend la main (`trop_longue`) au-delà de 600 s.
- **Identité protégée** : usure avant bannissement, alerte = une heure, un 403 annoncé (`X-Wisp-Refus: bannissement`)
  retire l'identité sans nouvel essai.
- **godmode reste borné** : il lève robots.txt, la ligne `autorisation`, le périmètre, le rythme et les abandons mous ;
  il ne touche ni `--defis`, ni `resoudre_defis`, ni les 401/403/407/429/503, ni le ralentissement. `test_godmode.py`
  vérifie qu'aucun nom de solveur/jeton n'apparaît et qu'aucun appel de résolution n'est fait.

## Faiblesses trouvées

| # | Constat | Gravité | État |
|---|---|---|---|
| F1 | Un 403 **muet** (corps sans signature) était rendu « statut 403 avec du HTML », sans fournisseur, alors que les en-têtes (`cf-ray`, `x-datadome`, `x-iinfo`, `x-sucuri-id`, cookie de défi) disent souvent qui est devant. `docs/analyse-403.md` le décrivait ; rien ne l'appliquait. | moyenne | **corrigé** |
| F2 | L'alerte d'un 403 ne portait jamais le fournisseur : l'écran et `resume.json` disaient « signe d'alerte (statut 403) », sans piste. C'est le symptôme « 403 opaque ». | moyenne | **corrigé** |
| F3 | `bilan_escalade()["dernier_verdict"]` perdait le fournisseur (les montées le gardaient, pas le verdict final). | faible | **corrigé** |
| F4 | Un 403 **applicatif** (nginx nu, API `{"error":"forbidden"}`, ACL) fait quand même ouvrir `stealthplex` puis Chrome : coût et signe d'insistance pour un refus qui ne changera pas. `docs/analyse-403.md` proposait de l'arrêter ; c'est un changement de conduite, non tranché. | moyenne | ouvert (question à l’équipe) |
| F5 | Un 403 de **défi** à la première page reste classé « banni » pour l'identité (`verdict_identite`), même quand le corps est un CAPTCHA. C'est conservateur (on retire une identité plutôt que d'insister), mais ça use une identité pour un défi, pas pour un bannissement. | faible | ouvert (assumé) |
| F6 | Les signatures d'en-têtes ne sont pas exhaustives (nouveaux fournisseurs, en-têtes propriétaires). Une absence n'est pas une preuve d'absence de WAF : c'est pour cela que F1 dit « probable » et ne change pas l'escalade. | faible | par conception |
| F7 | Aucune limite par hôte au-delà de la passe : deux commandes relancées à la suite ne partagent pas le backoff (l'identité en alerte, elle, est partagée). | faible | ouvert |

## Ce qui a changé (F1, F2, F3)

- `src/wisp/infrastructure.py` (nouveau, module neutre) : la table des en-têtes d'infrastructure, déplacée depuis
  `profil.py`, plus `waf_probable(entetes)` (fournisseur + en-tête) et `dire_waf(entetes)` (phrase). `cloudfront` est
  exclu de la protection anti-robot : c'est un CDN, pas un WAF.
- `blocage.py` : sur un 403 que le corps n'a pas signé, `statut 403 : WAF probable, cloudflare (en-tête cf-ray)` avec
  `fournisseur="cloudflare"`, ou `statut 403 : refus sans signe de WAF`. **`etat` reste `bloque`, `ESCALADE` est
  inchangé** : la conduite de l'escalade est identique, seul le diagnostic progresse.
- `sentinelle.py` : l'alerte d'un 403 sans motif de bannissement porte le même diagnostic ; un 429, un 401 et un
  bannissement annoncé gardent leur message d'avant.
- `escalade.py` : `dernier_verdict` porte `fournisseur`.
- `profil.py` : lit la table depuis `infrastructure.py` (même sortie pour `wisp profiler`).

Effet visible : `wisp profiler` affiche désormais `verdict : bloque [cloudflare] : statut 403 : WAF probable, …`, et
`resume.json` / l'écran d'arrêt nomment la protection au lieu de « statut 403 » seul.

## Ce qu'il reste à décider (F4)

Deux options, à trancher par l’équipe :

1. **Ne pas ouvrir de navigateur sur un « refus sans signe de WAF »** (une seule tentative HTTP, puis arrêt). Économise
   ~5 s et une ouverture de Chrome par refus applicatif ; risque : un WAF qui ne signe rien ne sera plus franchi par
   Chrome.
2. **Garder la montée** (comportement actuel) et se contenter du diagnostic. C'est le choix conservateur pour un produit
   dont le taux de réussite compte plus que le coût d'un essai.

Recommandation : option 2 tant que la mesure réelle ne montre pas de refus applicatifs fréquents ; mesurer avant de
changer (`scripts/banc_sites_reels.py`, les 43 cibles).

## Comment lire un blocage

- `wisp profiler <url>` : fournisseurs et verdict de la page de départ, avant toute récolte.
- `resume.json` : `arret.detail` (le diagnostic), `escalade.montees` (fournisseur et motif à chaque cran),
  `escalade.dernier_verdict`, `godmode: true|false`.
- Code de sortie `3` : défi ou refus à la page de départ (rien n'a été récolté) ; `1` : passe interrompue.
- Dans tous les cas : vérifier l'autorisation de la cible (`autorisations.yaml`), préférer une API ou un export officiel,
  et laisser une personne passer le défi (`--humain`, fenêtre visible) plutôt que d'automatiser sa résolution.

## Vérification

```bash
uv run pytest -q tests/test_blocage.py tests/test_alertes_403.py tests/test_infrastructure.py \
  tests/test_gardes.py tests/test_escalade.py tests/test_defis.py tests/test_godmode.py
```

210 tests passent (09/12/2026).
