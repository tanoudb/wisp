"""La déclaration `sources:` dans la recette : plusieurs sources pour les mêmes données.

Une recette sans `sources:` ne change pas (liste vide, même lecture). Avec `sources:`, la déclaration se relit
(nom, recette, hôte exact, protection déclarée, coût, champs, plafond), la recette reste une recette (relue et
prouvée sur l'échantillon : `extraire`), et le même fichier se lit comme un plan de sources
(`multisource.charger`). Aucun réseau.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wisp.multisource import PlanInvalide, charger, executer
from wisp.recettes import RecetteInvalide, extraire, lire_texte

ADRESSE = "http://127.0.0.1:8765/annonces?page=1"
LISTE = '<html><body><a class="fiche" href="/annonces/REF-001">T</a></body></html>'
FICHE = (
    '<html><body><article class="annonce"><p class="ref">REF-001</p>'
    '<span class="prix">100 €</span></article></body></html>'
)

MODELE = """recette: 1
nom: multi
hotes: [127.0.0.1]
depart: [{{url: 'http://127.0.0.1:8765/annonces?page=1', type: liste}}]
pages:
  liste:
    url: '^/annonces\\?page=\\d+$'
    suivre:
      - {{liens: "a.fiche", vers: fiche}}
  fiche:
    url: '^/annonces/REF-\\d+$'
    enregistrements:
      - collection: annonces
        cle: reference
        champs:
          reference: ".ref"
          prix: {{css: ".prix", format: entier}}
{sources}"""

SOURCES = """sources:
  - nom: api
    recette: api.yaml
    hote: API.Exemple.test
    protection: ouverte
    cout: 0.5
    champs: [titre, prix]
    plafond: 20
  - nom: html
    recette: html.yaml
    hote: www.exemple.test
    protection: forteresse
    champs: []
