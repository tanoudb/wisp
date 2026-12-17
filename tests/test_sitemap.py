"""Le lecteur de sitemaps (`wisp.sitemap`), seul : le réseau est un dictionnaire d'adresses vers des corps."""

from __future__ import annotations

import gzip
import re
import time
import tracemalloc
import zlib

import pytest

from wisp.sitemap import ADRESSES_MAX, Lecture, decompresser, filtrer, lire_sitemap

HOTES = {"exemple.test"}
RACINE = "https://exemple.test"


def urlset(*entrees: str | tuple[str, str | None]) -> bytes:
    blocs = []
    for e in entrees:
        adresse, lastmod = (e, None) if isinstance(e, str) else e
        date = f"<lastmod>{lastmod}</lastmod>" if lastmod else ""
        blocs.append(f"<url><loc>{adresse}</loc>{date}</url>")
    return (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(blocs)
        + "</urlset>"
    ).encode()


def index(*adresses: str) -> bytes:
    blocs = "".join(f"<sitemap><loc>{a}</loc></sitemap>" for a in adresses)
    return f'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{blocs}</sitemapindex>'.encode()


class Reseau:
    """Un faux réseau : adresse -> corps (ou Lecture). Note les adresses demandées."""

    def __init__(self, fichiers: dict[str, bytes | Lecture]) -> None:
        self.fichiers = fichiers
        self.demandes: list[str] = []

    def __call__(self, adresse: str) -> Lecture:
        self.demandes.append(adresse)
        trouve = self.fichiers.get(adresse)
        if trouve is None:
            return Lecture(404)
        return trouve if isinstance(trouve, Lecture) else Lecture(200, trouve)


def lire(fichiers: dict[str, bytes | Lecture], depart: str = f"{RACINE}/sitemap.xml", **options):
    reseau = Reseau(fichiers)
    return lire_sitemap(depart, reseau, HOTES, **options), reseau


def test_urlset_simple_avec_et_sans_lastmod():
    resultat, _ = lire({f"{RACINE}/sitemap.xml": urlset((f"{RACINE}/a", "2026-11-01"), f"{RACINE}/b")})
    assert [(e.adresse, e.lastmod) for e in resultat.entrees] == [(f"{RACINE}/a", "2026-11-01"), (f"{RACINE}/b", None)]
    assert resultat.avec_lastmod == 1
    assert resultat.fichiers[0].forme == "urlset" and resultat.motifs == []


def test_index_imbrique_lu_dans_l_ordre():
    resultat, reseau = lire(
        {
            f"{RACINE}/sitemap.xml": index(f"{RACINE}/s1.xml", f"{RACINE}/s2.xml"),
            f"{RACINE}/s1.xml": urlset(f"{RACINE}/a"),
            f"{RACINE}/s2.xml": index(f"{RACINE}/s3.xml"),
            f"{RACINE}/s3.xml": urlset(f"{RACINE}/b", f"{RACINE}/c"),
        }
    )
    assert [e.adresse for e in resultat.entrees] == [f"{RACINE}/a", f"{RACINE}/b", f"{RACINE}/c"]
    assert [(f.profondeur, f.forme) for f in resultat.fichiers] == [
        (1, "sitemapindex"),
        (2, "urlset"),
        (2, "sitemapindex"),
        (3, "urlset"),
    ]
    assert len(reseau.demandes) == 4


def test_profondeur_trois_et_cycle():
    fichiers = {f"{RACINE}/i{n}.xml": index(f"{RACINE}/i{n + 1}.xml") for n in range(1, 6)}
    fichiers[f"{RACINE}/i4.xml"] = index(f"{RACINE}/i5.xml", f"{RACINE}/i1.xml")  # un cycle vers le départ
    resultat, reseau = lire(fichiers, f"{RACINE}/i1.xml")
    assert reseau.demandes == [f"{RACINE}/i1.xml", f"{RACINE}/i2.xml", f"{RACINE}/i3.xml"]
    assert "plus de 3 niveaux" in resultat.fichiers[2].motif
    resultat, reseau = lire(fichiers, f"{RACINE}/i4.xml")
    assert f"{RACINE}/i1.xml" in reseau.demandes and len(reseau.demandes) == len(set(reseau.demandes))


