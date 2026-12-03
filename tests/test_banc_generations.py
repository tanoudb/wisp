"""Les trois réglages de mesure de la collecte (montée coupée, niveau qui redescend, oracle) et leurs défauts."""

from __future__ import annotations

import sys
from pathlib import Path

from wisp.ia.ablations import RegleFixe, rejouer
from wisp.ia.banc import generer_hotes_apres_gel
from wisp.ia.calibration import charger
from wisp.ia.collecte import collecter
from wisp.memoire.schema import CRANS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import _c3_commun as c  # noqa: E402
import generations_banc as gb  # noqa: E402

HOTES = generer_hotes_apres_gel("essai-generations", 6, premier=0)
JOURS = range(0, 2)


def _rejeu(decideur=None, **kw):
    return rejouer(HOTES, JOURS, decideur, pages=30, graine=3, **kw)


def test_les_defauts_ne_changent_rien() -> None:
    a = collecter(HOTES, JOURS, pages=30, epsilon=0.1, graine=3)
    b = collecter(HOTES, JOURS, pages=30, epsilon=0.1, graine=3, montee=True, redescente=0.0, oracle=None)
    assert a.empreinte == b.empreinte


def test_sans_montee_le_cran_ne_change_jamais() -> None:
    r = _rejeu(gb.Fixe("rapide"), montee=False)
    assert r.pages > 0
    assert {e.action for p in r.passes for e in p.episodes} == {"rapide"}
    assert r.taux_recolte < 1.0  # les pages qui demandent un navigateur ne sont jamais lues


def test_le_navigateur_seul_ne_monte_pas() -> None:
    r = _rejeu(gb.Fixe("navigateur"), montee=False)
    assert {e.action for p in r.passes for e in p.episodes} == {"navigateur"}


def test_la_redescente_rend_le_choix_possible() -> None:
    """Sans redescente le niveau ne baisse jamais ; avec, on revoit les trois crans permis en cours de passe."""

    def part_de_pages_a_trois_crans(redescente: float) -> float:
        r = _rejeu(RegleFixe(), redescente=redescente)
        premieres = [e for p in r.passes for e in p.episodes if e.tentative == 1]
        return sum(len(e.actions_possibles) == 3 for e in premieres) / len(premieres)

    sans, avec = part_de_pages_a_trois_crans(0.0), part_de_pages_a_trois_crans(0.5)
    assert avec > sans


def test_l_oracle_n_a_aucun_regret() -> None:
    oracle = gb.faire_oracle()
    r = _rejeu(None, oracle=oracle)
    blocs = c.blocs_de(r.passes, HOTES, charger())
    assert sum(b["regret_complete"] for b in blocs.values()) < 1e-9
    assert all(CRANS.index(e.action) >= 0 for p in r.passes for e in p.episodes)
    autre = c.blocs_de(_rejeu(RegleFixe()).passes, HOTES, charger())
    assert sum(b["regret_complete"] for b in autre.values()) > 0.0


def test_la_chaine_et_les_reperes_sont_ceux_du_protocole() -> None:
    assert gb.CHAINE == ("http", "navigateur", "auto-regles", "auto-memoire", "auto-bandit")
    assert gb.REPERES == ("hasard", "oracle")
    assert gb.GRAINES[0] > 700 and gb.HOTES_TEST[0] > 649
    gb.controler()
