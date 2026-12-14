"""Renouvellement des identités tombées (bannies, ou retirées parce qu'usées), de bout en bout, sur le faux site local.

Le faux site bannit un visiteur au bout de K pages (403 avec l'en-tête de refus connu de la sentinelle) et garde la
trace de ce que chaque visiteur demande ENSUITE. Les identités sont les vraies (dossiers, états, verrous, graines,
proxys), la commande est la vraie (`wisp recolte lancer --identites … --renouveler N`) ; seul le navigateur est remplacé
par le client HTTP du moteur rapide, qui se présente au site sous le nom de son identité (comme le cookie d'un profil
Chrome). Aucun réseau hors de la machine."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest
from outils_proxy import ecrire_proxy
from site_factice import ANONYME, SiteFactice

from wisp import cli, gestionnaire
from wisp import identite as ident
from wisp.cli import moteurs
from wisp.cli.recolte import partagee
from wisp.gestionnaire import PartageRefuse, Politique, controler_reserve, creer_identite_neuve, politique_de
from wisp.lecture import LectureHumaine
from wisp.rapide import MoteurRapide
from wisp.recettes import RecetteInvalide, lire_texte


class MoteurIdentiteFactice(MoteurRapide):
    """Le client HTTP rapide qui vit comme le moteur navigateur d'une identité : il l'ouvre (verrou, état : une identité
    bannie ou retirée est refusée), se présente au site sous son nom, note les pages lues et libère l'identité."""

    def __init__(self, nom, hotes_autorises, hotes_recette):
        super().__init__(hotes_autorises, hotes_recette)
        self._nom = nom
        self.identite = None
        self._pages = 0

    def ouvrir(self):
        self.identite = ident.ouvrir(self._nom)
        self.identite.verifier_etat()
        self.identite.debut_visite()
        super().ouvrir()
        self._session.headers.update({"Cookie": f"visiteur={self._nom}"})

    def lire(self, adresse, conditionnel=None):
        if not adresse.endswith("/robots.txt"):
            self._pages += 1
        return super().lire(adresse, conditionnel)

    def fermer(self):
        try:
            super().fermer()
        finally:
            if self.identite is not None:
                try:
                    self.identite.fin_visite(pages=self._pages)
                finally:
                    self.identite.liberer()
                    self.identite = None


@pytest.fixture(autouse=True)
def navigateur_factice(tmp_path, monkeypatch):
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    monkeypatch.setattr(partagee, "EN_FILS", True)
    monkeypatch.setattr(partagee, "ATTENTE_FILE_S", 0.02)
    # Pas de durée de lecture humaine (1,5 s au moins par page) ni de retours aléatoires à la liste : le test en
    # dépend sinon (durée, nombre de requêtes d'une visite).
    monkeypatch.setattr(
        partagee, "LECTURE_PARTAGEE", LectureHumaine(duree_s=(0.0, 0.0, 0.0), p_retour=0.0, p_revoir=0.0)
    )

    def construire(nom, recette, reglages, identite=None, defis=None):
        return MoteurIdentiteFactice(identite, reglages.hotes_autorises, tuple(recette.hotes))

    monkeypatch.setattr(moteurs, "construire_moteur", construire)


@pytest.fixture
def racine(tmp_path) -> Path:
    return tmp_path / "identites"


RECETTE_MINIMALE = (
    "recette: 1\nnom: essai\nhotes: [127.0.0.1]\ndepart: [{url: 'http://127.0.0.1:1/a', type: p}]\n"
    "pages: {p: {url: '^/a$'}}\n"
)
ARRET = 1  # une récolte arrêtée sur alerte ou interrompue rend le code 1 (cli._code)
RYTHME = ("--pages-visite", "1", "--ecart", "0.001", "--plage", "0-24")


def commande(action: str, tmp_path: Path, *options: str) -> list[str]:
    cible = [str(tmp_path / "recette.yaml")] if action == "lancer" else ["annonces"]
    return ["recolte", action, *cible, "--sortie", str(tmp_path / "sortie"), *options]


def recolter(tmp_path, site, identites, *options, extra="", rythme=RYTHME) -> int:
    (tmp_path / "recette.yaml").write_text(site.recette(extra=extra), encoding="utf-8")
    ligne = ("--moteur", "navigateur", "--identites", identites, "--robots", *rythme, *options)
    return cli.main(commande("lancer", tmp_path, *ligne))


