"""Tests de `wisp.api.lire_page_detail` : de quoi décider, pas seulement de quoi parser.

Aucun navigateur : une fausse page tient le rôle de l'onglet, une fausse réponse celui de la navigation.
Ce que la façade doit rendre : le statut (404 compris), les en-têtes, l'adresse finale (redirections suivies)
et les octets du serveur — le DOM que le navigateur rend ne les remplace pas.
"""

from __future__ import annotations

import inspect
import time

import pytest

from wisp import api
from wisp.parcours import Reponse

# La page servie (voir `outils/sondes-wisp/sondes.py`) : le parseur déplace le <a> hors du <table>.
BRUT = (
    '<!doctype html><html><head><meta charset="utf-8"><title>Fiche</title></head><body>'
    '<p>avant</p><table id="t" border="1"><a href="/x">lien hors cellule</a><tr><td>cellule</td></tr></table>'
    "<p>après</p></body></html>"
).encode()
DOM = (
    "<html><head><title>Fiche</title></head><body>"
    '<p>avant</p><table id="t" border="1"><tbody><tr><td>cellule</td></tr></tbody></table>'
    "<p>après</p></body></html>"
)


class FausseReponse:
    """Ce que la navigation rend : statut, adresse finale, en-têtes et corps (octets du serveur)."""

    def __init__(self, statut=200, url="https://exemple.fr/fiche", entetes=None, corps=BRUT, corps_casse=False):
        self.status = statut
        self.url = url
        self.headers = dict(entetes if entetes is not None else {"Content-Type": "text/html; charset=utf-8"})
        self._corps = corps
        self._corps_casse = corps_casse

    def body(self) -> bytes:
        if self._corps_casse:
            raise RuntimeError("corps non livrable (navigation remplacée)")
        return self._corps


class FaussePage:
    """Un onglet : `goto` mène à la réponse, `content()` rend le DOM, `title()` dit le défi, `on()` note les
    demandes de la page (la sous-ressource `challenges.cloudflare.com` d'une vérification)."""

    def __init__(
        self,
        reponse=None,
        titre="Fiche",
        url="https://exemple.fr/fiche",
        texte="cellule",
        html=None,
        demandes=(),
    ):
        self._reponse = reponse
        self.titre = titre
        self.url = url
        self._texte = texte
        self._html = html
        self.demandes = tuple(demandes)  # les sous-ressources demandées au chargement, en plus de la page
        self.attendus: list[int] = []
        self.lu = False
        self._ecouteurs: dict[str, list] = {}

    def _emettre(self, evenement: str, valeur: object) -> None:
        for ecouteur in self._ecouteurs.get(evenement, []):
            ecouteur(valeur)

    def goto(self, url: str, timeout: int = 0):
        self.url = url if self._reponse is None else self._reponse.url
        for demandee in (url, *self.demandes):
            for ecouteur in self._ecouteurs.get("request", []):
                ecouteur(type("Requete", (), {"url": demandee})())
        return self._reponse

    def on(self, evenement: str, ecouteur) -> None:
        self._ecouteurs.setdefault(evenement, []).append(ecouteur)

    def title(self) -> str:
        return self.titre

    def wait_for_timeout(self, ms: int) -> None:
        self.attendus.append(ms)

    def wait_for_load_state(self, *_a, **_k) -> None:
        pass

    def content(self) -> str:
        self.lu = True
        return DOM if self._html is None else self._html

    def inner_text(self, _sel: str) -> str:
        self.lu = True
        return self._texte


class FausseRequeteDeNavigation:
    """La requête d'une réponse de navigation : `is_navigation_request()` et sa `frame` (`None` ici)."""

    def __init__(self, cadre: object = None, navigation: bool = True) -> None:
        self.frame = cadre
        self._navigation = navigation

    def is_navigation_request(self) -> bool:
        return self._navigation