"""


def texte(sources: str = SOURCES) -> str:
    return MODELE.format(sources=sources)


def sources_de(nom_second: str = "b", **champs: object) -> str:
    """Deux sources déclarées ; la seconde (`nom_second`) porte les `champs` donnés (remplacés)."""
    b = {
        "nom": nom_second,
        "recette": "b.yaml",
        "hote": "b.exemple.test",
        "protection": "ouverte",
        **champs,
    }
    lignes = ["sources:", "  - nom: a", "    recette: a.yaml", "    hote: a.exemple.test", "    protection: ouverte"]
    lignes.append(f"  - nom: {b['nom']}")
    for cle in ("recette", "hote", "protection", "cout", "champs", "plafond"):
        if cle in b and b[cle] is not None:
            lignes.append(f"    {cle}: {b[cle]}")
    for cle in sorted(set(champs) - {"recette", "hote", "protection", "cout", "champs", "plafond"}):
        lignes.append(f"    {cle}: {champs[cle]}")
    return "\n".join(lignes) + "\n"


def refus(sources: str) -> str:
    with pytest.raises(RecetteInvalide) as erreur:
        lire_texte(texte(sources))
    return str(erreur.value)


# --- Sans `sources:` : rien ne change ---------------------------------------------------------


def test_une_recette_sans_sources_ne_change_pas() -> None:
    recette = lire_texte(texte(""))
    assert recette.sources == []
    resultat = extraire(recette, FICHE, "http://127.0.0.1:8765/annonces/REF-001", "fiche")
    assert [e.donnees for e in resultat.enregistrements] == [{"reference": "REF-001", "prix": 100}]


# --- La déclaration `sources:` se relit -------------------------------------------------------


def test_les_sources_declarees_se_relisent_avec_leurs_champs() -> None:
    recette = lire_texte(texte(SOURCES))
    assert [s.nom for s in recette.sources] == ["api", "html"]
    api, html = recette.sources
    assert api.recette == "api.yaml" and api.hote == "api.exemple.test"
    assert api.protection == "ouverte" and api.cout == 0.5
    assert api.champs == ["titre", "prix"] and api.plafond == 20
    assert html.protection == "forteresse" and html.cout == 1.0  # coût par défaut
    assert html.champs == [] and html.plafond is None  # aucun plafond déclaré


@pytest.mark.parametrize(
    ("brut", "attendu"),
    [
        ("ouverte", "ouverte"),
        ("legere", "legere"),
        ("légère", "legere"),
        ("MODEREE", "moderee"),
        ("forteresse", "forteresse"),
        (0, "ouverte"),
        (1, "legere"),
        (2, "moderee"),
        (3, "forteresse"),
    ],
)
def test_la_protection_est_declaree_nommee_ou_numerotee(brut: object, attendu: str) -> None:
    recette = lire_texte(texte(sources_de("b", protection=brut)))
    assert recette.sources[1].protection == attendu


def test_la_recette_avec_sources_reste_une_recette_prouvee_sur_l_echantillon() -> None:
    avec = lire_texte(texte(SOURCES))
    sans = lire_texte(texte(""))
    assert avec.nom == sans.nom == "multi"
    assert [(d.url, d.type) for d in avec.depart] == [(d.url, d.type) for d in sans.depart]
    assert list(avec.pages) == list(sans.pages)
    liste = extraire(avec, LISTE, ADRESSE, "liste")
    assert [(lien.adresse, lien.type) for lien in liste.liens] == [
        (lien.adresse, lien.type) for lien in extraire(sans, LISTE, ADRESSE, "liste").liens
    ]
    fiche = extraire(avec, FICHE, "http://127.0.0.1:8765/annonces/REF-001", "fiche")
    assert [e.donnees for e in fiche.enregistrements] == [{"reference": "REF-001", "prix": 100}]


# --- Les refus : la clé, le chemin et la ligne ------------------------------------------------


def test_une_seule_source_est_refusee() -> None:
    message = refus("sources:\n  - nom: a\n    recette: a.yaml\n    hote: a.exemple.test\n    protection: ouverte\n")
    assert "sources (ligne" in message
    assert "au moins deux sources sont nécessaires" in message


def test_un_nom_de_source_donne_deux_fois_est_refuse() -> None:
    message = refus(sources_de(nom_second="a"))
    assert "sources : nom « a » donné deux fois" in message


@pytest.mark.parametrize(
    ("champs", "attendu"),
    [
        ({"nom": "''"}, "sources[1].nom (ligne"),
        ({"recette": "''"}, "sources[1].recette (ligne"),
        ({"hote": "'*.exemple.test'"}, "un hôte exact attendu (sans joker"),
        ({"hote": "'a/b'"}, "un nom d'hôte seul est attendu"),
        ({"hote": "''"}, "sources[1].hote (ligne"),
        ({"protection": "'inconnue'"}, "ouverte, legere, moderee ou forteresse"),
        ({"protection": "5"}, "un entier de 0 à 3"),
        ({"protection": "true"}, "ouverte, legere, moderee ou forteresse"),
        ({"cout": "-1"}, "cout : un nombre positif ou nul attendu"),
        ({"cout": "'cher'"}, "cout : un nombre positif ou nul attendu"),
        ({"champs": "'titre'"}, "champs : une liste de noms de champ"),
        ({"champs": "['']"}, "champs : une liste de noms de champ"),
        ({"plafond": "0"}, "plafond : un entier positif"),
        ({"plafond": "true"}, "plafond : un entier positif"),
        ({"plafond": "'dix'"}, "plafond : un entier positif"),
    ],
)
def test_une_source_fautive_est_refusee_avec_sa_ligne(champs: dict[str, object], attendu: str) -> None:
    message = refus(sources_de("b", **champs))
    assert attendu in message
    assert "ligne" in message


def test_une_cle_inconnue_dans_une_source_est_refusee() -> None:
    message = refus(sources_de("b", inconnue=1))
    assert "sources[1].inconnue (ligne" in message
    assert "clé inconnue" in message


def test_une_protection_absente_est_refusee() -> None:
    message = refus(sources_de("b", protection=None))
    assert "sources[1].protection (ligne" in message
    assert "clé obligatoire absente" in message


# --- Le même fichier se lit comme un plan de sources (`multisource.charger`) ------------------


def test_le_fichier_de_la_recette_se_lit_comme_un_plan_de_sources(tmp_path: Path) -> None:
    for nom in ("api", "html"):
        (tmp_path / f"{nom}.yaml").write_text("recette: 1\n", encoding="utf-8")
    chemin = tmp_path / "multi.yaml"
    chemin.write_text(texte(SOURCES), encoding="utf-8")
    plan = charger(chemin)
    assert [(s.nom, s.hote, s.plafond) for s in plan.sources] == [
        ("api", "api.exemple.test", 20),
        ("html", "www.exemple.test", None),
    ]
    assert plan.sources[0].recette == tmp_path / "api.yaml"
    appels: list[str] = []
    bilan = executer(plan, lambda source: (appels.append(source.nom), _ok(source))[1])
    assert appels == ["api", "html"]  # la moins protégée d'abord
    assert bilan.retenues == ("api", "html")


def _ok(source):
    from wisp.multisource import ResultatSource

    return ResultatSource(source.nom, 0, 1, [{"lien": "1"}], "")


def test_une_recette_de_source_introuvable_arrete_le_plan(tmp_path: Path) -> None:
    chemin = tmp_path / "multi.yaml"
    chemin.write_text(texte(SOURCES), encoding="utf-8")
    with pytest.raises(PlanInvalide, match="recette introuvable"):
        charger(chemin)
