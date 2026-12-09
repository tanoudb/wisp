# Analyse du classement des 403

Lecture seule de `blocage.py`, `gardes.py`, `sentinelle.py` (aucun code modifié). But : mieux décider entre « s'arrêter » et « monter d'un cran », pas contourner.

## État actuel : un 403 a trois destins

| Cas | Qui le décide | Effet |
|---|---|---|
| 403 + corps JSON `{"bloque_par": "bannissement"}` | `gardes.refus_explicite` | hôte arrêté pour la passe, aucune montée |
| 403 + en-tête `X-Wisp-Refus: bannissement` | `sentinelle._motif_de_page` → `verdict_identite` = `banni` | identité bannie, remplaçable ; `blocage` dit `bloque` |
| tout autre 403 | `blocage._juger` | `bloque` ou `defi` → montée (`ESCALADE`) |

Le troisième cas mélange deux réalités : un WAF qui filtre (une montée peut aider) et un refus applicatif (serveur, ACL, page réservée : monter ne sert à rien, gaspille et peut aggraver). Ex. `juger(403, {"server": "cloudflare", "cf-ray": "…"}, "<html>Forbidden</html>")` rend `bloque : statut 403 avec du HTML`, `fournisseur=None`, exactement comme un 403 d'un nginx nu.

## (1) Où distinguer « WAF probable » et « bannissement explicite »

- **Bannissement explicite** : déjà bien isolé dans `gardes.refus_explicite` (motif JSON). Ne rien changer.
- **WAF probable** : le seul bon endroit est `blocage._juger`, juste avant la ligne `if statut in STATUTS_REFUS or statut == 503:` (l. 617). Tout ce qui précède a déjà rendu un verdict avec `fournisseur` quand une signature est trouvée ; ce qui arrive là est un 403 « muet ». C'est là qu'on peut lire les en-têtes d'infrastructure pour dire `waf_probable` ou `inconnu`.
- Pas dans `gardes.py` ni `sentinelle.py` (figés, et ils ne jugent pas la montée).

## (2) Signaux disponibles dans la réponse

Déjà lus :
- statut ; `cf-mitigated` ; `x-amzn-waf-action` ; `x-kpsdk-ct` ; `X-Wisp-Refus` ; `Retry-After` ;
- corps : motif JSON Arena, `SIGNATURES`, `MARQUEURS_DEFI`, balises (Pardon, px-captcha, Sucuri), code `cf-error-code`, widgets CAPTCHA ;
- forme : HTML ou non, taille, texte visible.

Présents mais **non lus** (signal faible, à combiner) :
- `server: cloudflare` / `cf-ray` (Cloudflare) ; `server: AkamaiGHost` (Akamai) ; `x-datadome`, `x-dd-b` (DataDome) ; `x-iinfo`, `x-cdn: Imperva` (Imperva) ; `x-sucuri-id` (Sucuri) ; `x-amz-cf-id`, `x-cache: Error from cloudfront` (CloudFront) ; `set-cookie` portant `__cf_bm`, `datadome=`, `incap_ses`, `_px`.

Limite : ces en-têtes disent qu'un CDN/WAF est devant le site, pas que c'est lui qui a refusé (un 403 de l'origine traverse aussi Cloudflare). D'où « probable », jamais affirmé.

Signaux d'un refus applicatif (contre-indices de WAF) : aucun des en-têtes ci-dessus, `server: nginx|Apache|gunicorn…`, corps très court type « 403 Forbidden » par défaut du serveur, `content-type: application/json` avec un message d'API (`{"error": "forbidden"}`).

## (3) Impact sur `gardes.py` d'un motif `waf_probable`

- **Ne pas l'ajouter à `gardes.CODES`** : tout code de `refus_explicite` arrête l'hôte (`parcours._alerte_refus_explicite`, `escalade` l. 299, `moteur_stealthplex` l. 132). Un `waf_probable` là dedans couperait justement les cas où la montée est utile, et casserait `test_403_simple_reste_une_montee`.
- `gardes.py` reste inchangé : impact nul si `waf_probable` vit dans `blocage.Verdict.fournisseur`/`motif`.
- `sentinelle.verdict_identite` : inchangé (un 403 non banni reste `alerte`, sauf première page).

## (4) Tests

Existants qui couvrent les 403 :
- `test_gardes.py` (7) : les trois codes, 403 simple = montée, priorité sur la mémoire.
- `test_blocage.py` (22) + corpus `corpus_blocage/` (`cloudflare_1010/1012/1020`, `akamai_reference_403`, `awswaf_block_403`, `cloudfront_403`, `datadome_*_403`, `perimeterx_*_403`, `generique_403_html`, `generique_403_sans_html`).
- `test_site_bannissement.py` (4), `test_blocage_etude_reelle.py` (403 de défi puis 200).

À ajouter :
1. Corpus : `cloudflare_403_muet.html` (en-têtes `server: cloudflare`, `cf-ray`, corps « Forbidden ») → `bloque`, `fournisseur="cloudflare"`, motif « WAF probable ».
2. Corpus : `origine_403_nginx.html` (`server: nginx`, page par défaut) → `bloque`, `fournisseur=None`, motif « refus sans signe de WAF ».
3. Corpus : `api_403_json.json` (`{"error":"forbidden"}`, `content-type: application/json`) → idem, `fournisseur=None`.
4. Non-régression `test_gardes.py` : `refus_explicite(403, {"server": "cloudflare", "cf-ray": "x"}, "<html>…")` reste `None`.
5. Non-régression `test_escalade.py` : un 403 `waf_probable` monte toujours ; `Verdict.escalade` vrai dans les deux nouveaux cas (comportement de `auto` intact).

## Recommandation minimale (sans casser `auto`)

1. Dans `blocage.py` seulement, au point l. 617 : si un en-tête d'infrastructure WAF/CDN est présent, rendre `Verdict("bloque", "statut 403 : WAF probable (<en-tête>)", fournisseur)` ; sinon garder le verdict actuel, motif « sans signe de WAF ». `etat` reste `bloque`, `ESCALADE` et `Verdict.escalade` inchangés : `auto` se comporte exactement comme avant.
2. Effet immédiat sans nouvelle logique : `escalade` appelle déjà `_voir_une_protection()` quand `verdict.fournisseur` est rempli, et la mémoire/journaux voient la cause.
3. Étape suivante (hors périmètre, à trancher par l’équipe) : dans `escalade.py`, un 403 « sans signe de WAF » répété au cran supérieur → arrêter l'hôte plutôt que monter encore. C'est là que se gagne l'économie, mais c'est un changement de comportement, donc une décision séparée.

## Mise en œuvre (2026-12-09)

Le point 1 de la recommandation minimale est fait, dans `blocage.py` seulement : `infrastructure.waf_probable(entetes)`
lit les en-têtes d'infrastructure, `Verdict("bloque", "statut 403 : WAF probable, <fournisseur> (en-tête …)", fournisseur)`
si l'un est reconnu, sinon « statut 403 : refus sans signe de WAF ». `etat`, `ESCALADE` et `Verdict.escalade` ne changent
pas : `auto` se comporte exactement comme avant. La même lecture est portée au message d'alerte (`sentinelle.examiner`) et
au `dernier_verdict` de l'escalade ; `profil.py` lit la table depuis `infrastructure.py`. Le point 3 (ne plus monter sur
un refus applicatif répété) reste une décision séparée, consignée dans `docs/audit-anti-blocage-2026-12-09.md` (F4).