class FausseReponseAvecRequete(FausseReponse):
    """Une réponse de navigation (`reponse.request`) pour l'évènement `response` de la page."""

    def __init__(self, *args, cadre: object = None, navigation: bool = True, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.request = FausseRequeteDeNavigation(cadre=cadre, navigation=navigation)


def test_la_facade_expose_le_detail_et_le_type() -> None:
    assert {"lire_page", "lire_page_detail", "Reponse"} <= set(api.__all__)
    from wisp.api import Reponse as TypeExpose

    assert TypeExpose is Reponse
    assert api.lire_page_detail.__annotations__["return"] == "Reponse"
    assert inspect.signature(api.lire_page_detail).return_annotation == "Reponse"


def test_les_deux_gestes_ont_les_memes_parametres() -> None:
    attendus = set(inspect.signature(api.lire_page).parameters)
    assert set(inspect.signature(api.lire_page_detail).parameters) == attendus


def test_un_404_est_visible_avec_ses_entetes() -> None:
    page = FaussePage(
        FausseReponse(
            404,
            url="https://exemple.fr/absente",
            corps=b"introuvable",
            entetes={"Content-Type": "text/plain; charset=utf-8"},
        )
    )
    detail = api._lire_detail(page, "https://exemple.fr/absente", 5, False)
    assert isinstance(detail, Reponse)
    assert detail.statut == 404
    assert detail.adresse_finale == "https://exemple.fr/absente"
    assert detail.entetes["content-type"] == "text/plain; charset=utf-8"
    assert detail.corps == b"introuvable"
    assert detail.html == DOM  # la page telle que le navigateur la rend
    assert detail.tronque is False and detail.location is None


def test_les_octets_sont_ceux_du_serveur_et_le_dom_les_normalise() -> None:
    page = FaussePage(FausseReponse())
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 5, False)
    assert detail.corps == BRUT  # octets servis, tels quels
    assert '<a href="/x">lien hors cellule</a>' in detail.corps.decode()
    assert detail.html == DOM  # le parseur a déplacé le <a> hors du <table>
    assert '<a href="/x"' not in detail.html


def test_l_adresse_finale_suit_les_redirections() -> None:
    page = FaussePage(FausseReponse(url="https://exemple.fr/fiche-definitive"))
    detail = api._lire_detail(page, "https://exemple.fr/ancienne", 5, False)
    assert detail.adresse_finale == "https://exemple.fr/fiche-definitive"
    assert detail.entetes.get("location") is None  # la redirection a été suivie


def test_une_redirection_non_suivie_rend_sa_destination() -> None:
    page = FaussePage(FausseReponse(302, entetes={"Location": "/ailleurs"}, corps=b""))
    detail = api._lire_detail(page, "https://exemple.fr/part", 5, False)
    assert detail.statut == 302 and detail.location == "/ailleurs"


def test_sans_reponse_de_navigation_le_statut_reste_inconnu() -> None:
    page = FaussePage(None, url="https://exemple.fr/meme-document")
    detail = api._lire_detail(page, "https://exemple.fr/meme-document", 5, False)
    assert detail.statut is None and detail.corps is None and detail.entetes == {}
    assert detail.adresse_finale == "https://exemple.fr/meme-document" and detail.html == DOM


def test_corps_non_livrable_ne_cache_pas_le_statut() -> None:
    page = FaussePage(FausseReponse(200, corps_casse=True))
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 5, False)
    assert detail.statut == 200 and detail.corps is None and detail.html == DOM


def test_rendu_rend_le_texte_visible_comme_lire_page() -> None:
    page = FaussePage(FausseReponse(), texte="données prêtes")
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 5, True)
    assert detail.html == "données prêtes" and detail.corps == BRUT


def test_le_defi_non_passe_leve_et_ne_lit_aucune_page() -> None:
    page = FaussePage(FausseReponse(), titre="Un instant…")
    with pytest.raises(RuntimeError) as erreur:
        api._lire_detail(page, "https://exemple.fr/fiche", 1, False)
    assert "Défi non passé" in str(erreur.value) and page.lu is False


