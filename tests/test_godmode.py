"""`--godmode` : lève les garde-fous CONFIGURABLES (robots.txt, ligne `autorisation`, périmètre, rythme,
plafonds de débit et de volume, abandons mous de la sentinelle) et ne touche JAMAIS aux lignes dures : aucun solveur de
CAPTCHA, aucune forge de jeton (règle : aucun solveur de CAPTCHA ni forge de jeton), arrêt sur un vrai défi, un
refus ou un bannissement. Faux moteur et faux site local : aucune requête vers un hôte réel."""

from __future__ import annotations

import ast
import json
import random
from pathlib import Path

import pytest
from faux_robots import lecteur_factice
from site_factice import SiteFactice

from wisp import cli
from wisp.etat import Etat
from wisp.godmode import AVERTISSEMENT, neutraliser_recette, reglages_ouverts
from wisp.parcours import Options, Parcours, RefusParcours, Reponse
from wisp.perimetre import DestinationRefusee, verifier_url
from wisp.recettes import RecetteInvalide, lire_texte
from wisp.reglage_defis import defis_effectifs
from wisp.reglages import Reglages
from wisp.rythme import Rythme, rythme_de
from wisp.sentinelle import ECHECS_MAX, NON_CONFORMES_MAX, Sentinelle

TOUT_INTERDIT = "User-agent: *\nDisallow: /\n"
DEFI = (
    '<html><body><div class="cf-turnstile"></div>'
    '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script></body></html>'
)

MODELE = """
recette: 1
nom: essai
{autorisation}
hotes: [exemple.fr]
depart: [{{url: 'http://exemple.fr/liste', type: liste}}]
{extra}
pages:
  liste:
    url: '^/liste$'
    suivre: [{{liens: 'a.f', vers: fiche}}]
  fiche:
    url: '^/f/\\d+$'
    requis: h1
    enregistrements:
      - collection: fiches
        cle: [id]
        champs: {{id: {{adresse_page: true}}, titre: h1}}
"""
AUTORISATION = "autorisation: accord écrit de Exemple SA le 01/01/2026"


def texte(extra: str = "", autorisation: str = AUTORISATION) -> str:
    return MODELE.format(autorisation=autorisation, extra=extra)


class FauxMoteur:
    """Une liste de `n` fiches ; `sans_titre` : fiches sans leur `h1` requis ; `defi_a` : la fiche qui sert un défi."""

    nom = "factice"

    def __init__(self, n: int = 8, sans_titre: bool = False, defi_a: int | None = None) -> None:
        self.n, self.sans_titre, self.defi_a = n, sans_titre, defi_a
        self.demandees: list[str] = []
        self.resoudre_defis_appele = False  # aucun solveur : ce faux moteur le détecterait

    def ouvrir(self) -> None:
        pass

    def fermer(self) -> None:
        pass

    def relire(self):
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def lire(self, adresse: str) -> Reponse:
        assert not adresse.endswith("/robots.txt")
        self.demandees.append(adresse)
        if "/f/" in adresse:
            numero = int(adresse.rsplit("/", 1)[1])
            if numero == self.defi_a:
                return Reponse(200, adresse, DEFI, 1.0)
            corps = (
                "<html><body><p>rien</p></body></html>" if self.sans_titre else "<html><body><h1>T</h1></body></html>"
            )
            return Reponse(200, adresse, corps, 1.0)
        liens = "".join(f'<a class="f" href="http://exemple.fr/f/{i}">x</a>' for i in range(1, self.n + 1))
        return Reponse(200, adresse, f"<html><body>{liens}</body></html>", 1.0)

    def lire_borne(self, adresse: str, octets: int) -> Reponse:
        return self.lire(adresse)


def parcourir(tmp_path: Path, brut: str, moteur: FauxMoteur, options: Options, **kw):
    ecran: list[str] = []
    dormis: list[float] = []
    parcours = Parcours(
        lire_texte(brut, sans_autorisation=options.godmode), brut, "essai.yaml", moteur, tmp_path / "recolte", options,
        ecran=ecran.append, dormir=dormis.append, alea=random.Random(1), **kw,
    )  # fmt: skip
    return parcours, ecran, dormis