def test_nombre_de_fichiers_plafonne():
    enfants = [f"{RACINE}/s{n}.xml" for n in range(10)]
    fichiers: dict[str, bytes | Lecture] = {f"{RACINE}/sitemap.xml": index(*enfants)}
    fichiers.update({a: urlset(f"{RACINE}/p{n}") for n, a in enumerate(enfants)})
    resultat, reseau = lire(fichiers, fichiers_max=4)
    assert len(reseau.demandes) == 4
    assert "plus de 4 fichiers" in resultat.fichiers[0].motif
    assert len(resultat.entrees) == 3


def test_gzip_par_l_en_tete_pas_par_le_nom():
    corps = gzip.compress(urlset(f"{RACINE}/a", f"{RACINE}/b"))
    resultat, _ = lire({f"{RACINE}/sitemap.xml": corps})  # nom en .xml, contenu gzip
    assert [e.adresse for e in resultat.entrees] == [f"{RACINE}/a", f"{RACINE}/b"]
    resultat, _ = lire({f"{RACINE}/sitemap.xml.gz": corps}, f"{RACINE}/sitemap.xml.gz")
    assert len(resultat.entrees) == 2 and resultat.motifs == []


def test_gzip_coupe_ou_casse_donne_un_motif():
    complet = gzip.compress(urlset(*[f"{RACINE}/p{n}" for n in range(500)]))
    resultat, _ = lire({f"{RACINE}/sitemap.xml": complet[: len(complet) // 2]})
    assert "gzip coupé" in resultat.fichiers[0].motif or "gzip illisible" in resultat.fichiers[0].motif
    resultat, _ = lire({f"{RACINE}/sitemap.xml": b"\x1f\x8b\x08\x00 pas du gzip du tout"})
    assert "gzip" in resultat.fichiers[0].motif and resultat.entrees == []


@pytest.mark.budget
def test_bombe_gzip_bornee_en_memoire_et_en_temps():
    """Un gzip de plus d'un gigaoctet de zéros (quelques Ko compressés) : jamais plus de la borne en mémoire."""
    compresseur = zlib.compressobj(9, zlib.DEFLATED, 31)
    morceaux = [compresseur.compress(b"\0" * (1024 * 1024)) for _ in range(1100)] + [compresseur.flush()]
    bombe = b"".join(morceaux)
    assert len(bombe) < 2 * 1024 * 1024  # la bombe est petite
    borne = 5 * 1024 * 1024  # borne réduite pour que le test reste vif ; le code est le même qu'à 50 Mo
    tracemalloc.start()
    debut = time.perf_counter()
    donnees, motif = decompresser(bombe, borne)
    duree = time.perf_counter() - debut
    _, pic = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(donnees) == borne and "décompressés" in motif
    assert pic < 4 * borne  # bien moins que le 1,1 Go que la bombe contient
    assert duree < 5


@pytest.mark.budget
def test_bombe_gzip_a_la_borne_reelle_de_50_mo():
    compresseur = zlib.compressobj(9, zlib.DEFLATED, 31)
    bombe = b"".join([compresseur.compress(b"\0" * (1024 * 1024)) for _ in range(2000)] + [compresseur.flush()])
    tracemalloc.start()
    debut = time.perf_counter()
    resultat, _ = lire({f"{RACINE}/sitemap.xml": bombe})
    duree = time.perf_counter() - debut
    _, pic = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert "50 Mo décompressés" in resultat.fichiers[0].motif
    assert pic < 400 * 1024 * 1024  # 2 Go dans la bombe ; en mémoire : la borne et ses copies, jamais plus
    assert duree < 20


def test_corps_non_compresse_trop_gros_coupe_a_la_borne():
    donnees, motif = decompresser(b"x" * 1000, 100)
    assert len(donnees) == 100 and "lecture arrêtée" in motif
    resultat, _ = lire({f"{RACINE}/sitemap.xml": Lecture(200, urlset(f"{RACINE}/a"), tronque=True)})
    assert len(resultat.entrees) == 1 and "lecture arrêtée à la borne" in resultat.fichiers[0].motif


def test_50000_adresses_puis_arret_avec_motif():
    adresses = [f"{RACINE}/p/{n}" for n in range(ADRESSES_MAX + 1)]
    resultat, _ = lire({f"{RACINE}/sitemap.xml": urlset(*adresses)})
    assert len(resultat.entrees) == ADRESSES_MAX
    assert resultat.entrees[-1].adresse == f"{RACINE}/p/{ADRESSES_MAX - 1}"
    assert "plus de 50000 adresses" in resultat.fichiers[0].motif
    exact, _ = lire({f"{RACINE}/sitemap.xml": urlset(*adresses[:ADRESSES_MAX])})
    assert len(exact.entrees) == ADRESSES_MAX and exact.motifs == []


def test_entites_de_base_decodees_rien_d_autre():
    corps = (
        b'<?xml version="1.0"?><!DOCTYPE urlset [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b"<urlset><url><loc>https://exemple.test/a?x=1&amp;y=2&amp;lt;</loc></url>"
        b"<url><loc>https://exemple.test/b?q=&quot;a&apos;&gt;&lt;</loc></url>"
        b"<url><loc>https://exemple.test/c?e=&xxe;</loc></url>"
        b"<url><loc><![CDATA[https://exemple.test/d?x=1&y=2]]></loc></url></urlset>"
    )
    resultat, _ = lire({f"{RACINE}/sitemap.xml": corps})
    assert [e.adresse for e in resultat.entrees] == [
        "https://exemple.test/a?x=1&y=2&lt;",  # un seul passage : &amp;lt; reste « &lt; »
        "https://exemple.test/b?q=\"a'><",
        "https://exemple.test/c?e=&xxe;",  # une entité déclarée n'est jamais décodée ni suivie
        "https://exemple.test/d?x=1&y=2",
    ]
    assert "root:" not in repr(resultat)


def test_references_numeriques_decodees_comme_les_entites_de_base():
    """`&#xE9;` et `&#233;` sont des `é` (relevé sur billetweb : trois `<loc>` coupées à `&` par `urldefrag`) ;
    en un seul passage comme les entités de base, et jamais une référence hors d'Unicode."""
    corps = (
        b"<urlset>"
        b"<url><loc>https://exemple.test/fr/fonctionnalit&#xE9;s</loc></url>"
        b"<url><loc>https://exemple.test/es/caracter&#xED;sticas</loc></url>"
        b"<url><loc>https://exemple.test/es/identificaci&#xF3;n</loc></url>"
        b"<url><loc>https://exemple.test/b?q=&#233;&#xE0;&#XCA;</loc></url>"
        b"<url><loc>https://exemple.test/c?a=1&amp;#xE9;</loc></url>"  # un seul passage : &amp; garde « #xE9; »
        b"<url><loc>https://exemple.test/d?e=&#x110000;&#xD800;&#0;</loc></url>"  # hors Unicode : tel quel
        b"<url><loc>https://exemple.test/f?x=&amp;&#38;#38;</loc></url>"  # `&#38;` est un `&`, sans second décodage
        b"<url><loc><![CDATA[https://exemple.test/g?x=&#xE9;]]></loc></url>"  # CDATA : rien n'est décodé
        b"</urlset>"
    )
    resultat, _ = lire({f"{RACINE}/sitemap.xml": corps})
    assert [e.adresse for e in resultat.entrees] == [
        "https://exemple.test/fr/fonctionnalités",
        "https://exemple.test/es/características",
        "https://exemple.test/es/identificación",
        "https://exemple.test/b?q=éàÊ",
        # une référence restée littérale porte un `#` : `urldefrag` coupe là (comme sur billetweb)
        "https://exemple.test/c?a=1&",
        "https://exemple.test/d?e=&",
        "https://exemple.test/f?x=&&",
        "https://exemple.test/g?x=&",
    ]


@pytest.mark.budget
def test_commentaire_et_balises_jamais_fermees_ignores_sans_ralentir():
    corps = b"<urlset><!-- <url><loc>https://exemple.test/cache</loc></url> --><url><loc>https://exemple.test/ok</loc></url>"
    corps += b"</urlset>"
    resultat, _ = lire({f"{RACINE}/sitemap.xml": corps})
    assert [e.adresse for e in resultat.entrees] == ["https://exemple.test/ok"]
    hostile = b"<urlset>" + b"<url><loc>https://exemple.test/x" * 200_000
    debut = time.perf_counter()
    resultat, _ = lire({f"{RACINE}/sitemap.xml": hostile})
    assert time.perf_counter() - debut < 5 and resultat.entrees == []


def test_autre_hote_ecarte_et_compte():
    resultat, _ = lire(
        {
            f"{RACINE}/sitemap.xml": index(f"{RACINE}/s1.xml", "https://autre.test/s2.xml"),
            f"{RACINE}/s1.xml": urlset(
                f"{RACINE}/a", "https://autre.test/b", "https://EXEMPLE.test/c", "https://exemple.test.evil.test/d"
            ),
        }
    )
    assert [e.adresse for e in resultat.entrees] == [f"{RACINE}/a", "https://EXEMPLE.test/c"]
    assert resultat.hors_hotes == 3  # un sitemap enfant et deux adresses
    assert "https://autre.test/s2.xml" not in resultat.motifs


def test_adresses_invalides_comptees():
    corps = urlset("", "ftp://exemple.test/x", "javascript:alert(1)", "/relatif", "https://exemple.test/" + "a" * 3000)
    resultat, _ = lire({f"{RACINE}/sitemap.xml": corps})
    assert [e.adresse for e in resultat.entrees] == [f"{RACINE}/relatif"]  # un chemin relatif se résout sur le sitemap
    assert resultat.invalides == 4


def test_lastmod_illisible_ignore():
    resultat, _ = lire(
        {f"{RACINE}/sitemap.xml": urlset((f"{RACINE}/a", "hier"), (f"{RACINE}/b", "2026-11-30T10:00:00+01:00"))}
    )
    assert [e.lastmod for e in resultat.entrees] == [None, "2026-11-30T10:00:00+01:00"]


def test_sitemap_illisible_donne_un_motif():
    for corps, motif in (
        (b"", "illisible"),
        (b"<html><body>pas un sitemap</body></html>", "illisible"),
        (b"\x00\x01\x02binaire", "illisible"),
    ):
        resultat, _ = lire({f"{RACINE}/sitemap.xml": corps})
        assert resultat.entrees == [] and motif in resultat.fichiers[0].motif
    resultat, _ = lire({})
    assert resultat.fichiers[0].motif == "statut 404"
    resultat, _ = lire({f"{RACINE}/sitemap.xml": Lecture(None, motif="interdit par robots.txt")})
    assert resultat.motifs == [f"{RACINE}/sitemap.xml : interdit par robots.txt"]
    resultat, _ = lire({f"{RACINE}/sitemap.xml": Lecture(503)})
    assert resultat.fichiers[0].motif == "statut 503"


def test_arret_demande_par_l_appelant():
    reseau = Reseau({f"{RACINE}/sitemap.xml": index(f"{RACINE}/s1.xml"), f"{RACINE}/s1.xml": urlset(f"{RACINE}/a")})
    resultat = lire_sitemap(f"{RACINE}/sitemap.xml", reseau, HOTES, arret=lambda: len(reseau.demandes) >= 1)
    assert reseau.demandes == [f"{RACINE}/sitemap.xml"] and resultat.entrees == []


def test_filtre_sur_chemin_et_parametres():
    resultat, _ = lire(
        {f"{RACINE}/sitemap.xml": urlset(f"{RACINE}/produit/12", f"{RACINE}/blog/x", f"{RACINE}/produit/ab")}
    )
    gardees, ecartees = filtrer(resultat.entrees, re.compile(r"^/produit/\d+$"))
    assert [e.adresse for e in gardees] == [f"{RACINE}/produit/12"] and ecartees == 2
    assert filtrer(resultat.entrees, None) == (resultat.entrees, 0)


def test_un_commentaire_ouvert_dans_un_cdata_n_efface_pas_la_suite():
    xml = (
        "<urlset>"
        f"<url><loc><![CDATA[{RACINE}/recherche?q=<!--x]]></loc></url>"
        f"<url><loc>{RACINE}/b</loc></url>"
        f"<url><loc>{RACINE}/c</loc></url>"
        "</urlset>"
    ).encode()
    resultat, _ = lire({f"{RACINE}/sitemap.xml": xml})
    assert [e.adresse for e in resultat.entrees] == [f"{RACINE}/recherche?q=<!--x", f"{RACINE}/b", f"{RACINE}/c"]


def test_un_vrai_commentaire_est_toujours_retire():
    xml = f"<urlset><!-- <url><loc>{RACINE}/non</loc></url> --><url><loc>{RACINE}/oui</loc></url></urlset>".encode()
    resultat, _ = lire({f"{RACINE}/sitemap.xml": xml})
    assert [e.adresse for e in resultat.entrees] == [f"{RACINE}/oui"]


def test_urlset_sans_aucune_adresse_pose_un_motif():
    resultat, _ = lire({f"{RACINE}/sitemap.xml": b"<urlset></urlset>"})
    assert resultat.entrees == []
    assert any("urlset sans aucune adresse" in m for m in resultat.motifs)