def test_lire_page_rend_le_contenu_du_detail(monkeypatch) -> None:
    rendue = Reponse(404, "https://exemple.fr/absente", "<html>introuvable</html>", 12.0, None, {}, b"introuvable")

    def faux_detail(_url, **_options):
        return rendue

    monkeypatch.setattr(api, "lire_page_detail", faux_detail)
    assert api.lire_page("https://exemple.fr/absente") == "<html>introuvable</html>"
    assert isinstance(api.lire_page("https://exemple.fr/absente"), str)


def test_la_duree_est_mesuree() -> None:
    page = FaussePage(FausseReponse())
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 5, False)
    assert detail.duree_ms >= 0.0 and isinstance(detail.duree_ms, float)
    assert page.attendus == pytest.approx([1500], abs=50)  # la page a eu son temps de pose


# Une vérification intitulée « Accueil » (le cas de la sonde `defi`) : le titre est anodin, le contenu le dit.
VERIFICATION = (
    '<!doctype html><html><head><meta charset="utf-8"><title>Accueil</title></head><body>'
    "<h1>Accueil</h1><p>Vérification de sécurité — contrôlez votre navigateur avant de continuer.</p>"
    '<form><input name="jeton" value=""></form></body></html>'
)
# Une vérification sans libellé de défi, mais dont le `<noscript>` dit pourquoi elle s'affiche.
NOSCRIPT_DEFI = (
    "<!doctype html><html><head><title>Accueil</title></head><body><h1>Accueil</h1>"
    "<noscript>Votre navigateur n'a pas exécuté la vérification : activez JavaScript pour continuer.</noscript>"
    "</body></html>"
)
# Un article qui parle de vérification sans en être une : plus long que `TEXTE_DEFI_COURT`, jamais un défi.
TEXTE_ARTICLE = "Le reste de l'article parle de son sujet, sans aucune page de vérification. " * 70
ARTICLE = (
    "<!doctype html><html><head><title>Article</title></head><body><h1>Article</h1>"
    "<p>Vérification de sécurité : comment activer la double authentification sur votre compte.</p>"
    "<p>" + TEXTE_ARTICLE + "</p></body></html>"
)
SOUS_RESSOURCE = "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/g/orchestrate/jsch/v1"
# Le texte visible de la vérification (ce que `inner_text("body")` rend), et celui qui s'affiche au titre anodin.
TEXTE_VERIFICATION = "Accueil Vérification de sécurité — contrôlez votre navigateur avant de continuer. jeton"


def test_une_verification_au_titre_anodin_leve() -> None:
    page = FaussePage(FausseReponse(), titre="Accueil", html=VERIFICATION, texte=TEXTE_VERIFICATION)
    with pytest.raises(api.DefiNonPasse) as erreur:
        api._lire_detail(page, "https://exemple.fr/accueil", 1, False)
    assert "Défi non passé" in str(erreur.value)
    assert "libellé" in str(erreur.value) and "verification de securite" in str(erreur.value)
    assert isinstance(erreur.value, RuntimeError)  # les projets qui attrapaient RuntimeError continuent


def test_le_noscript_de_defi_leve() -> None:
    page = FaussePage(FausseReponse(), titre="Accueil", html=NOSCRIPT_DEFI, texte="Accueil")
    with pytest.raises(api.DefiNonPasse) as erreur:
        api._lire_detail(page, "https://exemple.fr/accueil", 1, False)
    assert "<noscript>" in str(erreur.value)


def test_la_sous_ressource_demandee_leve() -> None:
    page = FaussePage(
        FausseReponse(),
        titre="Accueil",
        html="<html><body><h1>Accueil</h1></body></html>",
        texte="Accueil",
        demandes=(SOUS_RESSOURCE,),
    )
    with pytest.raises(api.DefiNonPasse) as erreur:
        api._lire_detail(page, "https://exemple.fr/accueil", 1, False)
    assert "sous-ressource demandée" in str(erreur.value) and "challenges.cloudflare.com" in str(erreur.value)


