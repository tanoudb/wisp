"""Le point `retrait` branché dans le produit : le contexte d'identité, la garde, le journal (constat 6)."""

from __future__ import annotations

from wisp.ia.decision import ACTIONS_RETRAIT, decision_deterministe
from wisp.ia.retrait import decideur_de_retrait


class Faux:
    nom, version = "faux", "1"

    def __init__(self, action: str | None) -> None:
        self.action, self.appels = action, []

    def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
        self.appels.append((point, dict(contexte), tuple(possibles), exploration_permise))
        if self.action is None:
            return None
        return decision_deterministe(
            point,
            self.action,
            possibles,
            contexte,
            politique="bandit-reference",
            version_politique="bandit-reference@1",
        )


def test_le_modele_voit_les_pages_lues_de_l_identite_et_jamais_la_permission_d_explorer() -> None:
    faux, notees = Faux("retirer"), []
    decider = decideur_de_retrait(faux, notees.append)
    assert decider({"usure": {"pages": 12, "defis": 1}}) is True
    point, contexte, possibles, exploration = faux.appels[0]
    assert (point, possibles, exploration) == ("retrait", ACTIONS_RETRAIT, False)
    assert contexte["pages_identite"] == 12 and contexte["cran_qui_suffit"] == "aucun"
    assert len(notees) == 1 and notees[0].action == "retirer"  # la décision est journalisée


def test_garder_rend_faux_et_aucune_decision_rend_none_sans_journal() -> None:
    notees: list = []
    assert decideur_de_retrait(Faux("garder"), notees.append)({}) is False
    assert decideur_de_retrait(Faux(None), notees.append)({}) is None
    assert len(notees) == 1  # seule la vraie décision est journalisée


def test_un_journal_qui_plante_ne_change_pas_la_decision() -> None:
    def casse(_d) -> None:
        raise OSError("disque plein")

    assert decideur_de_retrait(Faux("retirer"), casse)({}) is True


# ── La composition dans la CLI : modèle actif, journal, mission sensible ─────────────────────────────────
def _recette(hote: str = "hote-001.localhost"):
    from types import SimpleNamespace

    return SimpleNamespace(nom="essai", hotes=(hote,))


def test_le_retrait_appris_est_branche_et_journalise(tmp_path, monkeypatch) -> None:
    from wisp.cli.recolte import partagee
    from wisp.memoire import base
    from wisp.parcours import Options

    monkeypatch.setenv("WISP_MEMOIRE", str(tmp_path / "memoire"))
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    monkeypatch.setattr("wisp.ia.chargeur.charger_decideur", lambda alerte=None: Faux("retirer"))
    decideur, fermer = partagee._retrait_appris(Options(source="synthetique"), _recette(), "texte", "ident-a", print)
    assert decideur is not None and decideur({"usure": {"pages": 9}}) is True
    fermer()
    con = base.ouvrir(tmp_path / "memoire" / "sites.sqlite3")
    (ligne,) = list(base.lire_decisions(con))
    assert (ligne.point, ligne.action, ligne.hote) == ("retrait", "retirer", "hote-001.localhost")
    assert ligne.contexte["pages_identite"] == 9
    assert ligne.identite and ligne.identite != "ident-a"  # l'identité est hachée


def _tout_le_contenu(chemin) -> str:
    """Tout ce que contient la base de la mémoire partagée, en texte (tables, colonnes, valeurs)."""
    import sqlite3

    con = sqlite3.connect(chemin)
    try:
        return "\n".join(
            repr(ligne) for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
            for ligne in con.execute(f'SELECT * FROM "{t}"')
        )  # fmt: skip
    finally:
        con.close()


def test_le_nom_de_l_identite_n_entre_jamais_en_clair_dans_la_memoire_partagee(tmp_path, monkeypatch) -> None:
    """Revue 2 : l'identifiant de passe est opaque (pas `retrait-<nom>-…`), le champ d'identité est haché."""
    from wisp.cli.recolte import partagee
    from wisp.parcours import Options

    monkeypatch.setenv("WISP_MEMOIRE", str(tmp_path / "memoire"))
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    monkeypatch.setattr("wisp.ia.chargeur.charger_decideur", lambda alerte=None: Faux("retirer"))
    decideur, fermer = partagee._retrait_appris(
        Options(source="synthetique"), _recette(), "texte", "ident-secrete", print
    )
    assert decideur({"usure": {"pages": 9}}) is True
    fermer()
    assert "ident-secrete" not in _tout_le_contenu(tmp_path / "memoire" / "sites.sqlite3")


def test_une_identite_sensible_n_ecrit_rien_dans_la_memoire_partagee(tmp_path, monkeypatch) -> None:
    """Revue 2 : le caractère sensible est contrôlé AVANT toute écriture (ni passe, ni décision)."""
    import json

    from wisp.cli.recolte import partagee
    from wisp.parcours import Options

    monkeypatch.setenv("WISP_MEMOIRE", str(tmp_path / "memoire"))
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    dossier = tmp_path / "identites" / "ident-secrete"
    dossier.mkdir(parents=True)
    (dossier / "identite.json").write_text(json.dumps({"sensible": True}), encoding="utf-8")
    monkeypatch.setattr("wisp.ia.chargeur.charger_decideur", lambda alerte=None: Faux("retirer"))
    decideur, fermer = partagee._retrait_appris(
        Options(source="synthetique"), _recette(), "texte", "ident-secrete", print
    )
    assert decideur({"usure": {"pages": 9}}) is True  # la décision elle-même reste prise
    fermer()
    base_sqlite = tmp_path / "memoire" / "sites.sqlite3"
    contenu = _tout_le_contenu(base_sqlite) if base_sqlite.exists() else ""
    assert "ident-secrete" not in contenu and "retrait" not in contenu


def test_le_retrait_appris_est_absent_sans_modele_en_sensible_ou_sans_version_active(tmp_path, monkeypatch) -> None:
    from wisp.cli.recolte import partagee
    from wisp.parcours import Options

    monkeypatch.setenv("WISP_MODELES", str(tmp_path / "vide"))
    with monkeypatch.context() as m:
        m.setattr("wisp.ia.chargeur.charger_decideur", lambda alerte=None: Faux("retirer"))
        for options in (Options(sans_modele=True), Options(sensible="mission-x")):
            assert partagee._retrait_appris(options, _recette(), "t", "ident-a", print)[0] is None
    assert partagee._retrait_appris(Options(), _recette(), "t", "ident-a", print)[0] is None  # aucun modèle actif
