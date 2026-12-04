"""Banc de l'étape 3 : pour les sites factices des méthodes M1, M2, M4, M5 et M6 (ceux de `banc_methodes`), la
recette de référence **écrite à la main** (comme le ferait une personne qui a lu le site), et de quoi récolter
une recette avec le vrai moteur de récolte et relire sa sortie.

Les recettes de référence ne passent par aucun code de fabrication : ce sont des textes. Le test compare leur sortie à
celle de la recette fabriquée, valeur par valeur.
"""

from __future__ import annotations

import json
from pathlib import Path

from banc_methodes import FABRIQUES, Cas, Serveur

from wisp import cli

METHODES_FABRIQUEES = ("M1", "M2", "M4", "M5", "M6", "M9")
DEMANDE = "titre, prix, ville et lien de chaque annonce"

CHAMPS_JSON = """          titre: {json: titre}
          prix: {json: prix, format: nombre}
          ville: {json: ville}
          lien: {json: lien}
"""
CHAMPS_FICHE = """          titre: ".titre"
          prix: {css: ".prix", format: nombre}
          ville: ".ville"
          lien: {adresse_page: true}
"""


def cas_fabriques() -> list:
    """Les fabriques du banc dont la méthode attendue est fabriquée en HTTP (pas les pièges, pas M3, M7, M8)."""
    return [f for f in FABRIQUES if _attendue(f) in METHODES_FABRIQUEES and not _nom(f).startswith("piege_")]


def cas_rendus() -> list:
    """Les fabriques dont la page est écrite par JavaScript (M7) : leur récolte demande un vrai Chrome."""
    return [f for f in FABRIQUES if _attendue(f) == "M7" and _nom(f).startswith("html_js_")]


def _cas(fabrique) -> Cas:
    return fabrique("http://127.0.0.1:1")


def _attendue(fabrique) -> str:
    return _cas(fabrique).attendue


def _nom(fabrique) -> str:
    return _cas(fabrique).nom


def _api(cas: Cas, racine: str) -> str:
    adresse = cas.appels_json[0]["adresse"].replace("{racine}", racine)
    chemin = "/" + adresse.split("/", 3)[3]
    hotes = f"[127.0.0.1, {adresse.split('/')[2].split(':')[0]}]" if cas.attendue == "M2" else "[127.0.0.1]"
    elements = {"tableau": "[*]", "results": "results[*]", "data": "data[*]"}[cas.nom.rsplit("_", 1)[1]]
    return f"""recette: 1
nom: reference
autorisation: banc local
moteur: http
hotes: {hotes}
depart: [{{url: '{adresse}', type: api}}]
pages:
  api:
    url: '^{chemin}$'
    reponse: json
    enregistrements:
      - collection: annonces
        cle: lien
        json: {{bloc: reponse, elements: '{elements}'}}
        champs:
{CHAMPS_JSON}"""


def _json_embarque(cas: Cas, racine: str) -> str:
    bloc, elements = (
        ("next_data", "props.annonces[*]") if cas.nom.endswith("next") else ("ld+json", "[*].itemListElement[*]")
    )
    return f"""recette: 1
nom: reference
autorisation: banc local
moteur: http
hotes: [127.0.0.1]
depart: [{{url: '{racine}/', type: liste}}]
pages:
  liste:
    url: '^/$'
    enregistrements:
      - collection: annonces
        cle: lien
        json: {{bloc: '{bloc}', elements: '{elements}'}}
        champs:
{CHAMPS_JSON}"""


def _sitemap(cas: Cas, racine: str) -> str:
    return f"""recette: 1
nom: reference
autorisation: banc local
moteur: http
hotes: [127.0.0.1]
depart: [{{sitemap: '{racine}/sitemap.xml', type: fiche}}]
pages:
  fiche:
    url: '^/fiche/\\d+$'
    enregistrements:
      - collection: annonces
        cle: lien
        champs:
{CHAMPS_FICHE}"""


def _html(cas: Cas, racine: str) -> str:
    plusieurs = cas.nom.endswith("3p")
    motif = r"^/(?:annonces/\d+)?$" if plusieurs else "^/$"
    suivre = "\n    suivre:\n      - {liens: 'a[rel=next]', vers: liste}" if plusieurs else ""
    return f"""recette: 1
nom: reference
autorisation: banc local
moteur: http
hotes: [127.0.0.1]
depart: [{{url: '{racine}/', type: liste}}]
pages:
  liste:
    url: '{motif}'{suivre}
    enregistrements:
      - collection: annonces
        cle: lien
        similaires: "article.annonce"
        champs:
          titre: ".titre"
          prix: {{css: ".prix", format: nombre}}
          ville: ".ville"
          lien: {{css: "a.lien", attribut: href, lien: true}}
"""