def reprendre(tmp_path, *options, rythme=RYTHME) -> int:
    return cli.main(commande("reprendre", tmp_path, *rythme, *options))


def resume(tmp_path, passe: int = 1) -> dict:
    return json.loads((tmp_path / "sortie" / f"passe-{passe:03d}" / "resume.json").read_text(encoding="utf-8"))


def etat_identite(racine, nom) -> dict:
    return json.loads((racine / nom / "identite.json").read_text(encoding="utf-8"))


def verifier_aucune_page_apres_bannissement(site) -> None:
    """La garantie centrale : un visiteur banni ne redemande RIEN ensuite (ni page, ni robots.txt)."""
    for visiteur in site.visiteurs_bannis:
        assert site.requetes_apres_bannissement(visiteur) == [], visiteur


def visiteurs_servis(site) -> set[str]:
    # Les visiteurs sont les identités. robots.txt est lu par le lecteur à part, sans cookie : « (anonyme) », jamais une
    # identité (c'est voulu : le site ne peut pas lier cette lecture à une identité).
    return {visiteur for visiteur, _chemin, statut in site.journal_visiteurs if statut == 200 and visiteur != ANONYME}


@pytest.fixture
def site():
    with SiteFactice(annonces=12, par_page=5, bannir_apres=1) as s:
        yield s


# ── Une identité bannie est remplacée, jusqu'à la fin de la récolte ───────────────────────────────


def test_chaque_identite_bannie_est_remplacee_et_la_recolte_va_au_bout(tmp_path, site, racine):
    """Le site ne laisse lire qu'une page par visiteur : 15 pages (3 listes, 12 fiches) demandent 15 identités, la
    première puis 14 neuves. Chaque bannie est remplacée, aucune ne redemande rien, la récolte est complète."""
    assert recolter(tmp_path, site, "ident-a", "--renouveler", "20") == 0
    r = resume(tmp_path)
    assert r["pages"]["faites"] == site.nombre_de_pages_a_lire == 15 and r["enregistrements"] == {"annonces": 12}
    assert (tmp_path / "sortie" / "passe-001" / "annonces.jsonl").read_text().count("\n") == 12  # complétude 100 %
    # le nombre d'identités consommées est exact, et le même partout : l'état, le résumé, les dossiers, le site
    nouvelles = r["renouvellement"]["creees"]
    assert len(nouvelles) == 14 and r["renouvellement"]["utilise"] == 14 and r["renouvellement"]["max"] == 20
    assert len(r["identites"]) == 15 == len(visiteurs_servis(site))
    assert sorted(r["identites"]) == sorted(["ident-a", *nouvelles])
    assert sorted(p.name for p in racine.iterdir() if p.is_dir()) == sorted(r["identites"])
    # 14 bannies (chacune a lu sa page puis a été refusée à la visite suivante), la dernière a fini la récolte
    assert sorted(r["renouvellement"]["bannies"]) == sorted(set(r["identites"]) - {nouvelles[-1]})
    assert site.visiteurs_bannis == {v for v in visiteurs_servis(site) if v != nouvelles[-1]} | set()
    assert etat_identite(racine, nouvelles[-1])["etat"] == "ok"
    verifier_aucune_page_apres_bannissement(site)
    assert all(site.pages_lues_par(nom) == 1 for nom in r["identites"])


def test_le_chaine_des_remplacements_est_notee(tmp_path, site):
    assert (
        recolter(tmp_path, site, "ident-a", "--renouveler", "20", extra="renouvellement:\n  max: 1\n  prefixe: neuve")
        == 0
    )
    r = resume(tmp_path)
    assert r["renouvellement"]["max"] == 20  # la ligne de commande l'emporte sur la recette
    assert r["identites"]["ident-a"]["etat"] == "banni" and r["identites"]["ident-a"]["remplacee_par"] == "neuve-1"
    assert r["identites"]["neuve-1"]["origine"] == "renouvelee" and r["identites"]["neuve-1"]["remplace"] == "ident-a"
    assert r["identites"]["ident-a"]["origine"] == "initiale" and r["identites"]["ident-a"]["usure"]["alertes"] == 1
    assert r["identites"]["neuve-2"]["remplace"] == "neuve-1"


