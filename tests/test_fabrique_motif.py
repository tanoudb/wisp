"""Le motif d'adresses d'un type de page : des numéros deviennent `\\d+`, et un segment qui change d'une adresse à
l'autre
(le nom d'un produit dans son adresse) devient « n'importe quel segment », jamais la liste des six exemples vus."""

import re

from wisp.fabrique import motif_d_adresses

RACINE = "http://127.0.0.1:9000"


def accepte(motif: str, chemin: str) -> bool:
    return re.search(motif, chemin) is not None


def test_les_numeros_restent_des_numeros():
    motif = motif_d_adresses([f"{RACINE}/fiche/1", f"{RACINE}/fiche/22"])
    assert motif == r"^/fiche/\d+$"


def test_un_nom_dans_l_adresse_devient_un_segment_quelconque():
    vues = [f"{RACINE}/produit/{nom}" for nom in ("chemise-lin", "sac-cabas", "casque-audio", "lampe")]
    motif = motif_d_adresses(vues)
    assert accepte(motif, "/produit/theiere-fonte")
    assert accepte(motif, "/produit/ecrin")
    assert not accepte(motif, "/produit/a/b")
    assert not accepte(motif, "/boutique/sac")
    assert not accepte(motif, "/produit/")


def test_le_segment_fixe_reste_fixe_et_le_numero_garde_sa_forme():
    vues = [f"{RACINE}/c/{cat}/p/{n}" for cat, n in (("chaussures", 1), ("sacs", 22))]
    motif = motif_d_adresses(vues)
    assert accepte(motif, "/c/montres/p/333")
    assert not accepte(motif, "/c/montres/p/abc")
    assert not accepte(motif, "/d/montres/p/3")


def test_des_adresses_de_longueurs_differentes_gardent_la_liste_des_formes():
    motif = motif_d_adresses([f"{RACINE}/a/1", f"{RACINE}/b/c/2"])
    assert accepte(motif, "/a/9") and accepte(motif, "/b/c/9")
    assert not accepte(motif, "/b/9")


def test_une_adresse_avec_parametres_garde_la_forme_litterale():
    motif = motif_d_adresses([f"{RACINE}/liste?page=1", f"{RACINE}/liste?page=2"])
    assert accepte(motif, "/liste?page=7")


def test_l_accueil_et_une_page_de_meme_rang_passent_tous_les_deux():
    motif = motif_d_adresses([f"{RACINE}/", f"{RACINE}/liste"])
    assert accepte(motif, "/") and accepte(motif, "/liste") and accepte(motif, "/autre")
    assert not accepte(motif, "/a/b")
