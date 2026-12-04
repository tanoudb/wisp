"""La fabrique écrit la suite d'une API paginée, après l'avoir vérifiée sur la page suivante (sans réseau)."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from wisp.demande import comprendre
from wisp.fabrique import fabriquer
from wisp.parcours import Reponse
from wisp.plan import Etape, Methode
from wisp.recettes import extraire

BASE = "https://api.exemple.com"  # un hôte qui n'est pas local : la recette d'essai demande alors une autorisation
TOUS = [{"id": i, "texte": f"Citation numéro {i}", "auteur": f"Auteur {i % 3}"} for i in range(1, 26)]


def serveur(forme: str, taille: int = 10):
    """Une API de 25 citations rendues par lots, avec la suite écrite à la façon de `forme`."""
    vues: list[str] = []

    def lire(adresse: str) -> Reponse:
        vues.append(adresse)
        morceaux = urlsplit(adresse)
        q = {k: v[0] for k, v in parse_qs(morceaux.query).items()}
        if forme == "page":
            numero = int(q.get("page", 1))
            lot = TOUS[(numero - 1) * taille : numero * taille]
            corps = {"page": numero, "has_next": numero * taille < len(TOUS), "citations": lot}
        elif forme == "decalage":
            debut = int(q.get("offset", 0))
            corps = {"total": len(TOUS), "citations": TOUS[debut : debut + taille]}
        elif forme == "curseur":
            debut = int(q.get("cursor", "0") or 0)
            fin = debut + taille
            corps = {"citations": TOUS[debut:fin], "nextCursor": str(fin) if fin < len(TOUS) else None}
        elif forme == "next":
            numero = int(q.get("page", 1))
            lot = TOUS[(numero - 1) * taille : numero * taille]
            corps = {"citations": lot, "next": f"/q?page={numero + 1}" if numero * taille < len(TOUS) else None}
        elif forme == "identique":  # une page sans changement : le paramètre n'est pas la pagination
            corps = {"page": 1, "has_next": True, "citations": TOUS[:taille]}
        else:  # aucune suite
            corps = {"citations": TOUS[:taille]}
        return Reponse(200, adresse, json.dumps(corps), 1.0, None, {"content-type": "application/json"})

    return lire, vues


DEPARTS = {
    "page": f"{BASE}/q?page=1",
    "decalage": f"{BASE}/q?offset=0&limit=10",
    "curseur": f"{BASE}/q",
    "next": f"{BASE}/q?page=1",
    "identique": f"{BASE}/q?page=1",
    "aucune": f"{BASE}/q",
}


def fabriquer_api(forme: str):
    lire, vues = serveur(forme)
    demande = comprendre("texte et auteur de chaque citation")
    etape = Etape(1, Methode.M1, "api", adresse=DEPARTS[forme], liste="citations[*]")
    fab = fabriquer(
        etape, demande.champs, adresse=DEPARTS[forme], nom="citations", collection=demande.collection,
        autorisation="test", lire=lire,
    )  # fmt: skip
    return fab, vues


@pytest.mark.parametrize("forme", ["page", "decalage", "curseur", "next"])
def test_la_recette_suit_la_suite_et_relit_plusieurs_pages(forme):
    fab, vues = fabriquer_api(forme)
    regles = fab.recette.pages["api"].suivre
    assert len(regles) == 1
    assert len(vues) >= 2  # la page suivante a été lue pour vérifier la règle
    assert "suite" in fab.texte or "json: next" in fab.texte
    assert not any("une seule page" in a for a in fab.avertissements)


@pytest.mark.parametrize("forme", ["page", "decalage", "curseur", "next"])
def test_la_recette_ecrite_lit_les_25_citations_de_bout_en_bout(forme):
    fab, _ = fabriquer_api(forme)
    lire, _ = serveur(forme)
    lignes: list[dict] = []
    adresse = DEPARTS[forme]
    for _ in range(10):
        reponse = lire(adresse)
        resultat = extraire(fab.recette, reponse.html, adresse, "api")
        assert resultat.conforme
        lignes += [e.donnees for e in resultat.enregistrements]
        if not resultat.liens:
            break
        adresse = resultat.liens[0].adresse
    assert [ligne["texte"] for ligne in lignes] == [c["texte"] for c in TOUS]


def test_une_suite_qui_rend_la_meme_page_n_est_pas_ecrite():
    fab, _ = fabriquer_api("identique")
    assert fab.recette.pages["api"].suivre == []
    assert any("suite" in a and "vérifi" in a for a in fab.avertissements)


def test_sans_signe_de_suite_la_limite_est_dite():
    fab, vues = fabriquer_api("aucune")
    assert fab.recette.pages["api"].suivre == []
    assert len(vues) == 1
    assert any("aucun signe de suite" in a for a in fab.avertissements)


def test_le_motif_d_adresse_accepte_les_pages_suivantes():
    fab, _ = fabriquer_api("curseur")
    assert fab.recette.pages["api"].url
    import re

    assert re.search(fab.recette.pages["api"].url, "/q?cursor=abc123XYZ")