def test_un_article_qui_parle_de_verification_est_lu() -> None:
    page = FaussePage(FausseReponse(), titre="Article", html=ARTICLE, texte=TEXTE_ARTICLE)
    detail = api._lire_detail(page, "https://exemple.fr/article", 1, False)
    assert detail.html == ARTICLE  # une vraie page n'est jamais prise pour un défi
    assert len(TEXTE_ARTICLE) > api.TEXTE_DEFI_COURT and "Vérification de sécurité" in detail.html


def test_la_sensibilite_titre_ne_regarde_que_le_titre() -> None:
    page = FaussePage(FausseReponse(), titre="Accueil", html=VERIFICATION, texte="Accueil")
    detail = api._lire_detail(page, "https://exemple.fr/accueil", 1, False, sensibilite_defi="titre")
    assert detail.html == VERIFICATION  # l'ancien geste, demandé : la sensibilité se règle, jamais par défaut


def test_une_sensibilite_inconnue_leve_value_error() -> None:
    page = FaussePage(FausseReponse())
    with pytest.raises(ValueError) as erreur:
        api._lire_detail(page, "https://exemple.fr/fiche", 1, False, sensibilite_defi="faible")
    assert "sensibilite_defi" in str(erreur.value) and "fort, titre" in str(erreur.value)


def test_la_facade_expose_le_defi_et_sa_sensibilite() -> None:
    assert {"DefiNonPasse", "SENSIBILITES_DEFI"} <= set(api.__all__)
    assert api.SENSIBILITE_DEFI_DEFAUT == "fort"
    assert inspect.signature(api.lire_page).parameters["sensibilite_defi"].default == "fort"
    assert inspect.signature(api.lire_page_detail).parameters["sensibilite_defi"].default == "fort"


def test_le_delai_de_defi_par_defaut_reste_30_s() -> None:
    """La mesure du 14/12/2026 garde 30 s : 45 s ne débloque aucune page et coûte 15 s de plus.

    Le 32,1 s d'une lecture (13/12) est la fermeture du navigateur (30 s), pas le défi
    (`docs/essais/lecture-lente-2026-12-14.md`) ; la page `403` « Attention Required! | Cloudflare » du même
    sitemap n'a pas cessé de l'être à 45 s (47,3 s) ni à 60 s (62,2 s)
    (`docs/essais/defi-par-defaut-2026-12-14.md`). Un relèvement demande une mesure : ce test garde la valeur
    mesurée, il ne se change pas sans elle.
    """
    assert "DELAI_DEFI_S_DEFAUT" in api.__all__
    assert api.DELAI_DEFI_S_DEFAUT == 30
    for geste in (api.lire_page, api.lire_page_detail, api.lire_pages):
        assert inspect.signature(geste).parameters["delai_defi_s"].default == api.DELAI_DEFI_S_DEFAUT


def test_le_delai_de_defi_est_ce_qu_on_attend_vraiment() -> None:
    """Le budget est la seconde attendue, une par regard : 30 s coûtent 30 attentes d'une seconde.

    Une page de vérification qui ne cesse pas de l'être fait donc attendre tout le budget avant
    `DefiNonPasse` : relever le défaut de 30 à 45 s ajoute 15 attentes par page bloquée, il ne lit aucune page
    de plus (mesuré le 14/12/2026, voir `docs/essais/defi-par-defaut-2026-12-14.md`).
    """
    page = FaussePage(FausseReponse(), titre="Just a moment...")
    with pytest.raises(api.DefiNonPasse):
        api._lire_detail(page, "https://exemple.fr/fiche", 3, False)
    assert page.attendus == [1000, 1000, 1000]  # trois secondes, pas une de plus, pas une de moins
    assert not page.lu  # une page de vérification n'est jamais lue


