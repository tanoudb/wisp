"""Moteur `auto` : la montée au navigateur repart sans le jeton de session que le cran HTTP a présenté.

Un site peut lier le jeton porté par l'adresse (déclaré dans `parametres_ignores`) à la connexion du premier client qui
l'a présenté, puis rejeter le défi que le navigateur résout avec ce même jeton depuis une autre connexion. Le Chrome de
la montée repart donc d'une entrée neuve : la même adresse, sans les paramètres que la recette déclare ignorés.
Le moteur `navigateur` choisi à la main, lui, présente l'adresse de la recette telle quelle.
"""

from __future__ import annotations

from test_escalade import BONNE, DEFI_CLOUDFLARE, Cran, lire

from wisp.escalade import MoteurAuto, moteur_auto_de, sans_parametres
from wisp.recettes import lire_texte

JETON = "http://exemple.test/a?sl=abc123"


def auto_avec(rapide, nav, ignores=("sl",)):
    usines = [(c.nom, (lambda c=c: c)) for c in (rapide, nav)]
    return MoteurAuto(usines, attendu_de=lambda a: [".annonce"], parametres_ignores=ignores)


def test_la_montee_relit_l_adresse_sans_le_jeton_declare_ignore():
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    moteur = auto_avec(rapide, nav)
    [reponse] = lire(moteur, JETON)
    assert reponse.html == BONNE
    assert rapide.lectures == [JETON]  # le cran HTTP présente l'adresse de la recette telle quelle
    assert nav.lectures == ["http://exemple.test/a"]


def test_les_pages_suivantes_du_navigateur_restent_sans_jeton():
    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    moteur = auto_avec(rapide, nav)
    lire(moteur, JETON, "http://exemple.test/b?sl=abc123&page=2")
    assert nav.lectures == ["http://exemple.test/a", "http://exemple.test/b?page=2"]


def test_sans_montee_le_cran_http_garde_le_jeton():
    rapide, nav = Cran("rapide", [(200, BONNE)]), Cran("navigateur", [(200, BONNE)])
    lire(auto_avec(rapide, nav), JETON)
    assert rapide.lectures == [JETON] and not nav.ouvert


def test_les_autres_parametres_sont_gardes():
    assert sans_parametres("http://x.test/a?sl=1&page=2&t=3#haut", ("sl", "t")) == "http://x.test/a?page=2#haut"
    assert sans_parametres("http://x.test/a?page=2", ("sl",)) == "http://x.test/a?page=2"
    assert sans_parametres("http://x.test/a?sl=1", ()) == "http://x.test/a?sl=1"


def test_la_recette_fournit_les_parametres_ignores():
    texte = (
        "recette: 1\nnom: essai\nmoteur: auto\nautorisation: accord écrit de Exemple SA le 01/01/2026\n"
        "hotes: [exemple.test]\ndepart: [{url: 'http://exemple.test/a?sl=abc', type: p}]\n"
        "parametres_ignores: [sl]\npages: {p: {url: '^/a$', requis: '.annonce'}}\n"
    )
    from wisp.reglages import Reglages

    moteur = moteur_auto_de(lire_texte(texte), Reglages(hotes_autorises=("*",)))
    assert moteur._parametres_ignores == ("sl",)