def _liste_puis_fiches(cas: Cas, racine: str) -> str:
    """La recette qu'une personne écrirait : les liens des fiches, la page suivante, puis les champs de la fiche (et,
    quand la fiche n'a pas la ville, celle de la liste, qui complète la fiche de même lien)."""
    plusieurs = "paginee" in cas.nom
    motif = r"^/(?:annonces/\d+)?$" if plusieurs else "^/$"
    suivre = "\n      - {liens: 'a[rel=next]', vers: liste}" if plusieurs else ""
    liste = ""
    champs_fiche = CHAMPS_FICHE
    fusion = ""
    if plusieurs:
        fusion = "        fusion: true\n"
        liste = """    enregistrements:
      - collection: annonces
        cle: lien
        fusion: true
        similaires: "article.annonce"
        champs:
          lien: {css: "a.lien", attribut: href, lien: true}
          ville: ".ville"
"""
        champs_fiche = """          titre: ".titre"
          prix: {css: ".prix", format: nombre}
          lien: {adresse_page: true}
"""
    return f"""recette: 1
nom: reference
autorisation: banc local
moteur: http
hotes: [127.0.0.1]
depart: [{{url: '{racine}/', type: liste}}]
pages:
  liste:
    url: '{motif}'
    suivre:
      - {{liens: 'article.annonce a.lien', vers: fiche}}{suivre}
{liste}  fiche:
    url: '^/fiche/\\d+$'
    enregistrements:
      - collection: annonces
        cle: lien
{fusion}        champs:
{champs_fiche}"""


def _rendu(cas: Cas, racine: str) -> str:
    """La recette d'une page écrite par JavaScript : le navigateur, un bloc par annonce, la page suivante."""
    plusieurs = cas.nom.endswith("3p")
    motif = r"^/(?:p\d+)?$" if plusieurs else "^/$"
    suivre = "\n    suivre:\n      - {liens: 'a[rel=next]', vers: liste}" if plusieurs else ""
    return f"""recette: 1
nom: reference
autorisation: banc local
moteur: navigateur
hotes: [127.0.0.1]
depart: [{{url: '{racine}/', type: liste}}]
pages:
  liste:
    url: '{motif}'
    requis: "article.annonce"{suivre}
    enregistrements:
      - collection: annonces
        cle: lien
        similaires: "article.annonce"
        champs:
          titre: ".titre"
          prix: {{css: ".prix", format: nombre}}
          ville: ".ville"
          lien: {{css: "a.lien", attribut: href, lien: true}}
"""


def recette_de_reference(cas: Cas, racine: str) -> str:
    """Le texte de la recette qu'une personne écrirait pour ce site factice."""
    return {
        "M1": _api,
        "M2": _api,
        "M4": _json_embarque,
        "M5": _sitemap,
        "M6": _html,
        "M7": _rendu,
        "M9": _liste_puis_fiches,
    }[cas.attendue](cas, racine)


def recolter(chemin_recette: Path, sortie: Path) -> list[dict]:
    """Lance la vraie récolte (`wisp recolte lancer`) ; rend les lignes de `annonces.jsonl`, triées par lien."""
    code = cli.main(["recolte", "lancer", str(chemin_recette), "--sortie", str(sortie)])
    assert code == 0, f"la récolte de {chemin_recette} rend le code {code}"
    passes = sorted(sortie.glob("passe-*"))
    assert passes, f"aucune passe dans {sortie}"
    fichier = passes[-1] / "annonces.jsonl"
    assert fichier.is_file(), f"pas de {fichier} : {[p.name for p in passes[-1].iterdir()]}"
    return lignes_du_fichier(fichier)


def lignes_du_fichier(fichier: Path) -> list[dict]:
    """Les lignes d'un `annonces.jsonl`, triées par lien, sans `_vu_le` : l'heure de lecture est la seule valeur qui
    change d'une récolte à l'autre (deux récoltes à cheval sur une seconde donneraient deux textes)."""
    lignes = [json.loads(ligne) for ligne in fichier.read_text(encoding="utf-8").splitlines() if ligne.strip()]
    for ligne in lignes:
        ligne.pop("_vu_le", None)
    return sorted(lignes, key=lambda ligne: ligne["lien"])


__all__ = [
    "DEMANDE",
    "METHODES_FABRIQUEES",
    "Serveur",
    "cas_fabriques",
    "cas_rendus",
    "recette_de_reference",
    "recolter",
]
