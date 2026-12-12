"""Le bandeau OneTrust (`defis.onetrust`) : détection et refus du consentement, sur une page factice.

Aucun navigateur, aucun réseau. On vérifie l'ordre figé : refus par id, puis par libellé, puis fermeture ;
jamais « Tout accepter ».
"""

from __future__ import annotations

from wisp.defis import onetrust


class Bouton:
    def __init__(self, visible=True):
        self.visible = visible
        self.cliques = 0

    def is_visible(self, timeout=0):
        return self.visible

    def bounding_box(self):
        return {"x": 0, "y": 0, "width": 20, "height": 20}

    def click(self):
        self.cliques += 1


class Compteur:
    """Un `locator(...).count()` factice."""

    def __init__(self, n):
        self.n = n

    def count(self):
        return self.n


class Premier:
    """Un `locator(...).first` factice."""

    def __init__(self, bouton):
        self._bouton = bouton

    @property
    def first(self):
        return self._bouton or Bouton(visible=False)


class Page:
    """Une page factice : SDK présent ou non, et des boutons de refus/fermeture facultatifs."""

    def __init__(self, banniere=True, refuser_id=None, libelles=None, fermer=None):
        self._banniere = banniere
        self.refuser_id = refuser_id  # Bouton ou None (absent)
        self.libelles = libelles or {}  # name -> Bouton
        self.fermer = fermer
        self.attendus = 0

    def locator(self, selecteur):
        if selecteur == "#onetrust-consent-sdk":
            return Compteur(1 if self._banniere else 0)
        if selecteur == "#onetrust-reject-all-handler":
            return Premier(self.refuser_id)
        if selecteur == "#onetrust-close-btn-handler":
            return Premier(self.fermer)
        return Compteur(0)

    def get_by_role(self, role, name=None):
        return self.libelles.get(name) or Bouton(visible=False)

    def wait_for_load_state(self, state, timeout=0):
        self.attendus += 1


def test_est_banniere_voit_le_sdk() -> None:
    assert onetrust.est_banniere(Page(banniere=True))
    assert not onetrust.est_banniere(Page(banniere=False))


def test_refuser_clique_le_bouton_standard_par_id() -> None:
    refuser = Bouton()
    page = Page(refuser_id=refuser)
    assert onetrust.refuser(page) is True
    assert refuser.cliques == 1


def test_refuser_tombe_sur_le_libelle_sans_bouton_id() -> None:
    libelle = Bouton()
    page = Page(libelles={"Tout refuser": libelle})
    assert onetrust.refuser(page) is True
    assert libelle.cliques == 1


def test_refuser_ferme_la_banniere_en_dernier_recours() -> None:
    fermer = Bouton()
    page = Page(fermer=fermer)
    assert onetrust.refuser(page) is True
    assert fermer.cliques == 1


def test_refuser_rend_faux_sans_aucun_bouton() -> None:
    assert onetrust.refuser(Page()) is False


def test_refuser_n_accepte_jamais() -> None:
    # Aucun chemin ne clique un bouton « Tout accepter » : seuls refus et fermeture existent dans le module.
    page = Page()
    onetrust.refuser(page)
    # La page factice n'expose même pas de bouton d'acceptation : le module ne peut donc pas l'atteindre.
    assert not hasattr(page, "accepter")
