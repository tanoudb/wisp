"""M9, liste puis fiches : le repérage à deux niveaux, partagé par l'essai (`plan`) et la recette (`fabrique`).

Une page de liste porte des blocs répétés ; chaque bloc a un lien vers une fiche, et les adresses des fiches suivent le
même modèle. Quelques fiches sont lues pour l'échantillon. Chaque champ demandé est cherché **aux deux endroits** (le
même repérage, `reperage.reperer`) et pris là où la confiance est la plus haute ; à égalité, dans la fiche (la page
complète de l'enregistrement). Un champ que ni l'une ni l'autre ne donne reste vide, la raison est dite : rien n'est
deviné.

Le lien de la fiche est la clé qui rassemble les deux lectures d'un même enregistrement (`fusion` de la recette).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from .qualite import SpecChamp
from .recettes import chemin_et_parametres
from .reperage import Repere, Vide, blocs_repetes, corps_de, lire_bloc, reperer

LIEN = SpecChamp("lien", "lien")
_ATTENDUS = (Repere, Vide)


@dataclass
class DeuxNiveaux:
    """Ce que le repérage a trouvé : où lire chaque champ (`ou`) et avec quel repère, dans la liste et dans la fiche."""

    lien: Repere  # comment lire, dans un bloc de la liste, l'adresse de sa fiche
    reperes_liste: dict[str, Repere | Vide]
    reperes_fiche: dict[str, Repere | Vide]
    ou: dict[str, str] = field(default_factory=dict)  # champ → « liste », « fiche » ou « » (non lu)

    def repere(self, nom: str) -> Repere | Vide:
        """Le repère retenu pour ce champ (`Vide` avec la raison quand il n'est lu nulle part)."""
        if self.ou.get(nom) == "fiche":
            return self.reperes_fiche[nom]
        if self.ou.get(nom) == "liste":
            return self.reperes_liste[nom]
        return self.reperes_fiche[nom] if isinstance(self.reperes_fiche[nom], Vide) else self.reperes_liste[nom]

    def decrire(self, nom: str) -> str:
        repere = self.repere(nom)
        if isinstance(repere, Vide):
            return repere.decrire()
        return f"{repere.decrire()} [lu dans la {self.ou[nom]}]"


def blocs_et_lien(racine: Any) -> tuple[list[Any], Repere | None]:
    """Les blocs répétés d'une page de liste et le repère du lien de chaque bloc vers sa fiche (`None` si la page
    n'a pas de bloc, ou si aucun lien n'est propre à chaque bloc)."""
    blocs = blocs_repetes(racine)
    if not blocs:
        return [], None
    repere = reperer(blocs, [LIEN])["lien"]
    return blocs, repere if isinstance(repere, Repere) and not repere.adresse_page else None


def adresses_de_fiches(blocs: list[Any], lien: Repere, base: str) -> list[str]:
    """Les adresses des fiches de la page, dans l'ordre, sans doublon."""
    vues = (lire_bloc(b, lien, base) for b in blocs)
    return list(dict.fromkeys(a for a in vues if isinstance(a, str) and a))


def repartir(champs: list[SpecChamp], blocs: list[Any], lien: Repere, fiches: list[Any]) -> DeuxNiveaux:
    """Cherche chaque champ dans les blocs de la liste et dans quelques fiches (`fiches` : leurs racines), puis le prend
    où le repère est le plus sûr."""
    voulus = [c for c in champs if c.nom != "lien"] + [LIEN]
    reperes_liste = reperer(blocs, voulus)
    reperes_liste["lien"] = lien
    reperes_fiche = reperer([corps_de(r) for r in fiches], voulus, fiche=True)
    ou: dict[str, str] = {}
    for champ in voulus:
        liste, fiche = reperes_liste[champ.nom], reperes_fiche[champ.nom]
        if isinstance(fiche, Repere) and (not isinstance(liste, Repere) or fiche.score >= liste.score):
            ou[champ.nom] = "fiche"
        elif isinstance(liste, Repere):
            ou[champ.nom] = "liste"
        else:
            ou[champ.nom] = ""
    return DeuxNiveaux(lien, reperes_liste, reperes_fiche, ou)


def lignes(deux: DeuxNiveaux, listes: list[tuple[Any, str]], fiches: list[tuple[Any, str]]) -> list[dict[str, Any]]:
    """Les lignes que la recette lirait : une par fiche `(racine, adresse)`, les champs pris dans la liste étant ceux du
    bloc dont le lien est l'adresse de la fiche. Le lien est toujours l'adresse de la fiche."""
    de_la_liste: dict[str, dict[str, Any]] = {}
    for racine, base in listes:
        for bloc in blocs_repetes(racine):
            adresse = lire_bloc(bloc, deux.lien, base)
            if isinstance(adresse, str):
                de_la_liste.setdefault(
                    adresse,
                    {n: lire_bloc(bloc, r, base) for n, r in deux.reperes_liste.items() if deux.ou[n] == "liste"},
                )
    resultat = []
    for racine, base in fiches:
        corps = corps_de(racine)
        ligne = dict(de_la_liste.get(base, {}))
        ligne.update({n: lire_bloc(corps, r, base) for n, r in deux.reperes_fiche.items() if deux.ou[n] == "fiche"})
        ligne["lien"] = base
        resultat.append(ligne)
    return resultat


def _en_motif(segment: str) -> str:
    return "".join(r"\d+" if m.isdigit() else re.escape(m) for m in re.split(r"(\d+)", segment))


def _segment(segments: set[str]) -> str:
    """Un segment qui change : `\\d+` s'il ne change que par ses chiffres, sinon n'importe quel nom sans « / »."""
    formes = {_en_motif(s) for s in segments}
    return formes.pop() if len(formes) == 1 else "[^/]+"


def motif_de_fiches(adresses: list[str]) -> str:
    """Le motif `url` d'un type de fiche : le chemin des adresses vues, chaque suite de chiffres devenue `\\d+` et
    chaque segment qui change d'une fiche à l'autre (un nom, une référence) `[^/]+`. Adresses de même forme (même
    nombre de segments, sans paramètres) : un seul motif ; sinon, une alternative exacte par forme."""
    decoupees = [urlsplit(a) for a in adresses]
    chemins = [d.path.split("/") for d in decoupees]
    if len({len(c) for c in chemins}) == 1 and not any(d.query for d in decoupees):
        return "^" + "/".join(_segment({c[rang] for c in chemins}) for rang in range(len(chemins[0]))) + "$"
    formes = list(dict.fromkeys(_en_motif(chemin_et_parametres(a)) for a in adresses))
    return f"^{formes[0]}$" if len(formes) == 1 else "^(?:" + "|".join(formes) + ")$"
