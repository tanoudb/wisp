"""Le budget de volume par hôte dans `parcours` (`Options.budget`, `parcours/pages.py`, `parcours/boucle.py`).

Chaque page demandée est comptée dans le budget (`BudgetVolume.enregistrer`), `sources.choisir_source` décide
avant la page suivante, et la source à son seuil arrête la passe (`statut` « budget », `choisir_source` nomme la
suite) au lieu d'insister. Sans budget (défaut) : rien ne change. Faux site local, aucun réseau.
"""

from __future__ import annotations

import random

import pytest
from site_factice import SiteFactice

from wisp.parcours import Options, Parcours, RefusParcours
from wisp.rapide import MoteurRapide
from wisp.recettes import lire_texte
from wisp.sources import BudgetVolume, Protection, SourceCandidate

HOTE = "b.localhost"


def recette(hote: str, port: int, nom: str = "essai") -> str:
    return f"""recette: 1
nom: {nom}
hotes: [{hote}]
depart: [{{url: 'http://{hote}:{port}/annonces?page=1', type: liste}}]
rythme: libre
pages:
  liste:
    url: '^/annonces\\?page=\\d+$'
    requis: ".fiche"
    suivre:
      - {{liens: "a.fiche", vers: fiche}}
      - {{liens: "a.suivante", vers: liste}}
  fiche:
    url: '^/annonces/REF-\\d+$'
    requis: ".annonce"
    enregistrements:
      - collection: annonces
        cle: reference
        champs:
          reference: ".ref"
          titre: ".titre"
          ville: ".ville"
          prix: {{css: ".prix", format: entier}}
"""


def candidat(nom: str, hote: str, protection: Protection = Protection.OUVERTE, cout: float = 1.0) -> SourceCandidate:
    return SourceCandidate(nom, hote, protection, cout)


def budget(plafond: int | None, marge: float = 0.8, hote: str = HOTE) -> BudgetVolume:
    return BudgetVolume({hote: plafond} if plafond is not None else {}, 3600, marge)


def parcourir(tmp_path, site: SiteFactice, hote: str, options: Options):
    texte = recette(hote, site.port)
    parcours = Parcours(
        lire_texte(texte), texte, "essai.yaml", MoteurRapide(("127.0.0.1", hote), ("127.0.0.1", hote)),
        tmp_path, options, ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(1),
    )  # fmt: skip
    return parcours.lancer()


def pages_annonces(site: SiteFactice) -> int:
    return sum(1 for chemin in site.requetes if chemin.startswith("/annonces"))


# --- Sans budget : rien ne change ---------------------------------------------------------------


def test_sans_budget_la_passe_lit_tout_comme_avant(tmp_path) -> None:
    with SiteFactice(annonces=8, par_page=4) as site:
        bilan = parcourir(tmp_path, site, HOTE, Options())
        assert bilan.code == 0 and bilan.statut == "terminee"
        assert pages_annonces(site) == 10  # 2 listes + 8 fiches
        assert bilan.resume["enregistrements"] == {"annonces": 8}


def test_un_budget_sans_ordre_des_sources_est_refuse_avant_toute_page(tmp_path) -> None:
    with SiteFactice(annonces=8, par_page=4) as site:
        with pytest.raises(RefusParcours, match="l'ordre des sources"):
            parcourir(tmp_path, site, HOTE, Options(budget=budget(50)))
        assert pages_annonces(site) == 0


# --- Chaque page demandée est comptée ----------------------------------------------------------


def test_chaque_page_demandee_est_comptee_dans_le_budget(tmp_path) -> None:
    with SiteFactice(annonces=8, par_page=4) as site:
        compteur = budget(50)
        bilan = parcourir(
            tmp_path, site, HOTE,
            Options(budget=compteur, sources_ordre=(candidat("b", HOTE),), source_courante="b"),
        )  # fmt: skip
        assert bilan.statut == "terminee" and bilan.resume["enregistrements"] == {"annonces": 8}
        assert pages_annonces(site) == 10
        assert compteur.restant(HOTE) == 40  # 10 pages demandées : le budget les a comptées une à une


# --- La source à son seuil : la passe s'arrête au lieu d'insister -----------------------------


def test_la_source_a_son_seuil_arrete_la_passe_au_lieu_d_insister(tmp_path) -> None:
    # Plafond 3, marge 0,8 : 2 pages permises (2 + 1 > 2,4) ; la 3e page n'est pas demandée.
    with SiteFactice(annonces=8, par_page=4) as site:
        compteur = budget(3)
        bilan = parcourir(
            tmp_path, site, HOTE,
            Options(budget=compteur, sources_ordre=(candidat("b", HOTE),), source_courante="b"),
        )  # fmt: skip
        assert bilan.code == 0 and bilan.statut == "budget"
        assert pages_annonces(site) == 2  # la liste puis la première fiche, puis la passe s'arrête
        assert bilan.resume["pages"]["faites"] == 2
        assert bilan.resume["enregistrements"] == {"annonces": 1}
        assert bilan.arret is not None and bilan.arret["signe"] == "budget"
        assert bilan.arret["bascule"] is True and bilan.arret["source"] is None
        assert "toutes les sources sont à leur seuil" in bilan.arret["detail"]
        assert compteur.restant(HOTE) == 1  # 2 pages comptées sur 3 : la 3e n'a pas été demandée


def test_la_bascule_nomme_la_source_suivante(tmp_path) -> None:
    with SiteFactice(annonces=8, par_page=4) as site:
        ordre = (candidat("b", HOTE, Protection.OUVERTE, 1.0), candidat("c", "c.localhost", Protection.MODEREE, 2.0))
        bilan = parcourir(
            tmp_path, site, HOTE,
            Options(budget=budget(3), sources_ordre=ordre, source_courante="b"),
        )  # fmt: skip
        assert bilan.statut == "budget"
        assert bilan.arret is not None
        assert bilan.arret["bascule"] is True and bilan.arret["source"] == "c"
        assert "c : bascule" in bilan.arret["detail"] and "b à leur seuil" in bilan.arret["detail"]


def test_la_source_courante_continue_meme_si_une_source_d_avant_a_du_budget(tmp_path) -> None:
    """L'ordre est celui des sources depuis la source de la passe : une source d'avant (déjà essayée) n'y est pas."""
    with SiteFactice(annonces=8, par_page=4) as site:
        compteur = budget(50)
        bilan = parcourir(
            tmp_path, site, HOTE,
            Options(budget=compteur, sources_ordre=(candidat("b", HOTE),), source_courante="b"),
        )  # fmt: skip
        assert bilan.statut == "terminee" and pages_annonces(site) == 10
        assert compteur.restant(HOTE) == 40


def test_sans_plafond_pour_cet_hote_le_budget_ne_limite_rien(tmp_path) -> None:
    with SiteFactice(annonces=8, par_page=4) as site:
        compteur = BudgetVolume({"autre.localhost": 3}, 3600, 0.8)
        bilan = parcourir(
            tmp_path, site, HOTE,
            Options(budget=compteur, sources_ordre=(candidat("b", HOTE),), source_courante="b"),
        )  # fmt: skip
        assert bilan.statut == "terminee" and pages_annonces(site) == 10
        assert compteur.restant(HOTE) is None
