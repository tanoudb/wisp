"""Viagogo (18/12/2026, carte t_8696534d) : le sélecteur d'un bloc et la signature de `blocs_comme` peuvent-ils
laisser tomber les jetons de classe hachés (`bway-epUWUS`) ?

Critère écrit avant la mesure : un jeton de classe est **haché** quand il porte le préfixe d'un générateur CSS-in-JS
(`bway-`, `sc-`), ou la forme `préfixe-suffixe` à suffixe court à majuscules mêlées (`bway-epUWUS`, `bway-bedJrB`) ;
jamais la partie parlante (`performerEventGridListItem__listItem`, `ensemble_eventGridListItemContent__contentPart`,
`group`) ni une classe à tirets en minuscules (`responsive-carousel-next`).

Mesuré hors ligne sur les pages gardées de Viagogo (structure inventée ici, aucun réseau) :
- page d'événements (9 cartes) : `li.bway-epUWUS.performerEventGridListItem__listItem` →
  `li.performerEventGridListItem__listItem` (9 blocs, 9 désignés, `titre` et `date` lus, complétude 50 %) ; la
  signature `('li', 'performerEventGridListItem__listItem')` retrouve les 9 cartes sur la page rehachée (avant :
  0) ;
- page d'accueil (40 cartes) : la partie parlante commune est `group` — `div.group` désigne 50 blocs (40 cartes +
  10 cartes « Suivi ») : les jetons hachés restent, la signature aussi (`div.bway-… .group`), rien ne change.
"""

from __future__ import annotations

import pytest
import yaml
from parsel import Selector

from wisp import reparation as rep
from wisp.fabrique import _blocs_du_selecteur, _selecteur_du_bloc
from wisp.parcours import Reponse
from wisp.plan import lire_champs
from wisp.recettes import extraire, lire_texte
from wisp.reperage import (
    Repere,
    blocs_comme,
    blocs_pour_champs,
    blocs_repetes,
    classes_parlantes,
    est_un_jeton_hache,
    reperer,
)

CHAMPS = lire_champs("titre,date")
URL = "https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets"


def page_evenement(hache: str = "bway-epUWUS", nav: int = 22, cartes: int = 9, artistes: int = 6) -> str:
    """La forme de la page d'événements de Viagogo : 22 liens de navigation (sans titre ni date), 9 cartes `li`
    (classe hachée + `performerEventGridListItem__listItem`, un `h3` et un `time @datetime`) et 6 vignettes
    d'artiste."""
    liens = "".join(
        f'<a class="bway-bedJrB bway-llolYE" href="/x/{i}"><span>Lien {i}</span><span>a</span><span>b</span>'
        f"<span>c</span><span>d</span><span>e</span></a>"
        for i in range(nav)
    )
    cartes_html = "".join(
        f'<li class="{hache} performerEventGridListItem__listItem">'
        f'<a class="ensemble_eventGridListItem__container" href="/e/{i}">'
        f'<time datetime="2027-05-0{i + 1}T19:30:00+02:00">mai {i + 1}</time>'
        f'<h3 class="ensemble_eventGridListItemTitle__title bway-cmTHvt">U2</h3>'
        f'<div class="ensemble_eventGridListItemSubtitle__subtitle">19:30 · Salle {i}</div></a></li>'
        for i in range(cartes)
    )
    vignettes = "".join(
        f'<a class="bway-jTBMCa performerGridEntry__container" href="/a/{i}"><h3>Artiste {i}</h3></a>'
        for i in range(artistes)
    )
    return (
        f"<html><body><header>{liens}</header>"
        f'<ul class="grille">{cartes_html}</ul><aside>{vignettes}</aside></body></html>'
    )


def page_accueil(hache: str = "bway-jTBMCa", suivi: str = "bway-kqkIZP") -> str:
    """La forme de la page d'accueil : 8 cartes à `h3` + date qui partagent `bway-h1 bway-h2 group`, et 3 cartes
    « Suivi » (avant elles dans la page) qui portent `group` mais pas `h3` : `div.group` désigne 11 blocs, pas 8."""
    nav = "".join(
        f'<a class="bway-bedJrB bway-llolYE" href="/x/{i}"><span>Menu {i}</span><span>a</span><span>b</span>'
        f"<span>c</span><span>d</span><span>e</span></a>"
        for i in range(20)
    )
    cartes = "".join(
        f'<div class="bway-h1 bway-h2 group"><h3>Maison {i}</h3><p>05 May 2027</p></div>' for i in range(8)
    )
    autres = "".join(f'<div class="bway-h1 bway-h2 {suivi} group"><p>19 Dec 2027</p></div>' for i in range(3))
    return f"<html><body><header>{nav}</header><aside>{autres}</aside><section>{cartes}</section></body></html>"