# ── robots.txt ────────────────────────────────────────────────────────────
def test_godmode_ignore_robots_meme_quand_la_recette_dit_respecter(tmp_path):
    lues: list[str] = []
    robots = lecteur_factice(["exemple.fr"], {"exemple.fr": TOUT_INTERDIT}, tmp_path, lues)
    parcours, _, _ = parcourir(
        tmp_path, texte("robots:\n  respecter: true\n"), FauxMoteur(3), Options(godmode=True), lecteur_robots=robots
    )
    bilan = parcours.lancer()
    assert bilan.code == 0 and bilan.resume["pages"]["faites"] == 4
    assert lues == []  # robots.txt n'est même pas lu
    assert parcours.options.respecter_robots is False


def test_sans_godmode_la_recette_qui_demande_robots_est_refusee(tmp_path):
    robots = lecteur_factice(["exemple.fr"], {"exemple.fr": TOUT_INTERDIT}, tmp_path)
    parcours, _, _ = parcourir(
        tmp_path, texte("robots:\n  respecter: true\n"), FauxMoteur(3), Options(), lecteur_robots=robots
    )
    with pytest.raises(RefusParcours, match="robots.txt interdit"):
        parcours.lancer()


def test_godmode_l_emporte_sur_l_option_robots_de_la_ligne(tmp_path):
    lues: list[str] = []
    robots = lecteur_factice(["exemple.fr"], {"exemple.fr": TOUT_INTERDIT}, tmp_path, lues)
    parcours, _, _ = parcourir(
        tmp_path, texte(), FauxMoteur(3), Options(godmode=True, respecter_robots=True), lecteur_robots=robots
    )
    assert parcours.lancer().code == 0 and lues == []


# ── périmètre et autorisation ─────────────────────────────────────────────
def test_godmode_n_exige_aucune_ligne_autorisation(tmp_path):
    sans = texte(autorisation="")
    with pytest.raises(RecetteInvalide, match="autorisation obligatoire"):
        lire_texte(sans)
    assert lire_texte(sans, sans_autorisation=True).autorisation is None
    # sans godmode : refus avant toute requête ; avec : plus de refus, et le contrôle de départ dit pourquoi
    refuse = Parcours(lire_texte(sans, sans_autorisation=True), sans, "e.yaml", FauxMoteur(), tmp_path / "a", Options())
    with pytest.raises(RefusParcours, match="autorisation obligatoire"):
        refuse.verifier_avant_lancer()
    permis, ecran, _ = parcourir(tmp_path, sans, FauxMoteur(), Options(godmode=True))
    permis.verifier_avant_lancer()
    assert permis.lancer().code == 0
    assert "godmode : limites techniques levées, pas le droit" in " ".join(ecran)


def test_godmode_ouvre_le_verrou_d_hotes():
    etroit = Reglages(hotes_autorises=("seul.test",))
    with pytest.raises(DestinationRefusee):
        verifier_url("https://quelconque.example/x", etroit.hotes_autorises)
    assert verifier_url("https://quelconque.example/x", reglages_ouverts(etroit).hotes_autorises)


# ── débit, rythme, volume ─────────────────────────────────────────────────
LENT = "rythme: {delai_s: [1, 2, 3], pages_par_heure_max: 5}\nbornes: {pages_max: 2, par_type: {fiche: 1}}"


def test_godmode_leve_les_plafonds_de_rythme_et_de_volume():
    recette = lire_texte(texte(LENT))
    assert rythme_de(recette).pages_par_heure_max == 5 and recette.bornes.pages_max == 2
    levee = neutraliser_recette(recette)
    assert rythme_de(levee) == Rythme()  # aucun délai, aucun plafond par heure, aucun Crawl-delay
    assert levee.bornes.pages_max is None and levee.bornes.par_type == {}
    assert neutraliser_recette(levee) == levee  # idempotent
    assert recette.bornes.pages_max == 2  # la recette d'origine n'est jamais touchée


