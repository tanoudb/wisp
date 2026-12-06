"""Faux site Next.js dont la recherche ne porte pas la description (`body` vide) : `wisp "<demande>" <adresse locale>`
garde M4 pour la liste, lit quelques fiches à l'essai, y trouve la description dans le bloc de chaque fiche
(`props.pageProps.ad`, pas les leurres) et écrit une recette à deux types (liste puis fiche, `fusion: true`). La récolte
rend les 13 annonces des 3 pages, la description de chacune lue dans sa fiche, chaque fiche lue une fois environ.
Le résultat chiffré s'affiche : `uv run python -m pytest tests/test_nextdata_fiches_banc.py -q -s`."""

from __future__ import annotations

import json
import re
import socket
from collections import Counter

import pytest
import yaml
from banc_nextdata import (
    DEMANDE,
    PAGES,
    TOTAL,
    ServeurMarchand,
    mesurer,
    nextdata_adresses,
    nextdata_centimes,
    nextdata_fiches,
    nextdata_rubriques,
)

from wisp import cli

COMPLETUDE_MIN, EXACTITUDE_MIN, RAPPEL_MIN = 0.90, 0.95, 0.95
DESCRIPTION_MIN = 0.90


@pytest.fixture(autouse=True)
def seulement_la_machine():
    connecter = socket.socket.connect

    def local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = local
    yield
    socket.socket.connect = connecter


def _lancer(fabrique_de_site, sortie):
    with ServeurMarchand(fabrique_de_site) as serveur:
        site = serveur.site
        code = cli.main([DEMANDE, f"{serveur.racine}{site.depart}", "--sortie", str(sortie)])
        fichiers = sorted(sortie.glob("passe-*/*.jsonl"))
        annonces = [f for f in fichiers if f.name == "annonces.jsonl"]
        lignes = (
            [json.loads(x) for x in annonces[-1].read_text(encoding="utf-8").splitlines() if x.strip()]
            if annonces
            else []
        )
        recette = sortie / "recette.yaml"
        return {
            "code": code,
            "lignes": lignes,
            "verite": site.verite(),
            "essai": json.loads((sortie / "essai.json").read_text(encoding="utf-8")),
            "recette": yaml.safe_load(recette.read_text(encoding="utf-8")) if recette.exists() else None,
            "requetes": list(site.requetes),
            "mesure": mesurer(lignes, site.verite(), site.champs),
            "sortie": sortie,
        }


@pytest.fixture(scope="module")
def resultat(tmp_path_factory):
    return _lancer(nextdata_fiches, tmp_path_factory.mktemp("nextdata_fiches"))


@pytest.fixture(scope="module")
def rubriques(tmp_path_factory):
    return _lancer(nextdata_rubriques, tmp_path_factory.mktemp("nextdata_rubriques"))


def _description(resultat) -> float:
    par_lien = {ligne.get("lien"): ligne for ligne in resultat["lignes"]}
    justes = sum(
        1 for a in resultat["verite"] if (par_lien.get(a["lien"]) or {}).get("description") == a["description"]
    )
    return justes / len(resultat["verite"])


def test_la_demande_seule_lit_la_description_dans_chaque_fiche(resultat, capsys):
    m = resultat["mesure"]
    with capsys.disabled():
        print("\nBANC NEXT.JS, DESCRIPTION DANS LA FICHE (faux site de petites annonces)")
        print(
            f"  méthode {resultat['essai'].get('methode')}, {len(resultat['lignes'])} lignes sur {TOTAL}, "
            f"complétude {m['completude']:.1%}, exactitude {m['exactitude']:.1%}, rappel {m['rappel']:.1%}, "
            f"description juste {_description(resultat):.1%}"
        )
    assert resultat["code"] == 0, resultat["essai"]
    assert resultat["essai"].get("methode") == "M4", resultat["essai"]
    assert len(resultat["lignes"]) == TOTAL  # ni doublon ni ligne en trop : la liste et la fiche se rassemblent
    assert m["completude"] >= COMPLETUDE_MIN, m
    assert m["exactitude"] >= EXACTITUDE_MIN, m
    assert m["rappel"] >= RAPPEL_MIN, m
    assert _description(resultat) >= DESCRIPTION_MIN


def test_l_essai_dit_que_la_description_vient_de_la_fiche(resultat):
    m4 = next(r for r in resultat["essai"]["essai"]["methodes"] if r["methode"] == "M4")
    assert m4["statut"] == "retenue", m4
    assert m4["de_la_fiche"] == ["description"], m4
    assert "fiche" in m4["motif"], m4
    assert m4["par_champ"]["description"] == 1.0, m4


