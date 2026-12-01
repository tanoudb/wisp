"""Cache conditionnel (ETag, Last-Modified), de bout en bout : la commande `wisp`, le vrai moteur HTTP, le faux site.

À la 2ᵉ passe, une page relue (`revisiter: toujours`) est demandée avec `If-None-Match` / `If-Modified-Since` ; le
serveur répond 304 si elle n'a pas changé : aucun corps reçu, enregistrements gardés, liens de la dernière lecture
suivis.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from site_factice import SiteFactice, annonce

from wisp import cli
from wisp.escalade import MoteurAuto
from wisp.parcours import Reponse
from wisp.rapide import MoteurRapide

# 3 pages de liste + 12 fiches. Validateurs servis : listes 1 « etag », 2 « modifiee », 3 « les_deux » ; fiches 1-4
# « etag », 5-8 « les_deux », 9-10 « modifiee », 11-12 aucun.
SANS_VALIDATEUR = (11, 12)


@pytest.fixture
def site():
    with SiteFactice(annonces=12, par_page=5) as s:
        for numero, mode in ((1, "etag"), (2, "modifiee"), (3, "les_deux")):
            s.validateurs[f"/annonces?page={numero}"] = mode
        for rang in range(1, 11):
            s.validateurs[f"/annonces/REF-{rang:03d}"] = (
                "etag" if rang <= 4 else "les_deux" if rang <= 8 else "modifiee"
            )
        yield s


def recette_de(site: SiteFactice, tmp_path: Path, extra: str = "") -> Path:
    texte = site.recette(extra=extra).replace(
        '    requis: ".annonce"\n', '    requis: ".annonce"\n    revisiter: toujours\n'
    )
    chemin = tmp_path / "recette.yaml"
    chemin.write_text(texte, encoding="utf-8")
    return chemin


def lancer(tmp_path: Path, recette: Path, *options: str) -> int:
    return cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie"), *options])


def resume(tmp_path: Path, passe: int) -> dict:
    return json.loads((tmp_path / "sortie" / f"passe-{passe:03d}" / "resume.json").read_text(encoding="utf-8"))


def enregistrements(tmp_path: Path, passe: int) -> dict[str, dict]:
    chemin = tmp_path / "sortie" / f"passe-{passe:03d}" / "annonces.jsonl"
    lignes = [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines()]
    return {ligne["reference"]: ligne for ligne in lignes}


def pages(tmp_path: Path, passe: int) -> list[sqlite3.Row]:
    cx = sqlite3.connect(tmp_path / "sortie" / "etat.sqlite3")
    cx.row_factory = sqlite3.Row
    try:
        return cx.execute("SELECT * FROM pages WHERE passe = ? ORDER BY rang_lecture", (passe,)).fetchall()
    finally:
        cx.close()


def test_deuxieme_passe_304_partout_sauf_page_changee_et_sans_validateur(tmp_path, site):
    recette = recette_de(site, tmp_path)
    assert lancer(tmp_path, recette) == 0
    assert not site.conditionnelles  # première passe : rien n'est connu, aucune requête conditionnelle
    avant = enregistrements(tmp_path, 1)
    assert len(avant) == 12

    site.modifier_fiche(2, 999_000)  # « etag » : l'ETag change
    site.modifier_fiche(9, 888_000)  # « modifiee » : le Last-Modified change
    site.modifier_fiche(11, 777_000)  # sans validateur : relue de toute façon
    assert lancer(tmp_path, recette) == 0

    # 13 pages demandées conditionnellement (3 listes + fiches 1 à 10) ; 11 reçoivent un 304 (la 2 et la 9 ont changé)
    assert len(site.conditionnelles) == 13
    assert len(site.reponses_304) == 11
    assert sorted(p for p in site.reponses_304 if "/annonces/" in p) == sorted(
        f"/annonces/REF-{r:03d}" for r in (1, 3, 4, 5, 6, 7, 8, 10)
    )
    assert [p for p in site.reponses_304 if p.startswith("/annonces?")] == [
        "/annonces?page=1",
        "/annonces?page=2",
        "/annonces?page=3",
    ]

    r = resume(tmp_path, 2)
    assert r["statut"] == "terminee" and r["arret"] is None
    assert r["pages"]["faites"] == 15  # les liens des listes en 304 ont bien été suivis : les 12 fiches sont passées
    incr = r["incrementale"]
    assert incr["pages_non_modifiees"] == 11 and incr["pages_relues"] == 15
    assert incr["octets_evites"] > 0
    assert (incr["nouveautes"], incr["modifies"]) == (0, 3)

    apres = enregistrements(tmp_path, 2)
    assert len(apres) == 12
    for rang in range(1, 13):
        reference = f"REF-{rang:03d}"
        voulu = annonce(rang)["prix"] if rang not in site.prix_modifies else site.prix_modifies[rang]
        assert apres[reference]["prix"] == voulu
    for rang in (1, 3, 4, 5, 6, 7, 8, 10):  # 304 : même enregistrement qu'avant
        assert apres[f"REF-{rang:03d}"]["prix"] == avant[f"REF-{rang:03d}"]["prix"]

    lignes = pages(tmp_path, 2)
    non_modifiees = [p for p in lignes if p["statut"] == 304]
    assert len(non_modifiees) == 11 and all(p["decision"] == "ok" and p["etat"] == "faite" for p in non_modifiees)
    assert sum(p["octets"] for p in non_modifiees) == incr["octets_evites"]


def test_les_requetes_conditionnelles_portent_les_bons_en_tetes(tmp_path, site):
    recette = recette_de(site, tmp_path)
    assert lancer(tmp_path, recette) == 0
    premiere = {p["canon"]: p for p in pages(tmp_path, 1)}
    liste = premiere[f"{site.racine}/annonces?page=3"]  # « les_deux »
    fiche_sans = premiere[f"{site.racine}/annonces/REF-012"]
    assert liste["etag"] and liste["last_modified"]
    assert fiche_sans["etag"] is None and fiche_sans["last_modified"] is None


def test_un_304_nest_ni_alerte_ni_blocage_ni_montee(tmp_path, site, monkeypatch):
    """Moteur `auto` : la 2ᵉ passe est faite de 304 ; le cran navigateur n'est jamais ouvert, aucune montée."""
    recette = recette_de(site, tmp_path, extra="moteur: auto")
    for rang in range(11, 13):
        site.validateurs[f"/annonces/REF-{rang:03d}"] = "etag"  # tout est validable
    assert lancer(tmp_path, recette) == 0
    assert lancer(tmp_path, recette) == 0
    r = resume(tmp_path, 2)
    assert r["statut"] == "terminee" and r["arret"] is None
    assert r["incrementale"]["pages_non_modifiees"] == 15
    assert r["escalade"]["montees"] == []
    assert r["escalade"]["pages_par_niveau"]["navigateur"] == 0
    assert all(h["blocages_total"] == 0 for h in r["debit"].values())
    assert len(site.reponses_304) == 15
    assert r["alertes_lecture"]["total"] == 0