def test_lire_page_transmet_la_sensibilite(monkeypatch) -> None:
    vus: list[dict] = []

    def faux_detail(_url, **options):
        vus.append(options)
        return Reponse(200, "https://exemple.fr/fiche", "<html>lue</html>", 1.0, None, {}, b"lue")

    monkeypatch.setattr(api, "lire_page_detail", faux_detail)
    assert api.lire_page("https://exemple.fr/fiche", sensibilite_defi="titre") == "<html>lue</html>"
    assert vus[0]["sensibilite_defi"] == "titre"


# Un blocage Cloudflare, pas une vérification qui passe : la même page 403 que la mesure du 14/12/2026
# (`docs/essais/defi-par-defaut-2026-12-14.md`, 5 583 o HTML, 694 o texte, server: cloudflare).
BLOCAGE_1020 = (
    '<!DOCTYPE html><html lang="en-US"><head><title>Attention Required! | Cloudflare</title></head>'
    '<body><div id="cf-wrapper"><h1><span class="cf-error-type" data-translate="error">Error</span> '
    '<span class="cf-error-code">1020</span></h1><h2>Access denied</h2>'
    "<p>What happened? The owner of this website (exemple.fr) has banned you temporarily from accessing this "
    "website.</p></div></body></html>"
)
# L'erreur 1015 : titre « Access denied | … used Cloudflare to restrict access », sans « Attention Required ».
BLOCAGE_1015 = (
    "<!DOCTYPE html><html><head><title>Access denied | exemple.fr used Cloudflare to restrict access</title>"
    '</head><body><h1><span class="cf-error-type">Error</span> '
    '<span class="cf-error-code">1015</span></h1><h2>You are being rate limited</h2></body></html>'
)
ENTETES_BLOCAGE = {"Content-Type": "text/html; charset=utf-8", "server": "cloudflare"}


@pytest.mark.budget
def test_un_blocage_403_rend_tout_de_suite_et_dit_blocage_statut_titre() -> None:
    """Un blocage (`403` « Attention Required! | Cloudflare ») n'attend pas le délai de défi : 35,2 s → 0–1 s.

    Avant le 15/12/2026, le titre « Attention Required » de `_TITRES_DEFI` le faisait passer pour une
    vérification : la façade attendait le budget entier (35,2 s à 30 s, mesuré le 14/12/2026). Un blocage ne cesse
    jamais de l'être : `DefiNonPasse` est levé tout de suite, le message dit « blocage » (statut, titre), et
    aucune attente d'une seconde n'est consommée.
    """
    page = FaussePage(
        FausseReponse(403, entetes=ENTETES_BLOCAGE),
        titre="Attention Required! | Cloudflare",
        html=BLOCAGE_1020,
        texte="Error 1020 Access denied What happened? The owner of this website has banned you temporarily.",
    )
    debut = time.perf_counter()
    with pytest.raises(api.DefiNonPasse) as erreur:
        api._lire_detail(page, "https://exemple.fr/sitemap.sales.xml", 30, False)
    ecoule = time.perf_counter() - debut
    message = str(erreur.value)
    assert ecoule < 1.0, f"un blocage a attendu {ecoule:g} s"
    assert "blocage" in message.lower()
    assert "statut 403" in message and "Attention Required! | Cloudflare" in message
    assert "Défi non passé" not in message and "après 30 s" not in message
    assert page.attendus == []  # aucun tour d'attente d'une seconde : le budget n'est pas brûlé


def test_un_blocage_429_you_have_been_blocked_rend_tout_de_suite() -> None:
    """« You have been blocked » (un 429 à titre anodin) est un blocage, comme le 1020 : rendu tout de suite."""
    html = (
        "<!DOCTYPE html><html><head><title>Accueil</title></head><body><h1>Sorry, you have been blocked</h1>"
        "<p>You are unable to access exemple.fr.</p></body></html>"
    )
    page = FaussePage(
        FausseReponse(429, entetes=ENTETES_BLOCAGE),
        titre="Accueil",
        html=html,
        texte="Sorry, you have been blocked You are unable to access exemple.fr.",
    )
    with pytest.raises(api.DefiNonPasse) as erreur:
        api._lire_detail(page, "https://exemple.fr/a", 30, False)
    message = str(erreur.value)
    assert "blocage" in message.lower() and "statut 429" in message and "titre « Accueil »" in message
    assert page.attendus == []


