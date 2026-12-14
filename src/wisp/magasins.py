"""Le magasin de CA de la vérification TLS du client HTTP : nommé, jamais muet.

Pourquoi à part : `curl_cffi` porte le magasin de certificats de **libcurl**, pas celui du venv. Une racine qu'un
site sert (mesuré le 13/12/2026 : `Certum Trusted Root CA` chez Interenchères, présente dans le `certifi` du venv et
dans le trousseau macOS, absente du magasin de `curl_cffi`) y manque : la lecture échoue alors que le site est
correct, et le message parle à tort d'un intermédiaire non envoyé. Un booléen ne pouvait pas nommer un magasin : il ne
savait que couper la vérification, ce qui n'est jamais acceptable.

Ici, la vérification reste **exigée** ; seul le magasin se nomme :
- le magasin nommé explicitement : `cafile` d'une recette, option `--cafile`, ou `WISP_CAFILE` ;
- sinon celui du venv : le fichier de `certifi` (dépendance du paquet), jamais le magasin implicite de `curl_cffi`.

Un magasin nommé qui n'existe pas, qui n'est pas un fichier, qui est illisible ou qui ne porte aucun certificat est
refusé (`ValueError`) avant toute requête : jamais un magasin muet ou à moitié lu.
"""

from __future__ import annotations

import os
from pathlib import Path

VARIABLE = "WISP_CAFILE"  # le magasin nommé pour tous les moteurs du processus (comme les autres `WISP_*`)

# Un magasin de CA est un fichier PEM : au moins un certificat. Un fichier vide, un binaire ou une page HTML est
# refusé avec ce message, avant toute requête.
_MARQUE_PEM = "BEGIN CERTIFICATE"


def controler_cafile(valeur: str | Path | None) -> str | None:
    """Le chemin absolu du magasin nommé (`cafile` ou `WISP_CAFILE`), ou `None` : aucun magasin nommé. Un chemin qui
    n'existe pas, qui n'est pas un fichier, qui est illisible ou qui ne porte aucun certificat lève `ValueError`."""
    if valeur is None:
        return None
    brut = str(valeur).strip()
    if not brut:
        return None
    chemin = Path(brut).expanduser()
    try:
        chemin = chemin.resolve()
    except OSError as erreur:  # un lien cassé, un chemin trop long : rien n'est lu
        raise ValueError(f"cafile : {chemin} introuvable ({type(erreur).__name__})") from None
    if not chemin.exists():
        raise ValueError(f"cafile : {chemin} n'existe pas")
    if not chemin.is_file():
        raise ValueError(f"cafile : {chemin} n'est pas un fichier")
    try:
        texte = chemin.read_text(encoding="utf-8", errors="replace")
    except OSError as erreur:
        raise ValueError(f"cafile : {chemin} illisible ({type(erreur).__name__})") from None
    if _MARQUE_PEM not in texte:
        raise ValueError(f"cafile : {chemin} ne porte aucun certificat PEM")
    return str(chemin)


def magasin(cafile: str | Path | None = None) -> str:
    """Le magasin de CA de la vérification TLS : `cafile` nommé (sinon `WISP_CAFILE`), sinon celui du venv
    (`certifi`). Rend toujours un chemin : la vérification n'est jamais coupée, jamais laissée au magasin implicite de
    `curl_cffi`."""
    nomme = controler_cafile(cafile if cafile is not None else os.environ.get(VARIABLE))
    if nomme is not None:
        return nomme
    import certifi  # la dépendance du paquet : le magasin du venv, celui que `pip`/`uv` a installé

    return certifi.where()