def test_un_304_nest_pas_juge_par_le_moteur_auto():
    """Unité : `MoteurAuto` rend la réponse 304 du cran rapide telle quelle, sans monter ni lire un navigateur."""

    class Rapide:
        accepte_conditionnel = True

        def __init__(self) -> None:
            self.recu = None

        def ouvrir(self) -> None: ...

        def fermer(self) -> None: ...

        def lire(self, adresse, conditionnel=None):
            self.recu = conditionnel
            return Reponse(304, adresse, "", 3.0, None, {"etag": '"x"'})

        def description(self):
            return {"nom": "rapide"}

    class Navigateur:
        ouvert = False

        def ouvrir(self) -> None:
            Navigateur.ouvert = True

        def fermer(self) -> None: ...

        def lire(self, adresse, conditionnel=None):  # pragma: no cover — ne doit pas être appelé
            raise AssertionError("un 304 ne fait pas monter")

        def description(self):
            return {"nom": "navigateur"}

    rapide = Rapide()
    moteur = MoteurAuto([("rapide", lambda: rapide), ("navigateur", Navigateur)], attendu_de=lambda a: [".annonce"])
    moteur.ouvrir()
    reponse = moteur.lire("http://exemple.test/a", {"If-None-Match": '"x"'})
    assert reponse.statut == 304 and rapide.recu == {"If-None-Match": '"x"'}
    assert moteur.bilan_escalade()["montees"] == [] and not Navigateur.ouvert
    assert moteur.dernier_verdict.etat == "ok"


