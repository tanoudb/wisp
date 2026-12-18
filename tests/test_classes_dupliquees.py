"""Une classe écrite deux fois dans `class` est une seule classe : le bloc n'est plus compté deux fois.

Mesuré le 18/12/2026 sur la page de billets de Viagogo (`…/U2-Billets/E-162353257`, page gardée, aucun réseau) :
chaque carte `a.ensemble_listingCard__root` porte `bway-jQrWBx` deux fois dans son `class` (29 jetons, 28
distincts) → `_candidats_de_blocs` (`par_classe`) rangeait la carte deux fois dans le groupe de même classe :
`blocs_repetes` rendait 20 blocs (10 distincts), l'essai M7 disait 20 enregistrements pour 10 cartes et le contrôle
de qualité comptait 11 doublons sur 20 (55 %) → BLOQUÉ. Après `_classes` sans doublon : 10 blocs, 10
enregistrements, `titre` 100 %, `prix` 100 %, `date` 0 %, `lieu` 0 % (50 %, comme avant) ; doublons 1 sur 10 (10 %,
deux billets de même section et de même prix, la clé des champs obligatoires) → BLOQUÉ aussi (hors de ce changement).
"""

from __future__ import annotations

from parsel import Selector

from wisp import fabrique
from wisp.qualite import SpecChamp
from wisp.reperage import Repere, _classes, blocs_pour_champs, blocs_repetes, lire_bloc, reperer

TITRE = SpecChamp("titre", "texte", True)
PRIX = SpecChamp("prix", "nombre", True)
CHAMPS = [TITRE, PRIX]


def _page(n: int = 6) -> str:
    cartes = "".join(
        f'<li class="bway-jQrWBx carte bway-jQrWBx"><h3>Billet {i}</h3><p class="prix">{90 + i} €</p></li>'
        for i in range(n)
    )
    return f"<html><body><ul>{cartes}</ul></body></html>"


def test_une_classe_ecrite_deux_fois_est_une_seule_classe() -> None:
    el = Selector(text='<p class="bway-jQrWBx carte bway-jQrWBx autre">x</p>').css("p")[0].root
    assert _classes(el) == ["bway-jQrWBx", "carte", "autre"]  # dans l'ordre, sans doublon


def test_les_blocs_repetes_ne_comptent_pas_deux_fois_une_carte() -> None:
    racine = Selector(text=_page()).root
    blocs = blocs_repetes(racine)
    assert len(blocs) == 6
    assert len({id(b) for b in blocs}) == 6  # le même élément n'est jamais deux fois dans le groupe


def test_blocs_pour_champs_rend_les_memes_blocs_distincts() -> None:
    racine = Selector(text=_page()).root
    blocs, _signature = blocs_pour_champs(racine, CHAMPS)
    assert len(blocs) == 6 and len({id(b) for b in blocs}) == 6
    reperes = reperer(blocs, CHAMPS)
    assert all(isinstance(reperes[c.nom], Repere) for c in CHAMPS)
    assert [lire_bloc(b, reperes["prix"], "https://x.fr/") for b in blocs] == [90.0, 91.0, 92.0, 93.0, 94.0, 95.0]


def test_le_selecteur_du_bloc_designe_les_cartes_et_pas_deux_fois_plus() -> None:
    racine = Selector(text=_page()).root
    blocs, _signature = blocs_pour_champs(racine, CHAMPS)
    selecteur = fabrique._selecteur_du_bloc(blocs)
    assert len(Selector(text=_page()).css(selecteur)) == 6
    assert "bway-jQrWBx.bway-jQrWBx" not in selecteur  # une classe n'est pas écrite deux fois dans le sélecteur


def test_sans_doublon_de_classe_les_blocs_sont_les_memes() -> None:
    """Une page aux classes uniques (le cas ordinaire) n'est pas changée par la règle."""
    sans = "".join(f'<li class="carte"><h3>Billet {i}</h3><p class="prix">{90 + i} €</p></li>' for i in range(6))
    racine = Selector(text=f"<html><body><ul>{sans}</ul></body></html>").root
    blocs = blocs_repetes(racine)
    assert len(blocs) == 6
    reperes = reperer(blocs, CHAMPS)
    assert all(isinstance(reperes[c.nom], Repere) for c in CHAMPS)
