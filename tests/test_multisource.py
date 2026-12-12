"""Orchestration multi-source : ordre, budget, repli, et refus d'un plan mal écrit (`wisp.multisource`)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from wisp.multisource import (
    BilanSources,
    EssaiSource,
    PlanInvalide,
    ResultatSource,
    charger,
    decrire,
    executer,
    sources_retenues,
)
from wisp.sources import BudgetVolume


def _ecrire_plan(tmp_path: Path, sources: list[dict], **entete) -> Path:
    for source in sources:
        (tmp_path / f"{source['nom']}.yaml").write_text("recette: 1\n", encoding="utf-8")
    donnees = {"sources": sources, **entete}
    chemin = tmp_path / "sources.yaml"
    chemin.write_text(yaml.safe_dump(donnees, allow_unicode=True), encoding="utf-8")
    return chemin


def _source(nom: str, **champs) -> dict:
    base = {"nom": nom, "recette": f"{nom}.yaml", "hote": f"{nom}.test"}
    base.update(champs)
    return base


def _lancer(resultats: dict[str, ResultatSource]):
    appels: list[str] = []

    def lancer(source):
        appels.append(source.nom)
        return resultats.get(source.nom, ResultatSource(source.nom, 1, 1, None, "échec"))

    return lancer, appels


def test_l_ordre_est_moins_protege_puis_moins_cher(tmp_path):
    plan = charger(
        _ecrire_plan(
            tmp_path,
            [
                _source("fort", protection="forteresse", cout=1),
                _source("cher", protection="ouverte", cout=5),
                _source("pas-cher", protection="ouverte", cout=1),
            ],
        )
    )
    lancer, appels = _lancer({nom: ResultatSource(nom, 0, 1, "ok") for nom in ("fort", "cher", "pas-cher")})
    bilan = executer(plan, lancer)
    assert appels == ["pas-cher", "cher", "fort"]
    assert bilan.retenues == ("pas-cher", "cher", "fort")


def test_une_source_bloquee_passe_a_la_suivante_et_l_echec_est_dit(tmp_path):
    plan = charger(
        _ecrire_plan(
            tmp_path,
            [_source("a", protection="ouverte", cout=1), _source("b", protection="ouverte", cout=2)],
        )
    )
    lancer, appels = _lancer({"a": ResultatSource("a", 3, 1, None, "bloquée"), "b": ResultatSource("b", 0, 2, "ok")})
    bilan = executer(plan, lancer)
    assert appels == ["a", "b"]
    assert bilan.retenues == ("b",)
    assert bilan.essais[0] == EssaiSource("a", 3, "bloquée")
    assert bilan.arret == "termine"


def test_toutes_les_sources_sont_essayees_pour_recouper_ou_une_seule(tmp_path):
    plan = charger(
        _ecrire_plan(tmp_path, [_source("a", protection="ouverte"), _source("b", protection="ouverte", cout=2)])
    )
    resultats = {"a": ResultatSource("a", 0, 1, "ok"), "b": ResultatSource("b", 0, 1, "ok")}
    lancer, appels = _lancer(resultats)
    assert executer(plan, lancer).retenues == ("a", "b")
    assert appels == ["a", "b"]
    lancer, appels = _lancer(resultats)
    assert executer(plan, lancer, toutes=False).retenues == ("a",)
    assert appels == ["a"]


def test_une_source_a_son_seuil_est_laissee_sans_etre_appelee(tmp_path):
    plan = charger(
        _ecrire_plan(
            tmp_path,
            [
                _source("a", protection="ouverte", cout=1, plafond=1),
                _source("b", protection="ouverte", cout=2),
            ],
        )
    )
    budget = BudgetVolume({"a.test": 1}, 3600, 0.8)
    budget.enregistrer("a.test", 1)
    lancer, appels = _lancer({"b": ResultatSource("b", 0, 1, "ok")})
    bilan = executer(plan, lancer, budget=budget)
    assert appels == ["b"]
    assert bilan.retenues == ("b",)
    assert bilan.essais[0].raison == "à son seuil, laissée"
    assert bilan.restant == {"a.test": 0}


def test_toutes_les_sources_a_leur_seuil_donnent_budget(tmp_path):
    plan = charger(
        _ecrire_plan(
            tmp_path, [_source("a", protection="ouverte", plafond=1), _source("b", protection="ouverte", plafond=1)]
        )
    )
    budget = BudgetVolume({"a.test": 1, "b.test": 1}, 3600, 0.8)
    budget.enregistrer("a.test", 1)
    budget.enregistrer("b.test", 1)
    lancer, appels = _lancer({})
    bilan = executer(plan, lancer, budget=budget)
    assert bilan.arret == "budget" and bilan.retenues == () and appels == []


def test_toutes_les_sources_en_echec_donnent_echec(tmp_path):
    plan = charger(_ecrire_plan(tmp_path, [_source("a", protection="ouverte"), _source("b", protection="ouverte")]))
    lancer, _ = _lancer({})
    bilan = executer(plan, lancer)
    assert bilan.arret == "echec" and not bilan.reussi


def test_les_sources_sont_filtrees_par_les_champs_demandes(tmp_path):
    plan = charger(
        _ecrire_plan(
            tmp_path,
            [
                _source("titre-seulement", protection="ouverte", champs=["titre"]),
                _source("prix", protection="ouverte", champs=["prix"], cout=2),
            ],
            champs=["prix"],
        )
    )
    lancer, appels = _lancer({"prix": ResultatSource("prix", 0, 1, "ok")})
    bilan = executer(plan, lancer)
    assert appels == ["prix"]
    assert [s.nom for s in sources_retenues(plan, bilan)] == ["prix"]
    assert any("retenue" in ligne for ligne in decrire(bilan))


def test_aucune_source_ne_couvre_les_champs(tmp_path):
    plan = charger(
        _ecrire_plan(
            tmp_path,
            [
                _source("a", protection="ouverte", champs=["titre"]),
                _source("b", protection="ouverte", champs=["titre"]),
            ],
            champs=["prix"],
        )
    )
    lancer, appels = _lancer({})
    bilan = executer(plan, lancer)
    assert bilan == BilanSources(arret="aucune") and appels == []


@pytest.mark.parametrize(
    ("sources", "message"),
    [
        ([_source("a")], "au moins deux sources"),
        ([_source("a"), _source("a")], "donnée deux fois"),
        ([_source("a"), {"nom": "b", "recette": "b.yaml"}], "hote"),
        ([_source("a"), _source("b", protection="inconnue")], "protection"),
        ([_source("a"), _source("b", recette="absente.yaml")], "introuvable"),
        ([_source("a"), _source("b", champs="prix")], "champs"),
    ],
)
def test_un_plan_mal_ecrit_est_refuse(tmp_path, sources, message):
    chemin = _ecrire_plan(tmp_path, sources)
    with pytest.raises(PlanInvalide, match=message):
        charger(chemin)


def test_un_plan_lit_la_protection_en_toutes_lettres_et_en_entier(tmp_path):
    chemin = _ecrire_plan(
        tmp_path,
        [_source("a", protection="légère"), _source("b", protection=3, plafond=10)],
        cle="ref",
    )
    plan = charger(chemin)
    assert plan.cle == "ref"
    assert [s.protection.value for s in plan.sources] == [1, 3]
    assert plan.sources[1].plafond == 10