def _racine(html: str) -> object:
    return Selector(text=html).root


# ── Le critère ──────────────────────────────────────────────────────────────────────────────────────


def test_les_jetons_haches_sont_reconnus():
    for jeton in (
        "bway-epUWUS",
        "bway-bedJrB",
        "bway-govlJg",
        "bway-VlyUk",
        "bway-fmxff",
        "sc-hKFxyK",
        "sc-1sl4j5",
        "sc-ehlmzr-0",
        "xyz-AbCd",
    ):
        assert est_un_jeton_hache(jeton), jeton


def test_la_partie_parlante_et_les_classes_ordinaires_ne_sont_pas_hachees():
    for jeton in (
        "performerEventGridListItem__listItem",
        "ensemble_eventGridListItemContent__contentPart",
        "ensemble_eventGridListItemSubtitle__subtitle",
        "group",
        "carte",
        "nav-item",
        "col-md-6",
        "responsive-carousel-next",
        "HeaderNavigationDesktop__Title-sc-1sl4j5",
        "no-label",
        "has-placeholder",
        "dgPOUG",  # limite dite : sans préfixe, un jeton à majuscules mêlées n'est pas pris pour un hachage
    ):
        assert not est_un_jeton_hache(jeton), jeton


def test_classes_parlantes_garde_toutes_les_classes_quand_aucune_n_est_parlante():
    assert classes_parlantes(["bway-epUWUS", "performerEventGridListItem__listItem"]) == [
        "performerEventGridListItem__listItem"
    ]
    assert classes_parlantes(["bway-bedJrB", "bway-llolYE"]) == ["bway-bedJrB", "bway-llolYE"]
    assert classes_parlantes([]) == []


# ── Le sélecteur du bloc ────────────────────────────────────────────────────────────────────────────


def test_le_jeton_hache_tombe_quand_la_partie_parlante_designe_les_memes_blocs():
    racine = _racine(page_evenement())
    blocs, signature = blocs_pour_champs(racine, CHAMPS)
    assert len(blocs) == 9
    assert signature == ("li", "performerEventGridListItem__listItem")
    assert _selecteur_du_bloc(blocs) == "li.performerEventGridListItem__listItem"
    assert len(_blocs_du_selecteur(blocs, _selecteur_du_bloc(blocs))) == 9
    reperes = reperer(blocs, CHAMPS)
    assert isinstance(reperes["titre"], Repere) and isinstance(reperes["date"], Repere), reperes


def test_le_jeton_hache_reste_quand_la_partie_parlante_designe_plus_de_blocs():
    racine = _racine(page_accueil())
    blocs, signature = blocs_pour_champs(racine, CHAMPS)
    assert len(blocs) == 8
    assert signature == ("div", "bway-h1 bway-h2 group")  # la signature garde ses jetons hachés
    assert _selecteur_du_bloc(blocs) == "div.bway-h1.bway-h2.group"
    assert len(_blocs_du_selecteur(blocs, "div.bway-h1.bway-h2.group")) == 8
    # La partie parlante seule (`div.group`) en désignerait 11 : les jetons hachés restent.
    assert len(Selector(text=page_accueil()).css("div.group")) == 11
    assert len(blocs_comme(racine, signature)) == 8


def test_des_classes_toutes_hachees_restent():
    blocs_html = "".join(
        f'<a class="bway-bedJrB bway-llolYE" href="/x/{i}"><span>Lien {i}</span><span>suite</span></a>'
        for i in range(6)
    )
    racine = _racine(f"<html><body><nav>{blocs_html}</nav></body></html>")
    blocs = blocs_repetes(racine)
    assert len(blocs) == 6
    assert _selecteur_du_bloc(blocs) == "a.bway-bedJrB.bway-llolYE"


def test_le_data_testid_de_vinted_reste_avec_ses_classes_parlantes():
    cartes = "".join(
        f'<div class="NoC3Da_new-item-box__container" data-testid="product-item-id-{100 + i}">'
        f'<a href="/items/{100 + i}"><h2>Article {i}</h2></a><p class="prix">{10 + i} €</p></div>'
        for i in range(4)
    )
    carrousel = "".join(
        f'<div class="NoC3Da_new-item-box__container" data-testid="item-{200 + i}">'
        f'<a href="/items/{200 + i}"><h2>Closet {i}</h2></a><p class="prix">{20 + i} €</p></div>'
        for i in range(2)
    )
    racine = _racine(f"<html><body><main><section>{cartes}</section><aside>{carrousel}</aside></main></body></html>")
    blocs = blocs_repetes(racine)
    assert _selecteur_du_bloc(blocs) == ('div.NoC3Da_new-item-box__container[data-testid^="product-item-id-"]')
    assert len(_blocs_du_selecteur(blocs, _selecteur_du_bloc(blocs))) == 4


