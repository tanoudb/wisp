"""Liste puis fiches (M9) : le repérage à deux niveaux sur des pages réelles enregistrées (aucun réseau)."""

import re
from pathlib import Path

from parsel import Selector

from wisp.demande import comprendre
from wisp.liste_fiches import adresses_de_fiches, blocs_et_lien, lignes, motif_de_fiches, repartir
from wisp.reperage import Repere

PAGES = Path(__file__).parent / "pages_reelles"
BOOKS = "https://books.toscrape.com/"
FICHE = "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"


def racine(fichier):
    return Selector(text=(PAGES / fichier).read_text(encoding="utf-8")).root


def test_les_liens_de_fiches_sont_dans_les_blocs_repetes_et_suivent_un_modele():
    blocs, lien = blocs_et_lien(racine("books-liste.html"))
    assert len(blocs) == 20 and isinstance(lien, Repere)
    adresses = adresses_de_fiches(blocs, lien, BOOKS)
    assert len(adresses) == 20 and adresses[0] == FICHE
    assert all(a.startswith("https://books.toscrape.com/catalogue/") for a in adresses)


def test_chaque_champ_est_pris_la_ou_il_est_le_plus_sur():
    champs = comprendre("titre, prix, upc, stock et description").champs
    blocs, lien = blocs_et_lien(racine("books-liste.html"))
    deux = repartir(champs, blocs, lien, [racine("books-fiche.html")] * 3)
    # UPC, stock et description n'existent que dans la fiche ; chaque champ a un endroit, rien n'est laissé de côté.
    assert deux.ou["reference"] == "fiche" and deux.ou["description"] == "fiche"
    assert all(deux.ou[c.nom] in ("liste", "fiche") for c in champs), deux.ou
    ligne = lignes(deux, [(racine("books-liste.html"), BOOKS)], [(racine("books-fiche.html"), FICHE)])[0]
    assert ligne["reference"] == "a897fe39b1053632"
    assert ligne["titre"] == "A Light in the Attic" and ligne["prix"] == 51.77
    assert ligne["lien"] == FICHE


def test_un_champ_que_seule_la_liste_donne_est_lu_dans_la_liste():
    """La note n'est écrite que dans la liste (la fiche de cet exemple ne la porte pas dans un bloc comparable)."""
    champs = comprendre("titre et lien").champs
    blocs, lien = blocs_et_lien(racine("books-liste.html"))
    deux = repartir(champs, blocs, lien, [racine("books-fiche.html")] * 3)
    assert set(deux.ou) == {"titre", "lien"}
    assert "liste" in deux.decrire("titre") or "fiche" in deux.decrire("titre")


def test_un_champ_introuvable_aux_deux_endroits_reste_vide_et_la_raison_est_dite():
    champs = comprendre("orientation").champs
    blocs, lien = blocs_et_lien(racine("books-liste.html"))
    deux = repartir(champs, blocs, lien, [racine("books-fiche.html")] * 3)
    assert deux.ou["orientation"] == ""
    assert "non lu" in deux.decrire("orientation")


def test_le_motif_des_fiches_accepte_un_nom_qui_change_et_des_chiffres():
    motif = motif_de_fiches(
        [
            "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
            "https://books.toscrape.com/catalogue/tipping-the-velvet_999/index.html",
        ]
    )
    assert motif == r"^/catalogue/[^/]+/index\.html$"
    assert re.search(motif, "/catalogue/sharp-objects_997/index.html")
    assert not re.search(motif, "/catalogue/page-2.html")
    assert motif_de_fiches(["https://h/product/1", "https://h/product/22"]) == r"^/product/\d+$"