@pytest.mark.parametrize("coupure", ["recette", "ligne"])
def test_sans_cache_et_conditionnel_faux_aucune_requete_conditionnelle(tmp_path, site, coupure):
    recette = recette_de(site, tmp_path, extra="conditionnel: false" if coupure == "recette" else "")
    options = ["--sans-cache"] if coupure == "ligne" else []
    assert lancer(tmp_path, recette, *options) == 0
    assert lancer(tmp_path, recette, *options) == 0
    assert site.conditionnelles == [] and site.reponses_304 == []
    r = resume(tmp_path, 2)
    assert r["pages"]["faites"] == 15 and r["incrementale"]["pages_non_modifiees"] == 0
    assert len(enregistrements(tmp_path, 2)) == 12


def test_la_recette_accepte_conditionnel_et_le_refuse_mal_forme(tmp_path, site):
    recette = recette_de(site, tmp_path, extra="conditionnel: peut-etre")
    assert lancer(tmp_path, recette) == 2  # recette invalide : rien n'est demandé
    assert site.requetes == []


def test_tout_refaire_ne_demande_rien_de_conditionnel(tmp_path, site):
    recette = recette_de(site, tmp_path)
    assert lancer(tmp_path, recette) == 0
    assert lancer(tmp_path, recette, "--tout-refaire") == 0
    assert site.conditionnelles == []


def test_etat_affiche_les_pages_non_modifiees(tmp_path, site, capsys):
    recette = recette_de(site, tmp_path)
    assert lancer(tmp_path, recette) == 0
    assert lancer(tmp_path, recette) == 0
    capsys.readouterr()
    assert cli.main(["recolte", "etat", "annonces", "--sortie", str(tmp_path / "sortie")]) == 0
    sortie = capsys.readouterr().out
    assert "non modifiée(s) (304)" in sortie
    assert cli.main(["recolte", "etat", "annonces", "--sortie", str(tmp_path / "sortie"), "--json"]) == 0
    donnees = json.loads(capsys.readouterr().out)
    assert donnees["incrementale"]["non_modifiees"] == 13 and donnees["incrementale"]["octets_evites"] > 0


def test_base_ancienne_sans_colonnes_de_cache_est_migree(tmp_path):
    from wisp.etat import Etat

    chemin = tmp_path / "etat.sqlite3"
    Etat(chemin).fermer()
    cx = sqlite3.connect(chemin)
    cx.executescript(
        "ALTER TABLE pages DROP COLUMN etag; ALTER TABLE pages DROP COLUMN last_modified;"
        " ALTER TABLE pages DROP COLUMN octets; DROP TABLE liens_pages;"
    )
    cx.close()
    etat = Etat(chemin)  # rouvre : migration additive
    try:
        colonnes = {r[1] for r in etat._cx.execute("PRAGMA table_info(pages)")}
        assert {"etag", "last_modified", "octets"} <= colonnes
        assert etat.liens_gardes("http://h/") is None
    finally:
        etat.fermer()


def test_le_moteur_rapide_envoie_les_en_tetes_conditionnels(site):
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",), verifier_tls=False)
    moteur.ouvrir()
    try:
        adresse = f"{site.racine}/annonces/REF-001"
        premiere = moteur.lire(adresse)
        assert premiere.statut == 200 and premiere.entetes["etag"]
        seconde = moteur.lire(adresse, {"If-None-Match": premiere.entetes["etag"]})
        assert seconde.statut == 304 and seconde.html == ""
        autre = moteur.lire(adresse, {"If-None-Match": '"autre"'})
        assert autre.statut == 200 and autre.html
    finally:
        moteur.fermer()