def test_deux_identites_en_parallele_aucune_page_apres_bannissement(tmp_path, racine):
    with SiteFactice(annonces=12, par_page=5, bannir_apres=3) as site:
        assert recolter(tmp_path, site, "ident-a,ident-b", "--renouveler", "8") == 0
        r = resume(tmp_path)
        assert r["pages"]["faites"] == 15 and r["enregistrements"] == {"annonces": 12}
        creees = r["renouvellement"]["creees"]
        assert r["renouvellement"]["utilise"] == len(creees) <= 8
        assert len(r["identites"]) == 2 + len(creees) == len(visiteurs_servis(site))
        assert site.visiteurs_bannis == set(r["renouvellement"]["bannies"])
        verifier_aucune_page_apres_bannissement(site)


def test_une_identite_neuve_est_neuve_et_la_bannie_n_est_pas_effacee(tmp_path, site, racine):
    assert recolter(tmp_path, site, "ident-a", "--renouveler", "3") == ARRET  # budget épuisé : arrêt propre
    r = resume(tmp_path)
    graines = [etat_identite(racine, nom)["graine"] for nom in r["identites"]]
    assert len(set(graines)) == len(graines) == 4  # une graine neuve à chaque fois
    for nom in r["renouvellement"]["creees"]:
        contenu = sorted(p.name for p in (racine / nom).iterdir())
        assert "proxy.json" not in contenu  # aucun proxy par défaut
        assert sorted(p.name for p in (racine / nom / "chrome").iterdir()) == [gestionnaire.MARQUEUR_PROFIL]
        assert json.loads((racine / nom / "chrome" / gestionnaire.MARQUEUR_PROFIL).read_text())["nom"] == nom
        assert site.pages_lues_par(nom) == 1  # une seule page servie par visiteur : aucune page de l'ancienne reprise
    # la première, bannie, est toujours là, avec son profil et son journal de visites
    assert etat_identite(racine, "ident-a")["etat"] == "banni"
    assert (racine / "ident-a" / "chrome").is_dir() and (racine / "ident-a" / "visites.jsonl").is_file()


# ── Le budget est une borne ───────────────────────────────────────────────────────────────────────


def test_le_budget_est_respecte_au_dela_arret_propre_avec_le_motif(tmp_path, site, racine, capsys):
    assert recolter(tmp_path, site, "ident-a", "--renouveler", "3") == ARRET
    r = resume(tmp_path)
    assert r["statut"] == "arretee" and r["arret"]["signe"] == "identites"
    assert "budget de renouvellement épuisé (3 sur 3)" in r["arret"]["detail"]
    assert r["renouvellement"]["utilise"] == 3 and len(r["identites"]) == 4  # 1 initiale + 3 neuves, pas une de plus
    assert r["renouvellement"]["refus"][-1]["motif"] == "budget de renouvellement épuisé (3 sur 3)"
    assert r["pages"]["faites"] == 4 and sorted(r["renouvellement"]["bannies"]) == sorted(r["identites"])
    assert len(list(racine.iterdir())) == 4
    verifier_aucune_page_apres_bannissement(site)
    assert "budget de renouvellement épuisé" in capsys.readouterr().out


def test_sans_renouvellement_une_identite_bannie_reste_perdue(tmp_path, site, racine):
    assert recolter(tmp_path, site, "ident-a") == ARRET
    r = resume(tmp_path)
    assert r["statut"] == "arretee" and "toutes les identités sont bannies (ident-a)" in r["arret"]["detail"]
    assert list(r["identites"]) == ["ident-a"] and r["renouvellement"]["utilise"] == 0
    verifier_aucune_page_apres_bannissement(site)


def test_renouveler_zero_est_aucun_renouvellement(tmp_path, site, racine):
    assert recolter(tmp_path, site, "ident-a", "--renouveler", "0") == ARRET
    assert list(resume(tmp_path)["identites"]) == ["ident-a"]


def test_le_budget_vient_de_la_recette_sans_option(tmp_path, site, racine):
    extra = "renouvellement:\n  max: 2\n  prefixe: essai"
    assert recolter(tmp_path, site, "ident-a", extra=extra) == ARRET
    r = resume(tmp_path)
    assert r["renouvellement"]["creees"] == ["essai-1", "essai-2"] and r["renouvellement"]["max"] == 2


