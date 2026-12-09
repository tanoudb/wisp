"""Ce que les en-têtes d'une réponse laissent voir de l'infrastructure devant un site.

Deux lectures, volontairement séparées :

- `fournisseurs_des_entetes` : tous les fournisseurs reconnaissables (CDN compris, `cloudfront` par exemple), pour le
  profil et ses rapports. Un fournisseur reconnu n'est **pas** un blocage : c'est `blocage.juger` qui dit si la page est
  refusée.
- `waf_probable` : le premier fournisseur qui **vend une protection contre les robots**, avec l'en-tête qui le dit. Il
  sert au seul cas où le corps ne dit rien (un 403 muet) : « WAF probable », jamais « WAF certain ». Un 403 de l'origine
  traverse aussi un CDN sans que celui-ci en soit la cause ; ces en-têtes disent qu'il est devant, pas qu'il a refusé.

Module neutre (aucun import du moteur) : `blocage`, `sentinelle` et `profil` le lisent, il n'importe aucun d'eux.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

# (fournisseur, en-tête, motif cherché dans sa valeur ou None s'il suffit qu'il existe).
SIGNATURES_ENTETES: tuple[tuple[str, str, re.Pattern[str] | None], ...] = (
    ("cloudflare", "cf-ray", None),
    ("cloudflare", "cf-mitigated", None),
    ("cloudflare", "server", re.compile(r"cloudflare", re.IGNORECASE)),
    ("akamai", "server", re.compile(r"akamai", re.IGNORECASE)),
    ("akamai", "x-akamai-transformed", None),
    ("akamai", "akamai-grn", None),
    ("datadome", "x-datadome", None),
    ("datadome", "x-datadome-cid", None),
    ("datadome", "set-cookie", re.compile(r"\bdatadome=", re.IGNORECASE)),
    ("perimeterx", "x-px-blocked", None),
    ("perimeterx", "set-cookie", re.compile(r"\b_px\w*=", re.IGNORECASE)),
    ("imperva", "x-iinfo", None),
    ("imperva", "x-cdn", re.compile(r"imperva|incapsula", re.IGNORECASE)),
    ("imperva", "set-cookie", re.compile(r"\b(?:incap_ses|visid_incap)\w*=", re.IGNORECASE)),
    ("awswaf", "x-amzn-waf-action", None),
    ("cloudfront", "x-amz-cf-id", None),
    ("cloudfront", "via", re.compile(r"cloudfront", re.IGNORECASE)),
    ("kasada", "x-kpsdk-ct", None),
    ("sucuri", "x-sucuri-id", None),
    ("sucuri", "server", re.compile(r"sucuri", re.IGNORECASE)),
)

# Ceux qui vendent une protection contre les robots. `cloudfront` seul est un réseau de diffusion : il n'en fait pas
# partie (même règle que `transport.FOURNISSEURS_ANTI_ROBOT`).
FOURNISSEURS_PROTECTION = frozenset(
    {"cloudflare", "akamai", "datadome", "perimeterx", "imperva", "awswaf", "kasada", "sucuri"}
)


def _entetes(entetes: Mapping[str, str] | None) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in (entetes or {}).items()}


def _trouves(en: Mapping[str, str], permis: frozenset[str] | None = None) -> list[tuple[str, str]]:
    trouves: list[tuple[str, str]] = []
    vus: set[str] = set()
    for fournisseur, nom, motif in SIGNATURES_ENTETES:
        if fournisseur in vus or (permis is not None and fournisseur not in permis):
            continue
        valeur = en.get(nom)
        if valeur is None:
            continue
        if motif is None or motif.search(valeur):
            vus.add(fournisseur)
            trouves.append((fournisseur, nom))
    return trouves


def fournisseurs_des_entetes(entetes: Mapping[str, str] | None) -> tuple[str, ...]:
    """Les fournisseurs que les en-têtes laissent reconnaître, chacun avec l'en-tête qui le dit (CDN compris)."""
    return tuple(f"{f} (en-tête {nom})" for f, nom in _trouves(_entetes(entetes)))


def waf_probable(entetes: Mapping[str, str] | None) -> tuple[str, str] | None:
    """Le premier fournisseur de protection contre les robots que les en-têtes laissent voir, avec l'en-tête qui le
    dit : `("cloudflare", "cf-ray")`, ou None. Ne dit jamais que c'est lui qui a refusé : « probable »."""
    trouves = _trouves(_entetes(entetes), FOURNISSEURS_PROTECTION)
    return trouves[0] if trouves else None


def dire_waf(entetes: Mapping[str, str] | None) -> str | None:
    """`waf_probable` en une phrase : « cloudflare (en-tête cf-ray) », ou None."""
    waf = waf_probable(entetes)
    return f"{waf[0]} (en-tête {waf[1]})" if waf else None
