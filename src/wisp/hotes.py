"""Hôtes autorisés : LA fonction de correspondance, et le contrôle d'un motif d'hôte.

Un motif est soit un hôte exact (`exemple.fr`), soit un joker de sous-domaines (`*.exemple.fr`) : il reconnaît tout
sous-domaine de `exemple.fr` (`www.exemple.fr`, `a.b.exemple.fr`), jamais `exemple.fr` lui-même (à lister à part) ni
`malexemple.fr` (la comparaison se fait sur le suffixe `.exemple.fr` entier).

Tous les contrôles de périmètre passent par `correspond` : départ et liens d'une recette, fiche, sitemap, redirections,
verrou réseau du navigateur, gestionnaire d'identités, relais. Aucune autre comparaison de périmètre ailleurs.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from functools import lru_cache
from urllib.parse import urlsplit

JOKER = "*."

# Suffixes que des tiers sans lien entre eux se partagent : `*.co.uk` ou `*.github.io` ouvrirait des milliers de sites
# qui n'ont rien à voir avec le site visé. Un joker ne peut pas viser ces suffixes (`*.monsite.github.io` reste permis).
SUFFIXES_PARTAGES = frozenset(
    {
        "co.uk", "org.uk", "me.uk", "ac.uk", "gov.uk",
        "com.au", "net.au", "org.au",
        "co.jp", "or.jp", "ne.jp",
        "co.nz", "co.za", "co.in", "co.kr",
        "com.br", "com.cn", "com.mx", "com.tr", "com.ar",
        "github.io", "gitlab.io", "netlify.app", "vercel.app", "pages.dev", "workers.dev",
        "herokuapp.com", "blogspot.com", "appspot.com", "web.app", "firebaseapp.com",
        "cloudfront.net", "azurewebsites.net", "amazonaws.com", "s3.amazonaws.com",
        "onrender.com", "fly.dev", "glitch.me", "repl.co", "wordpress.com", "wixsite.com", "weebly.com",
    }
)  # fmt: skip


@lru_cache(maxsize=4096)
def normaliser(hote: str) -> str:
    """Forme de comparaison : minuscules, sans espace, sans crochets (IPv6), sans point final, IDN en punycode."""
    h = hote.strip().lower().removeprefix("[").removesuffix("]").rstrip(".")
    try:
        return h.encode("idna").decode("ascii")
    except UnicodeError:
        return h  # ce qu'on ne sait pas convertir est comparé tel quel : jamais une correspondance par accident


def est_joker(motif: str) -> bool:
    return normaliser(motif).startswith(JOKER)


def correspond(hote: str, motifs: Iterable[str]) -> bool:
    """`hote` est-il reconnu par l'un des `motifs` (hôte exact ou joker `*.domaine`) ? Hôte vide : jamais."""
    h = normaliser(hote)
    if not h:
        return False
    for motif in motifs:
        m = normaliser(motif)
        if m.startswith(JOKER):
            suffixe = m[1:]  # « .exemple.fr »
            if len(h) > len(suffixe) and h.endswith(suffixe):
                return True
        elif m == h:
            return True
    return False


def controler_motif(motif: str) -> str | None:
    """Le défaut d'un motif d'hôte de recette ou de `--hote` (texte à montrer), ou `None` s'il est acceptable.

    Refusés : un `*` seul ou ailleurs qu'en tête (`*.`), un joker sur un domaine d'un seul label (`*.fr`) et sur un
    suffixe partagé (`SUFFIXES_PARTAGES`) ; un hôte avec schéma, chemin, identifiants ou espace."""
    m = normaliser(motif)
    if not m:
        return "hôte vide"
    if any(c in m for c in " /@?#\\") or "://" in m:
        return f"« {motif} » : un nom d'hôte seul est attendu (ni schéma, ni chemin, ni identifiants)"
    if m == "*":
        return "« * » ouvrirait tout le web : écrire un joker de sous-domaines, par exemple « *.exemple.fr »"
    if "*" in m and not m.startswith(JOKER):
        return f"« {motif} » : le joker ne s'écrit qu'en tête, sous la forme « *.exemple.fr »"
    if "*" in m[len(JOKER) :]:
        return f"« {motif} » : un seul joker, en tête (« *.exemple.fr »)"
    if m.startswith(JOKER):
        domaine = m[len(JOKER) :]
        if domaine.count(".") < 1 or not all(domaine.split(".")):
            return (
                f"« {motif} » : un joker doit viser un domaine d'au moins deux labels (« *.exemple.fr »), "
                f"pas « {domaine} »"
            )
        if domaine in SUFFIXES_PARTAGES:
            return (
                f"« {motif} » : « {domaine} » est un suffixe que des sites sans lien entre eux se partagent ; "
                f"viser le domaine du site (« *.monsite.{domaine} »)"
            )
    return None