def test_le_prefixe_par_defaut_vient_de_la_recette(tmp_path, site, racine):
    assert recolter(tmp_path, site, "ident-a", "--renouveler", "1") == ARRET
    assert resume(tmp_path)["renouvellement"]["creees"] == ["annonces-r-1"]


def test_un_nom_deja_pris_n_est_jamais_reutilise(tmp_path, site, racine):
    """Un dossier d'identité qui existe déjà (d'une autre récolte, ou resté d'une coupure) n'est ni repris ni écrasé."""
    ident.ouvrir("neuve-1").liberer()
    ident.retirer("neuve-1", "usure d'une autre récolte")
    assert (
        recolter(tmp_path, site, "ident-a", "--renouveler", "2", extra="renouvellement:\n  max: 2\n  prefixe: neuve")
        == ARRET
    )
    assert resume(tmp_path)["renouvellement"]["creees"] == ["neuve-2", "neuve-3"]
    assert etat_identite(racine, "neuve-1")["etat"] == "retiree"


# ── Retrait avant le bannissement ─────────────────────────────────────────────────────────────────


def test_une_identite_usee_est_retiree_avant_le_bannissement_et_remplacee(tmp_path, racine):
    with SiteFactice(annonces=12, par_page=5, bannir_apres=100) as site:
        assert recolter(tmp_path, site, "ident-a", "--renouveler", "10", "--seuil-usure", "0.25") == 0
        r = resume(tmp_path)
        assert r["pages"]["faites"] == 15 and r["enregistrements"] == {"annonces": 12}
        assert site.visiteurs_bannis == set() and r["renouvellement"]["bannies"] == []
        retirees = r["renouvellement"]["retirees"]
        assert retirees and len(retirees) == r["renouvellement"]["utilise"] == len(r["identites"]) - 1
        assert r["renouvellement"]["seuil_usure"] == 0.25
        for nom in retirees:
            donnees = etat_identite(racine, nom)
            assert donnees["etat"] == "retiree" and donnees["raison"].startswith("usure : score ")
            assert r["identites"][nom]["usure"]["score"] >= 0.25 and (racine / nom / "chrome").is_dir()
        # aucune retirée n'a servi après son retrait : sa dernière visite précède la date du retrait
        for nom in retirees:
            visites = [json.loads(ligne) for ligne in (racine / nom / "visites.jsonl").read_text().splitlines()]
            assert visites and all(v["fin"] <= etat_identite(racine, nom)["retiree_le"] for v in visites)


def test_une_identite_usee_sans_budget_est_retiree_et_la_recolte_s_arrete(tmp_path, racine):
    with SiteFactice(annonces=12, par_page=5, bannir_apres=100) as site:
        assert recolter(tmp_path, site, "ident-a", "--seuil-usure", "0.25") == ARRET
        r = resume(tmp_path)
        assert r["statut"] == "arretee" and "bannies ou retirées" in r["arret"]["detail"]
        assert r["identites"]["ident-a"]["etat"] == "retiree" and site.visiteurs_bannis == set()


# ── Les proxys ────────────────────────────────────────────────────────────────────────────────────


def ecrire_reserve(racine: Path, fichier: str, serveur: str, utilisateur: str, mode: int = 0o600) -> None:
    dossier = racine / "proxys"
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / fichier
    descripteur = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(descripteur, "w", encoding="utf-8") as f:
        json.dump({"serveur": serveur, "utilisateur": utilisateur, "mot_de_passe": "mdp-" + utilisateur}, f)
    chemin.chmod(mode)


def sortie_de(racine, nom):
    proxy = ident.lire_proxy(nom)
    return None if proxy is None else ident.cle_proxy(proxy)