def test_godmode_lit_tout_la_ou_la_recette_borne(tmp_path):
    borne, _, _ = parcourir(tmp_path / "b", texte(LENT), FauxMoteur(8), Options())
    assert borne.lancer().resume["pages"]["faites"] <= 3
    libre, _, dormis = parcourir(tmp_path / "g", texte(LENT), FauxMoteur(8), Options(godmode=True))
    bilan = libre.lancer()
    assert bilan.code == 0 and bilan.resume["pages"]["faites"] == 9
    assert sum(dormis) == 0  # aucune pause entre deux pages


def test_godmode_garde_la_limite_que_l_utilisateur_passe(tmp_path):
    parcours, _, _ = parcourir(tmp_path, texte(LENT), FauxMoteur(8), Options(godmode=True, pages_max=3))
    bilan = parcours.lancer()
    assert bilan.statut == "limitee" and bilan.resume["pages"]["faites"] == 3


# ── abandons mous ─────────────────────────────────────────────────────────
def test_godmode_va_au_bout_malgre_des_pages_sans_leur_selecteur(tmp_path):
    arrete, _, _ = parcourir(tmp_path / "a", texte(), FauxMoteur(8, sans_titre=True), Options())
    assert arrete.lancer().statut == "arretee"
    bout, _, _ = parcourir(tmp_path / "b", texte(), FauxMoteur(8, sans_titre=True), Options(godmode=True))
    bilan = bout.lancer()
    # les 8 fiches sans leur `h1` requis sont des échecs de lecture (comptés), la liste est lue : godmode va au bout
    assert bilan.resume["pages"]["echecs"] == 8 and bilan.resume["pages"]["faites"] == 1


def test_la_sentinelle_mole_ne_coupe_plus_mais_les_signes_durs_restent():
    dur = Sentinelle(["exemple.fr"], abandons_mous=False)
    assert all(dur.noter("fiche", "anormale") is None for _ in range(NON_CONFORMES_MAX + 2))
    assert all(dur.noter("fiche", "echec") is None for _ in range(ECHECS_MAX + 5))
    norme = Sentinelle(["exemple.fr"])
    assert any(norme.noter("fiche", "anormale") for _ in range(NON_CONFORMES_MAX))
    # les lignes dures de la sentinelle ne dépendent pas de godmode
    for statut in (401, 403, 407, 429, 503):
        alerte = dur.examiner(
            type_page="liste", adresse="http://exemple.fr/liste", statut=statut,
            adresse_finale="http://exemple.fr/liste", dans_le_motif=True,
        )  # fmt: skip
        assert alerte is not None and alerte.signe == "statut"
    defi = dur.examiner(
        type_page="liste", adresse="http://exemple.fr/liste", statut=200,
        adresse_finale="http://exemple.fr/liste", dans_le_motif=True, html=DEFI,
    )  # fmt: skip
    assert defi is not None and defi.signe == "defi"
    ailleurs = dur.examiner(
        type_page="liste", adresse="http://exemple.fr/liste", statut=200,
        adresse_finale="http://autre.example/", dans_le_motif=True,
    )  # fmt: skip
    assert ailleurs is not None and ailleurs.signe == "hors_site"


# ── famille 2 : aucun solveur, aucune voie de franchissement ──────────────
def test_godmode_s_arrete_toujours_a_un_vrai_defi(tmp_path):
    moteur = FauxMoteur(8, defi_a=3)
    parcours, _, _ = parcourir(tmp_path, texte(), moteur, Options(godmode=True))
    bilan = parcours.lancer()
    assert bilan.statut == "arretee" and bilan.arret is not None and bilan.arret["signe"] == "defi"
    assert not any(a.endswith(("/f/4", "/f/5")) for a in moteur.demandees)  # rien lu après le défi
    assert moteur.resoudre_defis_appele is False


