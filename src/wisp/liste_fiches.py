"""M9, liste puis fiches : le repérage à deux niveaux, partagé par l'essai (`plan`) et la recette (`fabrique`).

Une page de liste porte des blocs répétés ; chaque bloc a un lien vers une fiche, et les adresses des fiches suivent le
même modèle. Quelques fiches sont lues pour l'échantillon. Chaque champ demandé est cherché **aux deux endroits** (le
même repérage, `reperage.reperer`) et pris là où la confiance est la plus haute ; à égalité, dans la fiche (la page
complète de l'enregistrement). **Les données structurées de la fiche (`fiches_structurees`) passent avant, champ par
champ** : un champ qu'elles donnent sur la plupart des fiches est lu par elles (`ou = « structure »`), le repérage ne
lit que les autres. Un champ que rien ne donne reste vide, la raison est dite : rien n'est deviné.

Le lien de la fiche est la clé qui rassemble les deux lectures d'un même enregistrement (`fusion` de la recette).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import urlsplit

from .fiches_structurees import Structure, chercher, lire, noms_du_site
from .qualite import SpecChamp
from .recettes import chemin_et_parametres
from .reperage import Repere, Vide, blocs_candidats, corps_de, lire_bloc, reperer

LIEN = SpecChamp("lien", "lien")
_ATTENDUS = (Repere, Vide)


@dataclass
class DeuxNiveaux:
    """Ce que le repérage a trouvé : où lire chaque champ (`ou`) et avec quel repère, dans la liste et dans la fiche."""

    lien: Repere  # comment lire, dans un bloc de la liste, l'adresse de sa fiche
    reperes_liste: dict[str, Repere | Vide]
    reperes_fiche: dict[str, Repere | Vide]
    ou: dict[str, str] = field(default_factory=dict)  # champ → « structure », « liste », « fiche » ou « » (non lu)
    structure: Structure | None = None  # les données structurées des fiches (schema.org), quand elles lisent un champ
    champs: dict[str, SpecChamp] = field(default_factory=dict)  # les champs demandés (pour typer ceux de la structure)

    def repere(self, nom: str) -> Repere | Vide:
        """Le repère retenu pour ce champ, marqué de l'endroit où il est lu ; `Vide` (la raison dite) quand il n'est
        lu nulle part."""
        endroit = self.ou.get(nom, "")
        if endroit in ("fiche", "structure"):
            return replace(self.reperes_fiche[nom], ou="fiche")  # type: ignore[type-var]
        if endroit == "liste":
            return replace(self.reperes_liste[nom], ou="liste")  # type: ignore[type-var]
        fiche = self.reperes_fiche[nom]
        return fiche if isinstance(fiche, Vide) else self.reperes_liste[nom]


def blocs_et_lien(racine: Any) -> tuple[list[Any], Repere | None]:
    """Les blocs répétés d'une page de liste et le repère du lien de chaque bloc vers sa fiche (`None` si la page
    n'a pas de bloc, ou si aucun lien n'est propre à chaque bloc). Le groupe de blocs qui porte le plus de contenu n'est
    pas toujours la liste : les meilleurs groupes sont essayés l'un après l'autre, et le premier où chaque bloc a son
    lien de fiche est la liste (sinon, les blocs du meilleur groupe sont rendus sans lien, pour dire pourquoi)."""
    groupes = blocs_candidats(racine)
    if not groupes:
        return [], None
    for blocs in groupes:
        repere = reperer(blocs, [LIEN])["lien"]
        if isinstance(repere, Repere) and not repere.adresse_page:
            return blocs, repere
    return groupes[0], None


def pourquoi_sans_lien(blocs: list[Any]) -> str:
    """Pourquoi `blocs_et_lien` n'a rendu aucun lien de fiche : pas de bloc répété, aucun lien propre à chaque bloc,
    ou un lien qui est l'adresse de la page elle-même. Une phrase pour le motif de rejet de M9."""
    if not blocs:
        return "aucune liste repérée dans la page de départ (aucun bloc répété)"
    repere = reperer(blocs, [LIEN])["lien"]
    if isinstance(repere, Repere):  # `adresse_page` : le lien repéré est celui de la page, pas celui d'une fiche
        return (
            f"aucun lien de fiche : dans les {len(blocs)} blocs répétés, le seul lien repéré est l'adresse de la page"
        )
    return f"aucun lien de fiche dans les {len(blocs)} blocs répétés ({repere.raison})"


def adresses_de_fiches(blocs: list[Any], lien: Repere, base: str) -> list[str]:
    """Les adresses des fiches de la page, dans l'ordre, sans doublon."""
    vues = (lire_bloc(b, lien, base) for b in blocs)
    return list(dict.fromkeys(a for a in vues if isinstance(a, str) and a))