def test_la_recette_a_deux_types_et_la_fiche_complete_la_liste(resultat):
    recette = resultat["recette"]
    assert recette is not None
    liste, fiche = recette["pages"]["liste"], recette["pages"]["fiche"]
    (enr_liste,) = liste["enregistrements"]
    (enr_fiche,) = fiche["enregistrements"]
    assert enr_liste["cle"] == ["lien"] and enr_fiche["cle"] == ["lien"]
    assert enr_liste["fusion"] is True and enr_fiche["fusion"] is True
    assert "description" not in enr_liste["champs"]  # chaque champ est lu à un seul endroit
    assert enr_fiche["json"] == {"bloc": "next_data", "elements": "props.pageProps.ad"}
    assert enr_fiche["champs"]["description"]["json"] == "body"
    assert enr_fiche["champs"]["lien"] == {"json": "url", "lien": True}  # la clé que la fiche redit, pas son adresse
    regles = {r["vers"]: r for r in liste["suivre"]}
    assert regles["fiche"] == {
        "json": "props.pageProps.searchData.ads[*].url",
        "bloc": "next_data",
        "vers": "fiche",
        "hors_motif": True,  # l'adresse que la liste donne elle-même est lue même hors du motif
    }
    assert "suite" in regles["liste"]  # la pagination de la liste est gardée


def test_chaque_fiche_est_lue_environ_une_fois_et_aucun_leurre(resultat):
    fiches = Counter(q.split("?")[0] for q in resultat["requetes"] if q.startswith("/annonce/"))
    attendues = {re.sub(r"^https?://[^/]+", "", a["lien"]) for a in resultat["verite"]}
    assert set(fiches) == attendues, fiches
    assert max(fiches.values()) <= 2, fiches
    pages = {q for q in resultat["requetes"] if q.startswith("/recherche")}
    assert any("page=3" in q for q in pages), pages
    assert len(pages) >= PAGES, pages
    assert not any("page=4" in q for q in resultat["requetes"]), "la suite doit s'arrêter à max_pages"


def test_les_signatures_de_la_recette_sont_ecrites(resultat):
    assert (resultat["sortie"] / "signatures.json").exists(), sorted(p.name for p in resultat["sortie"].iterdir())


def test_une_annonce_d_une_autre_rubrique_n_arrete_pas_la_recolte(rubriques):
    """Ni l'essai ni la fabrique ne voient la rubrique « accessoires » (page 3) : la passe la lit quand même, avec la
    description de sa fiche, au lieu de s'arrêter sur `hors_motif`."""
    assert rubriques["code"] == 0, rubriques["essai"]
    assert len(rubriques["lignes"]) == TOTAL
    (ailleurs,) = [a for a in rubriques["verite"] if a.get("rubrique") == "accessoires"]
    (ligne,) = [x for x in rubriques["lignes"] if x.get("lien") == ailleurs["lien"]]
    assert ligne["description"] == ailleurs["description"]
    assert _description(rubriques) >= DESCRIPTION_MIN
    lues_a_l_essai = [q for q in rubriques["requetes"] if "/accessoires/" in q]
    assert len(lues_a_l_essai) <= 2, rubriques["requetes"]  # lue par la récolte seule (une relecture au plus)


@pytest.fixture(scope="module")
def adresses(tmp_path_factory):
    return _lancer(nextdata_adresses, tmp_path_factory.mktemp("nextdata_adresses"))


def test_des_adresses_de_profondeurs_et_de_formes_differentes_sont_lues_sans_arreter_la_passe(adresses):
    """Les trois dernières annonces (page 3) ont `/annonce/informatique/ordinateurs/<id>`, `/annonce/<id>?origine=…`
    et `/vente/mini-pc/<id>` : aucune n'est dans le motif tiré de l'essai, la liste les donne, elles sont lues."""
    assert adresses["code"] == 0, adresses["essai"]
    assert len(adresses["lignes"]) == TOTAL
    assert _description(adresses) >= DESCRIPTION_MIN
    m = adresses["mesure"]
    assert m["rappel"] >= RAPPEL_MIN and m["exactitude"] >= EXACTITUDE_MIN, m


def test_les_adresses_lues_hors_du_motif_sont_comptees_au_rapport(adresses):
    resume = json.loads(sorted(adresses["sortie"].glob("passe-*/resume.json"))[-1].read_text(encoding="utf-8"))
    alertes = resume["alertes_lecture"]
    hors = [g for g in alertes["groupes"] if "hors du motif" in g["message"]]
    assert hors and sum(g["nb"] for g in hors) >= 2, alertes
    assert "lue, la liste la donne" in hors[0]["message"]


@pytest.fixture(scope="module")
def centimes(tmp_path_factory):
    return _lancer(nextdata_centimes, tmp_path_factory.mktemp("nextdata_centimes"))


def test_le_prix_exact_vient_du_champ_en_centimes_quand_le_meme_objet_le_porte(centimes):
    """`price` est arrondi au-dessus (287 pour 286,46) : le prix vient de `price_cents` divisé par 100."""
    assert centimes["code"] == 0, centimes["essai"]
    par_lien = {ligne.get("lien"): ligne for ligne in centimes["lignes"]}
    faux = [
        (a["lien"], a["prix"], (par_lien.get(a["lien"]) or {}).get("prix"))
        for a in centimes["verite"]
        if (par_lien.get(a["lien"]) or {}).get("prix") != a["prix"]
    ]
    assert not faux, faux
    assert any(a["prix"] != int(a["prix"]) for a in centimes["verite"])  # le site a bien des prix à virgule
    recette = centimes["recette"]["pages"]["liste"]["enregistrements"][0]["champs"]["prix"]
    assert recette["json"] == "price_cents" and recette["diviseur"] == 100, recette
