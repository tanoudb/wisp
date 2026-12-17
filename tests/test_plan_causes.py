"""Les causes des champs vides d'une fiche, dites même quand la structure prend les champs.

Relevé le 17/12 sur une fiche de billetweb : la structure lit `titre ← name` (`Event` en `ld+json`), puis le plan
s'arrêtait là — la `date` ambiguë (`var.atc_date_start` et `var.atc_date_end` à égalité) et le `prix` absent du HTML
(aucun `€`) restaient vides sans raison dite. Faux réseau local, aucun réseau extérieur."""

from __future__ import annotations

from wisp.parcours import Reponse
from wisp.plan import Acces, Etape, Methode, essayer
from wisp.qualite import SpecChamp

SITEMAP = "http://exemple.test/sitemap.xml"
FICHES = [f"http://exemple.test/concert-{i}" for i in range(6)]
CHAMPS = [SpecChamp("titre"), SpecChamp("date"), SpecChamp("prix", "nombre"), SpecChamp("lien", "lien")]


def _sitemap() -> str:
    blocs = "".join(f"<url><loc>{a}</loc><lastmod>2026-12-01</lastmod></url>" for a in FICHES)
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
        f'<var class="date_end">2027-03-10 17:30:00</var>'
        "<p>Un spectacle à la salle de la ville.</p></main></body></html>"
    )


def test_les_champs_non_lus_d_une_fiche_disent_leur_cause_meme_avec_la_structure():
    """La structure lit `titre ← name` ; la date reste vide (début et fin à égalité) et le prix (aucun `€`) :
    l'essai dit les deux causes, jamais un champ vide sans raison."""
    pages = {
        SITEMAP: (200, _sitemap()),
        **{a: (200, _fiche(i)) for i, a in enumerate(FICHES)},
    }

    def lire(adresse: str) -> Reponse:
        statut, corps = pages.get(adresse, (404, "introuvable"))
        return Reponse(statut, adresse, corps, 1.0)

    essai = essayer([Etape(1, Methode.M5, "test", adresse=SITEMAP)], CHAMPS, Acces(http=lire))
    (resultat,) = essai.resultats
    assert resultat.statut == "retenue" and resultat.par_champ["date"] == 0.0 and resultat.par_champ["prix"] == 0.0
    assert resultat.fiches.startswith("données structurées ld+json (objet Event) : titre ← name")
    assert "champs non lus : date : ambigu : var.date_start et var.date_end" in resultat.fiches
    assert "prix : aucun symbole monétaire (€, $, £…) ni devise dans le texte de la page" in resultat.fiches
    assert "le prix n'est pas dans le HTML" in resultat.motif