def test_jamais_deux_identites_sur_le_meme_proxy(tmp_path, site, racine):
    ecrire_proxy(racine, "ident-a", "http://127.0.0.1:3128", "client-1", "mdp-client-1")
    ecrire_reserve(racine, "p1.json", "http://127.0.0.1:3128", "client-1")  # celui de ident-a : déjà pris, sauté
    ecrire_reserve(racine, "p2.json", "http://127.0.0.1:3128", "client-2")
    ecrire_reserve(racine, "p3.json", "http://127.0.0.1:3129", "client-3")
    extra = "renouvellement:\n  max: 5\n  prefixe: neuve\n  proxys: [p1.json, p2.json, p3.json]"
    assert recolter(tmp_path, site, "ident-a", extra=extra) == ARRET
    r = resume(tmp_path)
    assert r["renouvellement"]["creees"] == ["neuve-1", "neuve-2"]  # la réserve n'a que deux proxys libres
    sorties = [sortie_de(racine, nom) for nom in r["identites"]]
    assert None not in sorties and len(set(sorties)) == len(sorties) == 3
    assert [sortie_de(racine, "neuve-1")[2], sortie_de(racine, "neuve-2")[2]] == ["client-2", "client-3"]
    motif = r["renouvellement"]["refus"][-1]["motif"]
    assert "plus aucun proxy non utilisé" in motif and "plus aucun proxy non utilisé" in r["arret"]["detail"]
    assert r["identites"]["neuve-1"]["proxy"] == "http://***:***@127.0.0.1:3128"  # le masque, jamais les identifiants
    assert (racine / "neuve-1" / "proxy.json").stat().st_mode & 0o777 == 0o600
    assert "mdp-client" not in json.dumps(r)
    verifier_aucune_page_apres_bannissement(site)


def test_une_identite_neuve_n_herite_pas_du_proxy_d_une_bannie_meme_hors_reserve(tmp_path, racine):
    """Le proxy d'une identité bannie (même tombée) reste « utilisé » : la neuve en prend un autre."""
    ecrire_proxy(racine, "ident-a", "http://127.0.0.1:3128", "client-1", "mdp")
    ecrire_reserve(racine, "p1.json", "http://127.0.0.1:3128", "client-1")
    ecrire_reserve(racine, "p2.json", "http://127.0.0.1:3128", "client-2")
    politique = Politique(max=3, prefixe="neuve", proxys=("p1.json", "p2.json"))
    recette = lire_texte(RECETTE_MINIMALE)
    ouverte = ident.ouvrir("ident-a")
    ouverte.marquer("banni", "403")
    ouverte.liberer()
    neuve = creer_identite_neuve(politique, recette, ["ident-a"])
    assert neuve.nom == "neuve-1" and ident.cle_proxy(neuve.proxy)[2] == "client-2"


def test_sans_reserve_sur_un_site_qui_n_est_pas_local_une_neuve_serait_sans_proxy_refusee(racine):
    recette = lire_texte(
        "recette: 1\nnom: essai\nautorisation: périmètre de test autorisé\nhotes: [annonces.exemple.org]\n"
        "depart: [{url: 'http://annonces.exemple.org/a', type: p}]\npages: {p: {url: '^/a$'}}\n"
    )
    ident.ouvrir("ident-a").liberer()  # sans proxy : sort par l'adresse du poste
    with pytest.raises(gestionnaire.RenouvellementImpossible, match="pas de proxy pour une identité neuve"):
        creer_identite_neuve(Politique(max=1, prefixe="neuve"), recette, ["ident-a"])
    assert [p.name for p in racine.iterdir()] == ["ident-a"]  # rien n'a été créé
    ouverte = ident.ouvrir("ident-a", maintenant=True)
    ouverte.marquer("banni", "403")  # une fois tombée, elle ne sort plus : la neuve peut être la seule sans proxy
    ouverte.liberer()
    assert creer_identite_neuve(Politique(max=1, prefixe="neuve"), recette, ["ident-a"]).nom == "neuve-1"


def test_la_reserve_est_controlee_avant_toute_requete(tmp_path, site, racine):
    extra = "renouvellement:\n  max: 2\n  proxys: [absent.json]"
    assert recolter(tmp_path, site, "ident-a", extra=extra) == 2
    assert site.journal_visiteurs == [] and site.requetes == []
    ecrire_reserve(racine, "p1.json", "http://127.0.0.1:3128", "client-1", mode=0o644)
    assert recolter(tmp_path, site, "ident-a", extra=extra.replace("absent", "p1")) == 2
    assert site.requetes == []
    ecrire_reserve(racine, "p1.json", "http://127.0.0.1:3128", "client-1")
    ecrire_reserve(racine, "p2.json", "socks5://127.0.0.1:3128", "client-1")  # même serveur, même utilisateur
    with pytest.raises(PartageRefuse, match="même serveur et le même utilisateur"):
        controler_reserve(Politique(max=2, proxys=("p1.json", "p2.json")))
    controler_reserve(Politique(max=0, proxys=("absent.json",)))  # rien ne sera renouvelé : sans effet


