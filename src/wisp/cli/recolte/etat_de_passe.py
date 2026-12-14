"""L'état gardé d'une passe, relu par la reprise, l'état et la notation : recette, périmètre, défis, godmode.

`_passe_de` ouvre le dossier et la dernière passe (ou un refus) ; `_recette_de_la_passe` relit la recette et son
périmètre (`--hote` gardés dans l'état d'une reprise, ou `--hote` de cette reprise) ; `_defis_de_la_passe` et
`_hotes_de_la_passe` leurs réglages ; `_passe_en_godmode` et `_passe_en_strict` l'annoncent à la reprise.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ...etat import Etat
from ...parcours import RefusParcours
from ...recettes import Recette, lire_texte
from ...reglage_defis import ReglageDefis, defis_effectifs
from ..commun import (
    _dossier,
    _lire_recette,
    recette_elargie,
)


def _passe_de(args: argparse.Namespace) -> tuple[Path, dict[str, Any]]:
    """Dossier et dernière passe de la récolte nommée, ou refus."""
    dossier = _dossier(args, args.nom)
    if not (dossier / "etat.sqlite3").is_file():
        raise RefusParcours(f"aucune récolte « {args.nom} » dans {dossier} (`--sortie` si elle est ailleurs)")
    etat = Etat(dossier / "etat.sqlite3")
    try:
        passe = etat.derniere_passe()
    finally:
        etat.fermer()
    if passe is None:
        raise RefusParcours(f"aucune passe dans l'état de « {args.nom} »")
    return dossier, passe


def _passe_en_godmode(passe: dict[str, Any]) -> bool:
    """La passe a-t-elle été lancée avec `--godmode` ? Gardé dans son état : la reprise reste en godmode."""
    return bool((passe["options"] or {}).get("godmode", False))


def _passe_en_strict(passe: dict[str, Any]) -> bool:
    """La passe a-t-elle été lancée avec `--strict` ? Gardé dans son état : la reprise compte les échecs de lecture
    de la même façon (sans, une reprise ne change pas le code de sortie de la passe)."""
    return bool((passe["options"] or {}).get("strict", False))


def _recette_de_la_passe(
    passe: dict[str, Any], *, en_plus: Iterable[str] = (), dire: bool = False
) -> tuple[Recette, str]:
    """La recette de la passe, avec son périmètre : les hôtes de `--hote` gardés dans l'état de la passe (et ceux de
    `en_plus`, demandés à cette reprise). Une reprise garde donc le même périmètre."""
    chemin = Path(passe["chemin_recette"])
    godmode = _passe_en_godmode(passe)  # une passe lancée en godmode se relit comme elle a été lancée
    if chemin.is_file():
        recette, texte = _lire_recette(chemin, sans_autorisation=godmode)
    else:
        print(f"Recette d'origine absente ({chemin}) : copie gardée au début de la passe.", flush=True)
        texte = passe["texte_recette"]
        recette = lire_texte(texte, source="copie de la passe", sans_autorisation=godmode)
    gardes = tuple((passe["options"] or {}).get("hotes_en_plus", ()))
    if dire and (gardes or tuple(en_plus)):
        print(
            "Périmètre de la reprise : les hôtes de la recette, plus ceux de --hote : "
            f"{', '.join(dict.fromkeys([*gardes, *en_plus]))}.",
            flush=True,
        )
    return recette_elargie(recette, [*gardes, *en_plus]), texte


def _hotes_de_la_passe(passe: dict[str, Any], nouveaux: Iterable[str] = ()) -> tuple[str, ...]:
    """Les hôtes ajoutés par `--hote` : ceux gardés dans la passe, puis ceux de cette reprise."""
    return tuple(dict.fromkeys([*(passe["options"] or {}).get("hotes_en_plus", ()), *nouveaux]))


def _defis_de_la_passe(passe: dict[str, Any], recette: Recette) -> ReglageDefis:
    """Le réglage des défis de la passe (gardé dans son état), sinon celui de la recette (passe plus ancienne)."""
    gardee = (passe["options"] or {}).get("defis")
    return ReglageDefis.depuis_dict(gardee) if gardee else defis_effectifs(recette)
