"""Les champs lus dans du JSON (appel d'API, `var data` d'une page) par le mot de l'autre langue : `title` pour
« titre », `text` pour « texte », `author.name` pour « auteur », `tags[*]` pour « étiquettes ». Pages réelles."""

import json
from pathlib import Path

from wisp.demande import comprendre
from wisp.json_embarque import lire_bloc
from wisp.plan import _lignes_json, chemin_json

PAGES = Path(__file__).parent / "pages_reelles"


def test_oscars_titre_annee_nominations_par_leurs_mots_anglais():
    elements = json.loads((PAGES / "oscars-annee.json").read_text(encoding="utf-8"))
    champs = comprendre("titre, nominations et année de chaque film").champs
    lignes = _lignes_json(elements, champs, "https://www.scrapethissite.com/", 100)
    assert len(lignes) == len(elements)
    assert lignes[0]["titre"] == elements[0]["title"]
    assert lignes[0]["annee"] == 2015 and isinstance(lignes[0]["nominations"], int)
    assert all(ligne["titre"] and ligne["annee"] for ligne in lignes)


def test_quotes_js_objet_et_liste_dans_un_var_data():
    html = (PAGES / "quotes-js.html").read_text(encoding="utf-8")
    lecture = lire_bloc(html, "variable:data")
    assert lecture.trouve
    champs = comprendre("texte, auteur et étiquettes de chaque citation").champs
    assert [chemin_json(c, lecture.valeur[0]) for c in champs] == [
        ("text", False),
        ("author.name", False),
        ("tags[*]", True),
    ]
    lignes = _lignes_json(lecture.valeur, champs, "https://quotes.toscrape.com/js/", 100)
    assert lignes[0]["auteur"] == "Albert Einstein"
    assert lignes[0]["texte"].startswith("“The world as we have created it")
    assert lignes[0]["etiquettes"] == ["change", "deep-thoughts", "thinking", "world"]


def test_deux_cles_possibles_ne_sont_pas_departagees():
    champs = comprendre("titre").champs
    assert chemin_json(champs[0], {"title": "A", "headline": "B"}) is None
    assert chemin_json(champs[0], {"title": "A", "autre": "B"}) == ("title", False)