# ── Reprise d'une récolte coupée pendant un renouvellement ────────────────────────────────────────


class Coupure(KeyboardInterrupt):
    pass


def test_reprise_coupee_avant_la_creation_de_la_neuve(tmp_path, site, racine, monkeypatch):
    """Ctrl-C entre le bannissement et la création de la remplaçante : la reprise la crée (rien n'était compté)."""
    original = gestionnaire.creer_identite_neuve
    monkeypatch.setattr(gestionnaire, "creer_identite_neuve", lambda *a, **k: (_ for _ in ()).throw(Coupure()))
    assert recolter(tmp_path, site, "ident-a", "--renouveler", "20") == 1
    assert resume(tmp_path)["statut"] == "interrompue" and list(resume(tmp_path)["identites"]) == ["ident-a"]
    assert etat_identite(racine, "ident-a")["etat"] == "banni"
    pages_vues = site.pages_lues_par("ident-a")
    monkeypatch.setattr(gestionnaire, "creer_identite_neuve", original)
    assert reprendre(tmp_path) == 0  # la politique (budget 20) est celle de la passe : pas d'option à redonner
    r = resume(tmp_path)
    assert r["pages"]["faites"] == 15 and r["enregistrements"] == {"annonces": 12}
    assert r["renouvellement"]["utilise"] == 14 and r["renouvellement"]["max"] == 20
    assert r["identites"]["ident-a"]["remplacee_par"] == "annonces-r-1"
    assert site.pages_lues_par("ident-a") == pages_vues  # la bannie n'a plus rien lu
    verifier_aucune_page_apres_bannissement(site)
    assert len(r["identites"]) == 15 == len(visiteurs_servis(site))


def test_reprise_coupee_apres_la_creation_de_la_neuve_le_budget_n_est_pas_compte_deux_fois(
    tmp_path, site, racine, monkeypatch
):
    """Ctrl-C juste après la création (noté dans l'état) et avant le départ de la neuve : la reprise la retrouve, ne
    la refait pas, et ne la compte pas une seconde fois."""

    original_init = gestionnaire.Renouveleur.__init__

    def init(self, *args, **kwargs):  # la tâche de la neuve ne part jamais : coupure juste après sa création
        original_init(self, *args, **kwargs)
        self._fabrique = lambda identite: (_ for _ in ()).throw(Coupure())

    monkeypatch.setattr(gestionnaire.Renouveleur, "__init__", init)
    assert recolter(tmp_path, site, "ident-a", "--renouveler", "3") == 1
    r = resume(tmp_path)
    assert r["statut"] == "interrompue" and sorted(r["identites"]) == ["annonces-r-1", "ident-a"]
    assert r["renouvellement"]["utilise"] == 1 and etat_identite(racine, "annonces-r-1")["etat"] == "ok"
    monkeypatch.setattr(gestionnaire.Renouveleur, "__init__", original_init)
    assert reprendre(tmp_path) == ARRET  # le budget de 3 est celui de toute la récolte : 1 déjà pris + 2 = arrêt
    r = resume(tmp_path)
    assert r["renouvellement"]["utilise"] == 3 and r["renouvellement"]["creees"] == [
        "annonces-r-1",
        "annonces-r-2",
        "annonces-r-3",
    ]
    assert "budget de renouvellement épuisé (3 sur 3)" in r["arret"]["detail"]
    assert len(r["identites"]) == 4 and r["pages"]["faites"] == 4
    verifier_aucune_page_apres_bannissement(site)


def test_la_reprise_sans_identite_utilisable_ni_budget_est_refusee(tmp_path, site, racine, capsys):
    assert recolter(tmp_path, site, "ident-a") == ARRET
    capsys.readouterr()
    assert reprendre(tmp_path) == 2
    assert "toutes les identités sont bannies ou retirées (ident-a)" in capsys.readouterr().err
    assert site.pages_lues_par("ident-a") == 1
    assert reprendre(tmp_path, "--renouveler", "1") == ARRET  # avec un budget, la reprise crée une neuve
    r = resume(tmp_path)
    assert r["renouvellement"]["creees"] == ["annonces-r-1"] and r["renouvellement"]["max"] == 1


# ── Les commandes ─────────────────────────────────────────────────────────────────────────────────


