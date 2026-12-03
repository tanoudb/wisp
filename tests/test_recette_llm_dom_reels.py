"""Défaut 9 (recette_llm) de l'étude réelle : trois fragilités sur de vrais DOM, reproduites avec des pages écrites à la
main et une réponse de faux modèle : préfixe de conteneur redondant dans les champs, identifiant dynamique dans
`requis`, motif d'adresse refusé par le contrôle anti-ReDoS."""

from __future__ import annotations

import json

import pytest
from faux_llm import FauxLLM
from test_recette_llm import HOTE, bonne_liste, champ

from wisp.recette_llm import ClientOpenAI, proposer
from wisp.recettes import extraire

URL = f"https://{HOTE}/annonces/vente"


def page(identifiant: str = "live-9f8a3c1d2b") -> str:
    cartes = "".join(
        f'<article class="min-w-0"><h2>Maison {i}</h2><span class="prix">{200_000 + i} €</span>'
        f'<a href="/annonces/vente/{i}">voir</a></article>'
        for i in range(1, 6)
    )
    return f'<html><body><section id="{identifiant}">{cartes}</section></body></html>'


def reponse(liste: dict) -> str:
    return json.dumps({"liste": liste}, ensure_ascii=False)


def essayer(reponse_modele: str, html: str):
    with FauxLLM([reponse_modele, reponse_modele]) as llm:
        return proposer(URL, html, client=ClientOpenAI(llm.point))


def liste(**plus):
    return bonne_liste(
        **{
            "motif_adresse": r"^/annonces/vente$",
            "requis": "article.min-w-0",
            "collection": "annonces",
            "cle": ["titre"],
            "bloc": "article.min-w-0",
            "lien_suivant": "",
            "champs": [champ("titre", "h2"), champ("prix", "span.prix", format="entier")],
            **plus,
        }
    )


def test_un_prefixe_de_conteneur_redondant_dans_un_champ_est_corrige():
    # le conteneur (`section#...`) enveloppe les blocs : relatif à un bloc, `section article h2` ne trouve rien
    modele = reponse(
        liste(
            champs=[
                champ("titre", "section article h2"),
                champ("prix", "body section article span.prix", format="entier"),
            ]
        )
    )
    brouillon = essayer(modele, page())
    champs = brouillon.recette.pages["liste"].enregistrements[0].champs
    assert set(champs) >= {"titre", "prix"}
    assert champs["titre"].css == "article h2" and champs["prix"].css == "article span.prix"
    assert any("préfixe" in a for a in brouillon.alertes)
    lus = extraire(brouillon.recette, page(), URL, "liste").enregistrements
    assert [e.donnees["titre"] for e in lus] == [f"Maison {i}" for i in range(1, 6)]


def test_un_vrai_critere_vide_n_est_jamais_transforme_en_selecteur_plus_large():
    # `.badge span` n'enveloppe aucun bloc : le champ est vide, il est retiré, jamais réécrit en `span` (faux)
    modele = reponse(liste(champs=[champ("titre", "h2"), champ("badge", ".badge span")]))
    brouillon = essayer(modele, page())
    champs = brouillon.recette.pages["liste"].enregistrements[0].champs
    assert "badge" not in champs and "titre" in champs
    assert not any("préfixe" in a for a in brouillon.alertes)


def test_un_champ_bien_ecrit_n_est_pas_touche():
    brouillon = essayer(reponse(liste()), page())
    champs = brouillon.recette.pages["liste"].enregistrements[0].champs
    assert champs["titre"].css == "h2" and not any("préfixe" in a for a in brouillon.alertes)


@pytest.mark.parametrize("requis", ["section#live-9f8a3c1d2b", "#live-9f8a3c1d2b article", "section#cart-40213"])
def test_un_identifiant_dynamique_dans_requis_n_est_pas_garde(requis):
    brouillon = essayer(reponse(liste(requis=requis)), page("live-9f8a3c1d2b") + '<i id="cart-40213"></i>')
    cible = brouillon.recette.pages["liste"].requis
    assert cible is None or ("live-9f8a3c1d2b" not in cible and "40213" not in cible)
    assert any("identifiant" in a for a in brouillon.alertes)


def test_un_identifiant_stable_dans_requis_reste():
    brouillon = essayer(reponse(liste(requis="section#resultats")), page("resultats"))
    assert brouillon.recette.pages["liste"].requis == "section#resultats"


def test_un_motif_d_adresse_refuse_par_l_anti_redos_est_remplace_par_le_chemin_de_l_echantillon():
    modele = reponse(liste(motif_adresse=r"^/annonces/vente(?:/[^/]+)*\??page=\d*$"))
    brouillon = essayer(modele, page())
    motif = brouillon.recette.pages["liste"].url
    assert motif != r"^/annonces/vente(?:/[^/]+)*\??page=\d*$"
    assert __import__("re").search(motif, "/annonces/vente") and __import__("re").search(
        motif, "/annonces/vente?page=2"
    )
    assert any("motif_adresse" in a and "anti-ReDoS" in a for a in brouillon.alertes)