# ── La signature de `blocs_comme` ───────────────────────────────────────────────────────────────────


def test_la_signature_retrouve_les_cartes_apres_un_rehachage():
    signature = blocs_pour_champs(_racine(page_evenement()), CHAMPS)[1]
    assert signature == ("li", "performerEventGridListItem__listItem")
    rehachee = _racine(page_evenement(hache="bway-XyZqWw"))
    assert len(blocs_comme(rehachee, signature)) == 9
    # La même page rehachée rend le même sélecteur, sans jeton haché.
    blocs, signature_rehachee = blocs_pour_champs(rehachee, CHAMPS)
    assert len(blocs) == 9
    assert signature_rehachee == signature
    assert _selecteur_du_bloc(blocs) == "li.performerEventGridListItem__listItem"


def test_la_signature_a_jetons_haches_ne_trouve_plus_rien_apres_un_rehachage():
    ancienne = ("li", "bway-epUWUS performerEventGridListItem__listItem")
    rehachee = _racine(page_evenement(hache="bway-XyZqWw"))
    assert blocs_comme(rehachee, ancienne) == []
    # La partie parlante seule (`('li', 'performerEventGridListItem__listItem')`) retrouve bien les 9 cartes.
    assert len(blocs_comme(rehachee, ("li", "performerEventGridListItem__listItem"))) == 9


def page_cartes(hache: str = "bway-epUWUS") -> str:
    """9 cartes `li` seules (sans liens de navigation) : les blocs répétés de la page sont les cartes, comme dans
    le banc de la réparation."""
    cartes = "".join(
        f'<li class="{hache} performerEventGridListItem__listItem">'
        f'<time datetime="2027-05-0{i + 1}T19:30:00+02:00">mai {i + 1}</time>'
        f'<h3 class="ensemble_eventGridListItemTitle__title bway-cmTHvt">U2</h3>'
        f'<div class="ensemble_eventGridListItemSubtitle__subtitle">19:30 · Salle {i}</div></li>'
        for i in range(9)
    )
    return f'<html><body><ul class="grille">{cartes}</ul></body></html>'


# ── La réparation ───────────────────────────────────────────────────────────────────────────────────


def _recette(selecteur: str) -> str:
    return (
        "recette: 1\n"
        "nom: essai\n"
        "autorisation: banc local\n"
        "moteur: auto\n"
        "hotes: [exemple.test]\n"
        "depart: [{url: 'https://exemple.test/evenements', type: liste}]\n"
        "pages:\n"
        "  liste:\n"
        "    url: '^/evenements$'\n"
        "    enregistrements:\n"
        "      - collection: evenements\n"
        "        cle: [date]\n"
        f'        similaires: "{selecteur}"\n'
        "        champs:\n"
        '          titre: "h3"\n'
        '          date: {css: "time", attribut: datetime}\n'
    )


def _lire(html: str):
    def lire(adresse: str) -> Reponse:
        return Reponse(200, adresse, html, 1.0)

    return lire


def test_la_reparation_d_un_selecteur_perime_ecrit_la_partie_parlante():
    html = page_cartes()
    rehache = page_cartes(hache="bway-XyZqWw")
    url = "https://exemple.test/evenements"
    depuis = _selecteur_du_bloc(blocs_pour_champs(_racine(html), CHAMPS)[0])
    assert depuis == "li.performerEventGridListItem__listItem"
    fresh = _recette(depuis)
    recette = lire_texte(fresh, "essai")
    lignes = [e.donnees for e in extraire(recette, html, url, "liste").enregistrements]
    signatures = rep.memoriser(fresh, [("liste", url, html)], lignes, methode="auto")
    with pytest.raises(rep.SansCasse):  # la recette neuve n'a plus de jeton haché : rien ne casse au rehachage
        rep.reparer(fresh, signatures, CHAMPS, lire=_lire(rehache))
    vieille = _recette("li.bway-OLDHSH.performerEventGridListItem__listItem")
    r = rep.reparer(vieille, signatures, CHAMPS, lire=_lire(rehache))
    regle = yaml.safe_load(r.texte)["pages"]["liste"]["enregistrements"][0]
    assert regle["similaires"] == "li.performerEventGridListItem__listItem"
    assert "bway" not in regle["similaires"]
    assert sorted(regle["champs"]) == ["date", "titre"]
    assert any("blocs de « liste »" in a for a in r.autres)