def test_renouveler_sans_identites_est_refuse(tmp_path, site, capsys):
    (tmp_path / "recette.yaml").write_text(site.recette(), encoding="utf-8")
    for option in (["--renouveler", "2"], ["--seuil-usure", "50"]):
        code = cli.main(commande("lancer", tmp_path, "--moteur", "http", *option))
        assert code == 2 and "ne va qu'avec `--identites`" in capsys.readouterr().err
    assert site.requetes == []


@pytest.mark.parametrize(
    ("option", "valeur"), [("--renouveler", "-1"), ("--seuil-usure", "0"), ("--seuil-usure", "-3")]
)
def test_valeurs_invalides_refusees_avant_toute_requete(tmp_path, site, capsys, option, valeur):
    assert recolter(tmp_path, site, "ident-a", option, valeur) == 2
    assert "Refus" in capsys.readouterr().err and site.requetes == []


def test_l_etat_dit_les_identites_creees_retirees_bannies_et_leur_score(tmp_path, site, racine, capsys):
    assert recolter(tmp_path, site, "ident-a", "--renouveler", "2") == ARRET
    capsys.readouterr()
    sortie = str(tmp_path / "sortie")
    assert cli.main(["recolte", "etat", "annonces", "--sortie", sortie]) == 0
    texte = capsys.readouterr().out
    ligne = next(ligne for ligne in texte.splitlines() if ligne.startswith("  renouvellement :"))
    assert "2 sur 2 · créées annonces-r-1, annonces-r-2 · retirées aucune · bannies " in ligne
    assert all(nom in ligne.split("bannies ")[1] for nom in ("ident-a", "annonces-r-1", "annonces-r-2"))
    assert "usure 25" in texte and "neuve (remplace ident-a)" in texte and "remplacée par annonces-r-1" in texte
    assert "annonces-r-2 non remplacée : budget de renouvellement épuisé (2 sur 2)" in texte
    assert cli.main(["recolte", "etat", "annonces", "--json", "--sortie", sortie]) == 0
    partage = json.loads(capsys.readouterr().out)["partage"]
    par_nom = {i["nom"]: i for i in partage["identites"]}
    assert 25 <= par_nom["ident-a"]["usure"]["score"] < 26 and par_nom["ident-a"]["etat"] == "banni"  # 1 alerte + pages
    assert partage["renouvellement"]["creees"] == ["annonces-r-1", "annonces-r-2"]


# ── La recette ────────────────────────────────────────────────────────────────────────────────────

BASE = RECETTE_MINIMALE


@pytest.mark.parametrize(
    "bloc",
    [
        "renouvellement: {max: -1}",
        "renouvellement: {}",
        "renouvellement: {max: 2, prefixe: 'Majuscule'}",
        "renouvellement: {max: 2, prefixe: 'a_b'}",
        "renouvellement: {max: 2, proxys: ['../secret.json']}",
        "renouvellement: {max: 2, proxys: ['/etc/passwd']}",
        "renouvellement: {max: 2, proxys: [p1.json, p1.json]}",
        "renouvellement: {max: 2, seuil_usure: 0}",
        "renouvellement: {max: 2, inconnue: 1}",
    ],
)
def test_la_cle_renouvellement_est_controlee(bloc):
    with pytest.raises(RecetteInvalide):
        lire_texte(BASE + bloc + "\n")


def test_la_cle_renouvellement_est_lue_et_la_politique_se_compose():
    recette = lire_texte(BASE + "renouvellement: {max: 4, prefixe: neuve, proxys: [p1.json], seuil_usure: 60}\n")
    assert politique_de(recette) == Politique(max=4, prefixe="neuve", proxys=("p1.json",), seuil_usure=60)
    assert politique_de(recette, renouveler=1, seuil_usure=5).max == 1
    gardee = politique_de(recette, renouveler=9).donnees()
    assert politique_de(recette, gardee=gardee) == politique_de(recette, renouveler=9)  # une reprise la retrouve
    sans = politique_de(lire_texte(BASE))
    assert sans.max == 0 and sans.prefixe == "essai-r" and sans.seuil_usure == 100.0


# ── Le superviseur ────────────────────────────────────────────────────────────────────────────────