def test_l_erreur_1015_est_un_blocage_meme_sans_titre_attention_required() -> None:
    """La page d'erreur 1015 (`<span class="cf-error-code">1015</span>`) est un blocage, malgré son titre."""
    page = FaussePage(
        FausseReponse(403, entetes=ENTETES_BLOCAGE),
        titre="Access denied | exemple.fr used Cloudflare to restrict access",
        html=BLOCAGE_1015,
        texte="Error 1015 You are being rate limited",
    )
    with pytest.raises(api.DefiNonPasse) as erreur:
        api._lire_detail(page, "https://exemple.fr/a", 30, False)
    message = str(erreur.value)
    assert "blocage" in message.lower() and "statut 403" in message and "1015" in message
    assert page.attendus == []


class FausseVerificationQuiPasse(FaussePage):
    """Une vérification qui cesse de l'être après `secondes` attentes : le titre revient, la page arrive.

    Quand elle passe, la page se recharge : une nouvelle réponse de navigation (200, sans en-tête de défi)
    est émise sur `response`, comme le Chrome réel (`cf-mitigated: challenge` reste sur la 1re réponse).
    """

    def __init__(
        self,
        secondes: int = 2,
        entetes: dict[str, str] | None = None,
        demandes: tuple[str, ...] = (),
        titre: str | None = None,
        html: str | None = None,
        texte: str | None = None,
    ) -> None:
        super().__init__(
            FausseReponseAvecRequete(
                403,
                entetes=ENTETES_BLOCAGE if entetes is None else entetes,
            ),
            titre="Just a moment..." if titre is None else titre,
            html=(
                '<html><head><title>Just a moment...</title></head><body><form id="challenge-form" '
                'action="/a?__cf_chl_f_tk=zz"></form></body></html>'
            )
            if html is None
            else html,
            texte="Just a moment..." if texte is None else texte,
            demandes=demandes,
        )
        self.secondes = secondes

    def wait_for_timeout(self, ms: int) -> None:
        super().wait_for_timeout(ms)
        if len(self.attendus) >= self.secondes:
            self.titre = "Fiche"
            self._html = DOM
            self._texte = "cellule"
            self._reponse = FausseReponseAvecRequete(
                200, entetes={"Content-Type": "text/html; charset=utf-8"}, corps=DOM.encode()
            )
            self._emettre("response", self._reponse)


def test_une_verification_qui_passe_garde_son_budget_et_est_lue() -> None:
    """Une vérification (« Just a moment… ») garde `delai_defi_s` : elle cesse en 2 s, la page est lue."""
    page = FausseVerificationQuiPasse(secondes=2)
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 30, False)
    assert detail.statut == 200  # la page relue, pas la vérification (403)
    assert "cf-mitigated" not in detail.entetes  # les en-têtes du document courant, pas ceux du défi
    assert detail.html == DOM
    assert page.attendus[:2] == [1000, 1000]  # deux regards, pas les trente du budget (le 3e est la pose)
    assert page.lu


