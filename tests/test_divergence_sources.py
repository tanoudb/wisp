"""Divergence entre sources, branchée dans la boucle (`boucle._divergence_entre_sources`, P5). Sans navigateur."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from test_multisource_branche import A, B, acces, etape

from wisp.boucle import Options, _cle_d_appariement, _divergence_entre_sources
from wisp.demande import Demande
from wisp.plan import Essai, Methode, essayer
from wisp.qualite import SpecChamp

CHAMPS = [SpecChamp("id"), SpecChamp("titre"), SpecChamp("prix", "nombre")]
DEMANDE = Demande("x", CHAMPS)
MULTI = Options(sortie=Path("."), multi_source=True)
SIMPLE = Options(sortie=Path("."))


def _essai(prix_b: int | None = None) -> Essai:
    """Deux sources de 10 annonces ; si `prix_b`, la seconde donne ce prix à la première annonce."""
    a = [{"id": f"r{i}", "titre": f"t{i}", "prix": i + 1} for i in range(10)]
    b = [dict(ligne) for ligne in a]
    if prix_b is not None:
        b[0]["prix"] = prix_b
    faux, _ = acces({A: a, B: b})
    return essayer([etape(1, Methode.M1, A), etape(2, Methode.M2, B)], CHAMPS, faux, multi_source=True)


def test_deux_sources_d_accord_aucune_divergence(capsys):
    assert _divergence_entre_sources(_essai(), DEMANDE, MULTI) is None
    assert "Divergence" not in capsys.readouterr().out


def test_deux_sources_qui_divergent_signalent_et_gardent_la_valeur_commune(capsys):
    essai = _essai(prix_b=999)
    detail: dict[str, Any] | None = _divergence_entre_sources(essai, DEMANDE, MULTI)
    assert detail is not None and detail["entites"] == 1 and detail["champs"] == 1
    assert detail["detail"] == {"r0": ["prix"]}
    assert "Divergence entre sources : 1 entité(s), 1 champ(s) divergent(s)" in capsys.readouterr().out
    ligne = next(r for r in essai.convergentes("id") if r["id"] == "r0")
    assert ligne["titre"] == "t0" and "prix" not in ligne  # la valeur commune reste, la contestée est écartée


def test_sans_multi_source_rien_ne_change(capsys):
    assert _divergence_entre_sources(_essai(prix_b=999), DEMANDE, SIMPLE) is None
    assert capsys.readouterr().out == ""


def test_cle_d_appariement():
    assert _cle_d_appariement(DEMANDE) == "id"
    assert _cle_d_appariement(Demande("x", [SpecChamp("lien", "lien"), SpecChamp("id")])) == "lien"
    assert _cle_d_appariement(Demande("x", [SpecChamp("titre")])) is None