def test_le_superviseur_lance_la_remplacante_d_une_tombee_et_d_elle_seule():
    lancees: list[str] = []
    remplacements: list[tuple[str, str]] = []

    def tache(fin):
        return lambda: lancees.append(fin) or fin

    def remplacer(nom, fin):
        remplacements.append((nom, fin))
        return (f"{nom}-bis", tache("fini")) if nom == "a" else None

    fins = gestionnaire.superviser(
        {"a": tache("bannie"), "b": tache("fini"), "c": tache("retiree")}, en_fils=True, remplacer=remplacer
    )
    assert fins == {"a": "bannie", "b": "fini", "c": "retiree", "a-bis": "fini"}
    assert sorted(remplacements) == [("a", "bannie"), ("c", "retiree")]  # jamais pour une identité qui a fini
    assert sorted(lancees) == ["bannie", "fini", "fini", "retiree"]


def test_une_erreur_du_renouvellement_n_arrete_pas_les_autres_identites():
    fin_de_b = threading.Event()

    def b():
        fin_de_b.wait(5)
        return "fini"

    def remplacer(nom, fin):
        fin_de_b.set()
        raise OSError("disque plein")

    fins = gestionnaire.superviser({"a": lambda: "bannie", "b": b}, en_fils=True, remplacer=remplacer)
    assert fins["b"] == "fini" and fins["a"] == "bannie"
    assert fins["remplacement de a"] == "erreur : OSError: disque plein"


# ── robots.txt : une seule lecture, jamais par une identité ───────────────────────────────────────


def test_robots_txt_une_seule_lecture_pour_toutes_les_identites_et_jamais_par_l_une_d_elles(tmp_path, site, racine):
    """Quinze identités se succèdent : robots.txt est lu UNE fois (au lancement, par le lecteur à part ; le cache
    disque sert les visites de chaque processus), sans cookie ni identité : « (anonyme) ». Le compte rendu le dit."""
    assert recolter(tmp_path, site, "ident-a,ident-b", "--renouveler", "20") == 0
    r = resume(tmp_path)
    assert len(r["identites"]) >= 3  # plusieurs identités ont travaillé
    assert site.requetes.count("/robots.txt") == 1
    assert {v for v, chemin, _ in site.journal_visiteurs if chemin == "/robots.txt"} == {ANONYME}
    origine = r["robots"]  # une seule origine : son compte rendu
    assert origine["lecture"] == "réseau" and origine["sortie"] == "direct" and origine["lu_le"]


def test_proxy_robots_refuse_s_il_est_celui_d_une_identite_ou_de_la_reserve(tmp_path, site, racine, capsys):
    """Le proxy « robots » ne peut pas être un proxy déjà donné à une identité (`proxy.json`) ni à la réserve des
    identités neuves : refus (code 2) avant toute requête, au lancement."""
    ecrire_proxy(racine, "ident-a", "http://127.0.0.1:3128", "client-1", "mdp-1")
    assert recolter(tmp_path, site, "ident-a", "--proxy-robots", "http://127.0.0.1:3128") == 2
    assert "déjà le proxy d'une identité" in capsys.readouterr().err
    assert site.requetes == []
    # un proxy de la réserve des identités neuves, réglé dans la recette
    ecrire_reserve(racine, "p9.json", "http://127.0.0.1:3129", "client-9")
    extra = "renouvellement:\n  max: 2\n  proxys: [p9.json]\nrobots: {proxy: 'http://127.0.0.1:3129'}"
    assert recolter(tmp_path, site, "ident-a", "--renouveler", "2", extra=extra) == 2
    assert "déjà le proxy d'une identité" in capsys.readouterr().err
    assert site.requetes == []


def test_le_resume_final_d_une_recolte_partagee_donne_la_duree_totale(tmp_path, monkeypatch, capsys):
    """Le résumé final affichait la durée de la dernière visite (`durée 0.0 s`), pas celle de la récolte : ici 3 pages
    d'une seconde chacune, une identité par page, donc au moins 3 s au total et moins de 3 s pour la dernière visite."""
    import re

    monkeypatch.setattr(
        partagee, "LECTURE_PARTAGEE", LectureHumaine(duree_s=(1.0, 1.0, 1.0), p_retour=0.0, p_revoir=0.0)
    )
    with SiteFactice(annonces=2, par_page=5, bannir_apres=1) as petit:
        assert recolter(tmp_path, petit, "ident-a", "--renouveler", "5") == 0
    sortie = capsys.readouterr()
    durees = re.findall(r"durée (\d+\.\d) s", sortie.out + sortie.err)
    assert durees and float(durees[-1]) >= 2.5, durees