def test_un_defi_cloudflare_qui_se_recharge_est_lu_en_2_s() -> None:
    """`403` + `cf-mitigated: challenge` (« Un instant… ») puis la page recharge en 200 sans l'en-tête :
    la vérification est passée (Vinted, 17/12 : ~3 s, `cf_clearance` posée ; la façade la disait « non passée »
    après 30 s, voir `docs/essais/banc-api-vinted-defi-2026-12-17.md`)."""
    entetes_defi = {
        "Content-Type": "text/html; charset=utf-8",
        "server": "cloudflare",
        "cf-mitigated": "challenge",
    }
    page = FausseVerificationQuiPasse(secondes=2, entetes=entetes_defi, titre="Un instant…")
    detail = api._lire_detail(page, "https://www.vinted.fr/items/1", 30, False)
    assert detail.statut == 200
    assert detail.entetes == {"content-type": "text/html; charset=utf-8"}
    assert detail.corps == DOM.encode()
    assert detail.html == DOM
    assert page.attendus[:2] == [1000, 1000]


def test_un_en_tete_de_defi_qui_dure_ne_juge_pas_le_document_suivant() -> None:
    """Le titre est anodin, seul l'en-tête `cf-mitigated: challenge` dit le défi : la page recharge en
    200 sans l'en-tête, et la réponse relue ne garde pas l'en-tête du défi (il ne juge plus le document)."""
    entetes_defi = {
        "Content-Type": "text/html; charset=utf-8",
        "server": "cloudflare",
        "cf-mitigated": "challenge",
    }
    page = FausseVerificationQuiPasse(
        secondes=2,
        entetes=entetes_defi,
        titre="Accueil",
        html="<html><head><title>Accueil</title></head><body><p>Chargement…</p></body></html>",
        texte="Chargement…",
    )
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 30, False)
    assert detail.statut == 200
    assert "cf-mitigated" not in detail.entetes
    assert detail.html == DOM
    assert page.attendus[:2] == [1000, 1000]


def test_une_sous_ressource_de_defi_ne_juge_pas_le_document_suivant() -> None:
    """La page de vérification a demandé `challenges.cloudflare.com` : la demande ne reste pas après la
    recharge, sinon le document suivant serait dit « contenu (sous-ressource demandée) » à chaque tour."""
    demandes = ("https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1",)
    page = FausseVerificationQuiPasse(
        secondes=2,
        titre="Accueil",
        html="<html><head><title>Accueil</title></head><body><p>Chargement…</p></body></html>",
        texte="Chargement…",
        demandes=demandes,
    )
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 30, False)
    assert detail.statut == 200
    assert detail.html == DOM
    assert page.attendus[:2] == [1000, 1000]


def test_seule_une_reponse_de_navigation_change_le_document() -> None:
    """`_suivre_le_document` : une sous-ressource (image, appel de données) ne remplace ni les en-têtes ni
    les demandes ; une réponse de navigation les remplace et vide les demandes du document précédent."""
    page = FaussePage(FausseReponseAvecRequete(403, entetes={"cf-mitigated": "challenge"}))
    entetes = {"cf-mitigated": "challenge"}
    demandes = ["https://exemple.fr/a"]
    reponses = api._suivre_le_document(page, entetes, demandes)
    page._emettre("response", FausseReponseAvecRequete(200, entetes={"content-type": "image/png"}, navigation=False))
    assert entetes == {"cf-mitigated": "challenge"} and demandes == ["https://exemple.fr/a"]
    assert reponses == [None]
    nouvelle = FausseReponseAvecRequete(200, entetes={"Content-Type": "text/html", "server": "cloudflare"})
    page._emettre("response", nouvelle)
    assert entetes == {"content-type": "text/html", "server": "cloudflare"}
    assert demandes == []
    assert reponses == [nouvelle]


def test_une_page_200_au_titre_attention_required_n_est_pas_un_blocage() -> None:
    """Seul un `403`/`429` est un blocage : un `200` au même titre n'est jamais refusé comme bloqué."""
    page = FaussePage(
        FausseReponse(200, entetes=ENTETES_BLOCAGE),
        titre="Attention Required! | Cloudflare",
        html=BLOCAGE_1020,
        texte="Error 1020",
    )
    detail = api._lire_detail(page, "https://exemple.fr/a", 1, False)
    assert detail.statut == 200 and detail.html == BLOCAGE_1020  # lu tel quel : ce n'est pas un 403/429
