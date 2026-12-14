"""Le `Crawl-delay` vaut pour chaque requête de la commande vers un même hôte, qu'elle vienne du profil, de l'essai ou
de la récolte : une seule horloge par hôte et par commande. Une page déjà en mémoire ne fait pas de requête et n'attend
pas. Serveur local, `Crawl-delay: 1` : aucun écart entre deux requêtes ne passe sous 1 s, toutes étapes confondues."""

from __future__ import annotations

import dataclasses
import threading
import time

import pytest
from banc_methodes import Serveur, html_ssr, liste_vers_fiches

from wisp import cli
from wisp.requetes import HorlogeHote

DEMANDE = "titre, prix, ville et lien de chaque annonce"
ROBOTS = "User-agent: *\nCrawl-delay: 1\nAllow: /\n"


def avec_delai(fabrique):
    return lambda racine: dataclasses.replace(fabrique(racine), robots=ROBOTS)


def ecarts(serveur: Serveur) -> list[float]:
    """Les écarts entre requêtes de pages (robots.txt, lu avant de connaître le délai, est écarté)."""
    instants = [t for (_, chemin), t in zip(serveur.requetes, serveur.instants, strict=True) if chemin != "/robots.txt"]
    return [b - a for a, b in zip(instants, instants[1:], strict=False)]


@pytest.mark.parametrize(
    "fabrique",
    [lambda r: html_ssr(r, 2), lambda r: liste_vers_fiches(r, 4)],
    ids=["liste-paginee", "liste-puis-fiches"],
)
def test_aucun_ecart_sous_le_crawl_delay_toutes_etapes_confondues(tmp_path, fabrique):
    with Serveur(avec_delai(fabrique)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--robots"])
        mesures = ecarts(serveur)
    assert code == 0
    assert len(mesures) >= 2, serveur.requetes
    assert min(mesures) >= 1.0, [round(m, 3) for m in mesures]


def test_l_horloge_d_hote_espace_les_departs_meme_en_parallele():
    horloge = HorlogeHote()
    horloge.regler_delai("a.test", 0.2)
    departs: list[float] = []

    def partir() -> None:
        horloge.attendre("a.test")
        departs.append(time.monotonic())

    fils = [threading.Thread(target=partir) for _ in range(4)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    departs.sort()
    assert all(b - a >= 0.2 - 0.02 for a, b in zip(departs, departs[1:], strict=False)), departs


def test_un_reveil_apres_la_place_reservee_ne_rapproche_pas_le_depart_suivant():
    """Un sommeil plus long que demandé (machine chargée) fait partir le premier fil après sa place réservée : le
    suivant doit alors attendre un délai après ce départ **réel**, pas après la place de l'autre."""
    maintenant = [0.0]

    def dormir(secondes: float) -> None:
        maintenant[0] += secondes + 5.0  # la machine dort 5 s de plus que demandé

    horloge = HorlogeHote(horloge=lambda: maintenant[0], dormir=dormir)
    horloge.regler_delai("a.test", 1.0)
    assert horloge.attendre("a.test") == 0.0  # premier départ : rien à attendre, à 0
    assert horloge.attendre("a.test") == 1.0  # réservé à 1, réveillé à 6 (5 s de retard)
    assert maintenant[0] == 6.0
    assert horloge.attendre("a.test") == 1.0  # la place était à 2 : doit attendre 7, pas partir à 6
    assert maintenant[0] == 12.0, maintenant[0]  # 6 + 1 (attente jusqu'à 7) + 5 (retard)


def test_un_faux_sommeil_garde_la_place_reservee_sans_boucler():
    """Un sommeil qui n'avance pas l'horloge (test, simulation) rend la place réservée telle quelle : la boucle
    s'arrête au premier réveil."""
    maintenant = [0.0]
    dormis: list[float] = []
    horloge = HorlogeHote(horloge=lambda: maintenant[0], dormir=dormis.append)
    horloge.regler_delai("a.test", 2.0)
    assert horloge.attendre("a.test") == 0.0
    assert horloge.attendre("a.test") == 2.0
    assert dormis == [2.0]


def test_une_lecture_de_chrome_passe_par_la_meme_horloge_que_le_client_http():
    from wisp.rapide import MoteurRapide

    dormis: list[float] = []
    horloge = HorlogeHote(dormir=dormis.append)
    moteur = MoteurRapide(("a.test",), ("a.test",), horloge=horloge)
    moteur.regler_crawl_delay("a.test", 2)
    lire = moteur.en_cadence(lambda adresse: adresse)
    assert lire("http://a.test/1") == "http://a.test/1"
    lire("http://a.test/2")
    assert len(dormis) == 1 and 1.9 < dormis[0] <= 2.0


def test_l_horloge_d_hote_ne_retient_ni_un_autre_hote_ni_un_hote_sans_delai():
    dormis: list[float] = []
    horloge = HorlogeHote(dormir=dormis.append)
    horloge.regler_delai("a.test", 5)
    horloge.attendre("a.test")
    horloge.attendre("b.test")
    horloge.attendre("b.test")
    assert dormis == []