def test_godmode_ne_change_aucun_reglage_de_defi():
    recette = lire_texte(texte())
    assert defis_effectifs(neutraliser_recette(recette)) == defis_effectifs(recette)
    assert Options(godmode=True).defis is None  # godmode ne pose aucun réglage de défi


def test_la_ligne_de_commande_godmode_laisse_les_defis_comme_ils_etaient(tmp_path):
    with SiteFactice(annonces=4, par_page=2) as site:
        recette = tmp_path / "r.yaml"
        recette.write_text(site.recette(), encoding="utf-8")
        resumes = {}
        for nom, option in (("avant", []), ("avec", ["--godmode"]), ("non", ["--godmode", "--defis", "non"])):
            sortie = tmp_path / nom
            assert cli.main(["recolte", "lancer", str(recette), "--sortie", str(sortie), *option]) == 0
            resumes[nom] = json.loads((sortie / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    assert resumes["avec"]["defis"] == resumes["avant"]["defis"]  # godmode n'allume ni n'éteint rien
    assert resumes["non"]["defis"]["resoudre"] is False
    assert [r["godmode"] for r in resumes.values()] == [False, True, True]


def test_aucun_chemin_de_resolution_dans_le_module_godmode():
    """Le module godmode ne nomme, n'importe ni n'appelle rien qui touche aux défis ou à une résolution."""
    from wisp import godmode

    arbre = ast.parse(Path(godmode.__file__).read_text(encoding="utf-8"))
    noms = {n.id for n in ast.walk(arbre) if isinstance(n, ast.Name)}
    noms |= {n.attr for n in ast.walk(arbre) if isinstance(n, ast.Attribute)}
    noms |= {a.name for n in ast.walk(arbre) if isinstance(n, ast.ImportFrom | ast.Import) for a in n.names}
    noms |= {n.module or "" for n in ast.walk(arbre) if isinstance(n, ast.ImportFrom)}
    assert not [n for n in noms if any(m in n.lower() for m in ("defi", "resoud", "solv", "jeton", "captcha"))]


# ── trace, avertissement, reprise ─────────────────────────────────────────
def test_godmode_s_annonce_a_l_ecran_et_dans_le_resume(tmp_path, capsys):
    with SiteFactice(annonces=4, par_page=2, robots=TOUT_INTERDIT) as site:
        recette = tmp_path / "r.yaml"
        recette.write_text(site.recette(extra="robots:\n  respecter: true\n"), encoding="utf-8")
        sortie = tmp_path / "s"
        assert cli.main(["recolte", "lancer", str(recette), "--sortie", str(sortie), "--godmode"]) == 0
        assert "/robots.txt" not in site.requetes
        sans = tmp_path / "sans"
        assert cli.main(["recolte", "lancer", str(recette), "--sortie", str(sans)]) == 2  # sans godmode : refus
    assert AVERTISSEMENT in capsys.readouterr().out
    resume = json.loads((sortie / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    assert resume["godmode"] is True


def test_godmode_est_eteint_par_defaut_et_garde_dans_la_passe(tmp_path):
    assert Options().godmode is False
    with SiteFactice(annonces=6, par_page=3) as site:
        recette = tmp_path / "r.yaml"
        recette.write_text(site.recette(), encoding="utf-8")
        sortie = tmp_path / "s"
        code = cli.main(["recolte", "lancer", str(recette), "--sortie", str(sortie), "--godmode", "--pages-max", "2"])
        assert code == 0
        assert cli.main(["recolte", "reprendre", "annonces", "--sortie", str(sortie)]) == 0
    etat = Etat(sortie / "etat.sqlite3")
    try:
        assert etat.passe(1)["options"]["godmode"] is True  # la reprise a gardé la passe en godmode
    finally:
        etat.fermer()
    resume = json.loads((sortie / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    assert resume["godmode"] is True
