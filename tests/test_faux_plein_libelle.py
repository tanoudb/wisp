"""Tour 5, partie 1 (4) : le faux plein du libellé « Villes à proximité » ne s'affiche ni ne s'écrit plus.

Origine : l'essai réel iad du 07/12/2026 (16 h) : la recette et le journal montraient encore
`p…:contains("Villes à proximité") + ol` comme repérage de la ville, alors que la donnée structurée passait d'abord.
Le garde-fou « liste de liens » ne regardait pas les valeurs trouvées par un libellé. Pages : extraits inventés.
"""

from __future__ import annotations

import json

from parsel import Selector

from wisp.liste_fiches import blocs_et_lien, repartir
from wisp.plan import lire_champs
from wisp.reperage import Repere, Vide, corps_de, reperer

PROCHES = "".join(
    f'<li><a href="/annonces/{v}-69000/vente/maison">Maison à vendre {v} (69000)</a></li>'
    for v in ("ancy", "bessenay", "chevinay", "arbresle")
)


def _fiche(i: int, *, structuree: bool) -> str:
    bien = {"@type": "SingleFamilyResidence", "name": f"Maison {i}", "address": {"addressLocality": f"Ville{i}"}}
    script = f'<script type="application/ld+json">{json.dumps(bien)}</script>' if structuree else ""
    return (
        f"<html><head><title>Maison {i}</title>{script}</head><body><main><h1>Maison {i}</h1>"
        f"<p class='prix'>{200000 + i} €</p></main>"
        f"<div><p class='titre-bloc'>Villes à proximité</p><ol>{PROCHES}</ol></div></body></html>"
    )


def _racine(html: str):
    return Selector(text=html).root


def test_le_libelle_villes_a_proximite_n_est_jamais_la_ville():
    htmls = [_fiche(i, structuree=False) for i in range(3)]
    repere = reperer([corps_de(_racine(h)) for h in htmls], lire_champs("ville"), fiche=True)["ville"]
    assert isinstance(repere, Vide), repere
    assert "liste de liens" in repere.raison


def test_une_fiche_sans_donnees_structurees_ne_recoit_jamais_le_texte_des_villes_proches():
    cartes = "".join(
        f'<article class="carte"><a href="/annonce/{i}"><h2>Maison {i}</h2></a></article>' for i in range(3)
    )
    blocs, lien = blocs_et_lien(_racine(f"<html><body><main>{cartes}</main></body></html>"))
    htmls = [_fiche(i, structuree=False) for i in range(3)]
    deux = repartir(lire_champs("prix, ville, lien"), blocs, lien, [_racine(h) for h in htmls], htmls=htmls)
    assert deux.structure is None
    assert deux.ou["ville"] == ""  # ni structure, ni fiche, ni liste : vide, jamais « Maison à vendre … »
    assert isinstance(deux.reperes_fiche["ville"], Vide)


def test_un_libelle_a_valeur_unique_reste_une_valeur():
    def fiche(ville: str) -> str:
        return (
            "<html><body><main><h1>Maison</h1><dl><dt>Ville</dt>"
            f"<dd><a href='/v/{ville.lower()}'>{ville}</a></dd></dl></main></body></html>"
        )

    repere = reperer([corps_de(_racine(fiche(v))) for v in ("Lyon", "Nice", "Metz")], lire_champs("ville"), fiche=True)[
        "ville"
    ]
    assert isinstance(repere, Repere), repere