def lignes_hors_site(ecartes: dict) -> list[str]:
    """Les lignes à montrer pour les liens écartés par hôte (`Etat.hors_site_par_hote`) : les premiers hôtes, chacun
    avec la phrase à copier. Aucune ligne s'il n'y en a pas."""
    if not ecartes or not ecartes["total"]:
        return []
    lignes = [f"Liens hors périmètre écartés : {ecartes['total']}, par hôte :"]
    for h in ecartes["hotes"]:
        lignes.append(f"  {h['nb']} vers {h['hote']} : ajoutez --hote {h['hote']}")
    if ecartes["autres"]:
        lignes.append(f"  {ecartes['autres']} vers d'autres hôtes")
    return lignes


def hotes_du_site(adresse: str) -> list[str]:
    """Les hôtes d'une recette écrite par Wisp pour le site de `adresse` : `[B, "*.B"]`, où B est l'hôte sans un `www.`
    de tête (donc `www.B` est couvert). Jamais choisis par le modèle de langue. Un hôte local ou une adresse IP n'a pas
    de sous-domaines : `[hôte]` seul ; de même quand le joker serait refusé (`controler_motif`)."""
    hote = normaliser(urlsplit(adresse).hostname or "")
    base = hote.removeprefix("www.") if hote.count(".") >= 2 else hote  # `www.fr` reste `www.fr`
    if _est_adresse_ip(base) or controler_motif(f"{JOKER}{base}") is not None:
        return [base]
    return [base, f"{JOKER}{base}"]


def meme_site(origine: str, cible: str) -> bool:
    """`cible` est-il un hôte du même site que `origine` ? Le site est celui de `hotes_du_site` : l'hôte sans `www.`
    et ses sous-domaines. Jamais un domaine tiers, ni un autre site d'un suffixe partagé (`*.github.io`), ni un hôte
    voisin d'une adresse IP. Ce n'est PAS un contrôle de périmètre : il se fait à part (`perimetre.verifier_url`)."""
    if not normaliser(origine):
        return False
    return correspond(cible, hotes_du_site(f"https://{origine}/"))


def meme_domaine(origine: str, cible: str) -> bool:
    """`cible` est-il un sous-domaine du domaine parent de `origine` (`ssl-api.exemple.fr` pour `world.exemple.fr`) ?
    Le parent est l'hôte sans son premier label, et seulement si un joker sur lui serait permis (`controler_motif` :
    `co.uk`, `github.io` sont des suffixes partagés, `a.co.uk` et `b.co.uk` ne sont pas le même site). Ne donne aucun
    droit : l'hôte voisin n'entre dans une recette qu'exact, après la lecture de son robots.txt."""
    hote, voisin = normaliser(origine), normaliser(cible)
    if not hote or not voisin or hote.count(".") < 2 or _est_adresse_ip(hote):
        return False
    parent = hote.split(".", 1)[1]
    return controler_motif(f"{JOKER}{parent}") is None and voisin.endswith("." + parent)


def _est_adresse_ip(hote: str) -> bool:
    try:
        ipaddress.ip_address(hote)
    except ValueError:
        return False
    return True
