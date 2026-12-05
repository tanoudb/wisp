"""Deviner les pages d'après : quand la page suivante qu'un site annonce suit un modèle évident, les pages encore
d'après se devinent sans risque et peuvent être demandées en avance.

Évident : l'adresse de la page suivante ne diffère de l'adresse de la page lue que par UN nombre, qui avance de `pas`
(1 pour un numéro de page, la taille du lot pour un décalage), le reste étant identique (`/p/2` → `/p/3`,
`?page=4` → `?page=5`, `page-9.html` → `page-10.html`). Tout autre cas : rien n'est deviné.

Une page devinée n'est qu'une lecture d'avance : elle n'entre dans la récolte que si un vrai lien la désigne ensuite
(`parcours.Parcours._deviner_la_suite`) ; sinon sa réponse est jetée.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

_NOMBRE = re.compile(r"\d+")
NOMBRE_MAX_DE_CHIFFRES = 9  # au-delà, ce n'est pas un numéro de page (identifiant, horodatage)


def _morceaux(adresse: str) -> tuple[str, str, list[str]] | None:
    """(schéma, hôte, morceaux alternés texte/nombre du chemin et de la requête) ou None."""
    p = urlsplit(adresse)
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    reste = p.path + ("?" + p.query if p.query else "")
    return p.scheme, p.netloc.lower(), re.split(r"(\d+)", reste)


def deviner_la_suite(courante: str, suivante: str, combien: int, pas: int = 1) -> list[str]:
    """Les `combien` adresses après `suivante` si elle suit un modèle évident par rapport à `courante`, sinon []."""
    if combien < 1 or pas < 1:
        return []
    a, b = _morceaux(courante), _morceaux(suivante)
    if a is None or b is None or a[:2] != b[:2] or len(a[2]) != len(b[2]):
        return []
    difference: int | None = None
    for i, (x, y) in enumerate(zip(a[2], b[2], strict=True)):
        if x == y:
            continue
        if difference is not None or i % 2 == 0:
            return []  # deux endroits changent, ou du texte change : pas un simple numéro
        difference = i
    if difference is None:
        return []
    avant, apres = a[2][difference], b[2][difference]
    if len(apres) > NOMBRE_MAX_DE_CHIFFRES or int(apres) - int(avant) != pas:
        return []
    largeur = len(apres) if apres.startswith("0") else 0  # `page-007` garde ses zéros
    p = urlsplit(suivante)
    rendues: list[str] = []
    for k in range(1, combien + 1):
        nombre = str(int(apres) + k * pas).zfill(largeur)
        morceaux = list(b[2])
        morceaux[difference] = nombre
        reste = "".join(morceaux)
        chemin, _, requete = reste.partition("?")
        rendues.append(p._replace(path=chemin, query=requete, fragment="").geturl())
    return rendues


def valeur_du_parametre(adresse: str, nom: str) -> int | None:
    """La valeur entière du paramètre `nom` de l'adresse, ou None."""
    for morceau in urlsplit(adresse).query.split("&"):
        cle, _, valeur = morceau.partition("=")
        if cle == nom and valeur.isdigit():
            return int(valeur)
    return None
