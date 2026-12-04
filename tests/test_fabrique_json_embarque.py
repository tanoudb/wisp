"""M4 : la fabrique suit le lien « page suivante » d'une page dont les données sont dans un bloc JSON (sans réseau)."""

from __future__ import annotations

import json

from wisp.demande import comprendre
from wisp.fabrique import fabriquer
from wisp.parcours import Reponse
from wisp.plan import Etape, Methode
from wisp.recettes import extraire

BASE = "https://citations.exemple.com"
TOUS = [{"text": f"Citation numéro {i}", "author": f"Auteur {i % 3}"} for i in range(1, 26)]


def adresse_de(numero: int) -> str:
    return f"{BASE}/js/" if numero == 1 else f"{BASE}/js/page/{numero}/"


def lire(adresse: str, *, avec_suivant: bool = True) -> Reponse:
    numero = 1 if adresse.endswith("/js/") else int(adresse.rstrip("/").rsplit("/", 1)[1])
    lot = TOUS[(numero - 1) * 10 : numero * 10]
    suivant = f'<li class="next"><a href="{adresse_de(numero + 1)}">Suivant</a></li>' if numero * 10 < len(TOUS) else ""
    html = (
        f"<html><head><title>Citations</title></head><body><script>var data = {json.dumps(lot)};</script>"
        f"<nav><ul class='pager'>{suivant if avec_suivant else ''}</ul></nav></body></html>"
    )
    return Reponse(200, adresse, html, 1.0, None, {"content-type": "text/html"})


def fabriquer_m4(**options):
    demande = comprendre("texte et auteur de chaque citation")
    etape = Etape(1, Methode.M4, "json embarqué", adresse=adresse_de(1), bloc="variable:data")
    return fabriquer(
        etape, demande.champs, adresse=adresse_de(1), nom="citations", collection=demande.collection,
        autorisation="test", lire=lambda a: lire(a, **options),
    )  # fmt: skip


def test_la_recette_suit_la_page_suivante_et_lit_les_25_citations():
    fab = fabriquer_m4()
    page = fab.recette.pages["liste"]
    assert len(page.suivre) == 1
    lignes: list[dict] = []
    adresse = adresse_de(1)
    for _ in range(10):
        resultat = extraire(fab.recette, lire(adresse).html, adresse, "liste")
        assert resultat.conforme
        lignes += [e.donnees for e in resultat.enregistrements]
        if not resultat.liens:
            break
        adresse = resultat.liens[0].adresse
    assert [ligne["texte"] for ligne in lignes] == [c["text"] for c in TOUS]


def test_sans_lien_de_page_suivante_une_seule_page_est_lue():
    fab = fabriquer_m4(avec_suivant=False)
    assert fab.recette.pages["liste"].suivre == []