def repartir(
    champs: list[SpecChamp],
    blocs: list[Any],
    lien: Repere,
    fiches: list[Any],
    *,
    htmls: list[str] | None = None,
    adresses: list[str] | None = None,
) -> DeuxNiveaux:
    """Cherche chaque champ dans les blocs de la liste et dans quelques fiches (`fiches` : leurs racines), puis le prend
    où le repère est le plus sûr. `htmls` : le texte de ces mêmes fiches (données structurées lues d'abord)."""
    voulus = [c for c in champs if c.nom != "lien"] + [LIEN]
    reperes_liste = reperer(blocs, voulus)
    reperes_liste["lien"] = lien
    noms = noms_du_site(adresses, htmls)
    reperes_fiche = reperer([corps_de(r) for r in fiches], voulus, fiche=True, noms_du_site=noms)
    structure = chercher(htmls, champs, adresses) if htmls else None
    ou: dict[str, str] = {}
    for champ in voulus:
        liste, fiche = reperes_liste[champ.nom], reperes_fiche[champ.nom]
        if structure is not None and champ.nom in structure.chemins:
            ou[champ.nom] = "structure"
        elif isinstance(fiche, Repere) and (not isinstance(liste, Repere) or fiche.score >= liste.score):
            ou[champ.nom] = "fiche"
        elif isinstance(liste, Repere):
            ou[champ.nom] = "liste"
        else:
            ou[champ.nom] = ""
    return DeuxNiveaux(lien, reperes_liste, reperes_fiche, ou, structure, {c.nom: c for c in champs})


def lignes(
    deux: DeuxNiveaux,
    listes: list[tuple[Any, str]],
    fiches: list[tuple[Any, str]],
    *,
    htmls: list[str] | None = None,
    typer: Callable[[Any, SpecChamp], Any] | None = None,
) -> list[dict[str, Any]]:
    """Les lignes que la recette lirait : une par fiche `(racine, adresse)`, les champs pris dans la liste étant ceux du
    bloc dont le lien est l'adresse de la fiche. Le lien est toujours l'adresse de la fiche. `htmls` : le texte des
    fiches (dans le même ordre), d'où se lisent les champs « structure », que `typer` met au type du champ."""
    de_la_liste: dict[str, dict[str, Any]] = {}
    for racine, base in listes:
        for bloc in blocs_et_lien(racine)[0]:
            adresse = lire_bloc(bloc, deux.lien, base)
            if isinstance(adresse, str):
                de_la_liste.setdefault(
                    adresse,
                    {n: lire_bloc(bloc, r, base) for n, r in deux.reperes_liste.items() if deux.ou[n] == "liste"},
                )
    resultat = []
    for rang, (racine, base) in enumerate(fiches):
        corps = corps_de(racine)
        ligne = dict(de_la_liste.get(base, {}))
        if deux.structure is not None and htmls is not None:
            for n, v in lire(htmls[rang], deux.structure).items():
                if deux.ou.get(n) == "structure":
                    ligne[n] = typer(v, deux.champs[n]) if typer is not None else v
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


def motif_de_fiches(adresses: list[str], *, par_forme: bool = False) -> str:
    """Le motif `url` d'un type de fiche : le chemin des adresses vues, chaque suite de chiffres devenue `\\d+` et
    chaque segment qui change d'une fiche à l'autre (un nom, une référence) `[^/]+`. Adresses de même forme (même
    nombre de segments, sans paramètres) : un seul motif ; sinon, une alternative exacte par forme.

    `par_forme` : seul le premier segment garde son nom ; chaque autre segment devient `\\d+` s'il n'est fait que de
    chiffres sur chaque fiche vue, sinon `[^/]+`. Pour des fiches dont la liste donne le lien : quelques fiches lues ne
    montrent pas toutes les rubriques d'une recherche (`/annonce/informatique/1`, puis `/annonce/accessoires/2` plus
    loin), et une fiche hors du motif arrête la passe (`hors_motif`)."""
    decoupees = [urlsplit(a) for a in adresses]
    chemins = [d.path.split("/") for d in decoupees]

    def forme(rang: int) -> str:
        vus = {c[rang] for c in chemins}
        if not par_forme or rang <= 1 or vus == {""}:
            return _segment(vus)
        return r"\d+" if all(v.isdigit() for v in vus) else "[^/]+"

    if len({len(c) for c in chemins}) == 1 and not any(d.query for d in decoupees):
        return "^" + "/".join(forme(rang) for rang in range(len(chemins[0]))) + "$"
    formes = list(dict.fromkeys(_en_motif(chemin_et_parametres(a)) for a in adresses))
    return f"^{formes[0]}$" if len(formes) == 1 else "^(?:" + "|".join(formes) + ")$"
