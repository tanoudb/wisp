"""L'échantillon du sitemap en M5 (essai du plan) et les causes des champs vides des fiches.

Relevé le 17/12 sur billetweb (billetterie Nuxt) : le sitemap range ses 90 pages fixes en tête (sans `lastmod`) puis
ses 6 290 fiches d'événement (avec `lastmod`). Une page fixe lue en tête ne dit pas ce que sont les fiches : les
adresses qui changent sont lues d'abord. Une fiche porte son `Event` en `ld+json` (`titre ← name`) ; sa `date` est
ambiguë (`var.atc_date_start` et `var.atc_date_end` à égalité) et son `prix` n'est pas dans le HTML (aucun `€`) :
ces causes sont dites, aucun champ n'est inventé. Faux réseau local, aucun réseau extérieur."""

from __future__ import annotations

from wisp.parcours import Reponse
from wisp.plan import Acces, Etape, Methode, essayer
from wisp.qualite import SpecChamp

SITEMAP = "http://exemple.test/sitemap.xml"
FIXES = [f"http://exemple.test/fr/page-{i}" for i in range(6)]
FICHES = [f"http://exemple.test/concert-{i}" for i in range(6, 12)]
CHAMPS = [SpecChamp("titre"), SpecChamp("date"), SpecChamp("prix", "nombre"), SpecChamp("lien", "lien")]


def _sitemap(*adresses: tuple[str, str | None]) -> str:
    blocs = "".join(
        f"<url><loc>{a}</loc>{f'<lastmod>{lastmod}</lastmod>' if lastmod else ''}</url>" for a, lastmod in adresses
    )
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{blocs}</urlset>'


def _fiche(i: int) -> str:
    """Une fiche qui a son `Event` en `ld+json`, sa date de début et de fin à égalité, et aucun prix dans le HTML."""
    return (
        f"<html><head><title>Concert {i}</title>"
        '<script type="application/ld+json">'
        f'{{"@context": "http://schema.org", "@type": "Event", "name": "Concert {i}"}}'
        "</script></head><body><main>"
        f"<h1>Concert {i}</h1>"
        f'<var class="date_start">2027-02-{10 + i:02d} 20:30:00</var>'
        f'<var class="date_end">2027-03-{10 + i:02d} 17:30:00</var>'
        "<p>Un spectacle à la salle de la ville.</p></main></body></html>"
    )


def _essai_sitemap(pages: dict[str, tuple[int, str]], champs: list[SpecChamp] | None = None):
    lues: list[str] = []

    def lire(adresse: str) -> Reponse:
        lues.append(adresse)
        statut, corps = pages.get(adresse, (404, "introuvable"))
        return Reponse(statut, adresse, corps, 1.0)

    essai = essayer([Etape(1, Methode.M5, "test", adresse=SITEMAP)], champs or CHAMPS, Acces(http=lire))
    return essai.resultats[0], lues


def test_m5_lit_d_abord_les_adresses_qui_changent_du_sitemap():
    pages = {
        SITEMAP: (200, _sitemap(*[(a, None) for a in FIXES], *[(a, "2026-12-01") for a in FICHES])),
        **{a: (301, "") for a in FIXES},
        **{a: (200, _fiche(i)) for i, a in enumerate(FICHES)},
    }
    resultat, lues = _essai_sitemap(pages)
    assert resultat.statut == "retenue", resultat.motif
    assert resultat.enregistrements == 6 and resultat.par_champ == {"titre": 1.0, "date": 0.0, "prix": 0.0, "lien": 1.0}
    assert lues[0] == SITEMAP
    assert all(a in FICHES for a in lues[1:])  # aucune page fixe lue : une page fixe ne dit pas ce que sont les fiches
    assert FICHES[0] in lues


def test_un_sitemap_sans_lastmod_garde_l_ordre_du_fichier():
    pages = {
        SITEMAP: (200, _sitemap(*[(a, None) for a in FICHES])),
        **{a: (200, _fiche(i)) for i, a in enumerate(FICHES)},
    }
    resultat, lues = _essai_sitemap(pages)
    assert resultat.statut == "retenue" and resultat.enregistrements == 6
    assert lues[1:] == FICHES[:6]  # même ordre qu'avant : les six premières adresses du fichier
