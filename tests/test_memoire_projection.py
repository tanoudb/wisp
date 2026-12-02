"""Projection en liste blanche : chemins sans valeurs, motifs en codes fermés, empreintes salées."""

from __future__ import annotations

import stat

from wisp.blocage import Verdict, juger
from wisp.memoire.projection import MOTIFS, hacher, modele_de_chemin, motif_code


def test_modele_de_chemin_retire_requete_et_chiffres():
    assert modele_de_chemin("https://Ex.fr/annonce/12345?prix=300000#a") == "ex.fr/annonce/{n}"
    assert modele_de_chemin("http://ex.fr/" + "a" * 30 + "/b") == "ex.fr/{x}/b"
    assert modele_de_chemin("http://ex.fr") == "ex.fr/"


def test_motif_code_ne_rend_jamais_le_texte():
    verdicts = [
        Verdict("bloque", "refus motivé « MARQUEUR-7f3a »"),
        Verdict("defi", "page de défi (MARQUEUR-7f3a)", "MARQUEUR-7f3a"),
        Verdict("vide", "contenu attendu absent : MARQUEUR-7f3a"),
        Verdict("limite", "MARQUEUR-7f3a"),
        Verdict("ok", "MARQUEUR-7f3a"),
        juger(403, {}, "<html><body>MARQUEUR-7f3a Forbidden</body></html>"),
        None,
    ]
    for verdict in verdicts:
        code = motif_code(verdict, 403)
        assert code in MOTIFS and "MARQUEUR" not in code
    assert motif_code(Verdict("bloque", "refus annoncé par le site (bannissement)")) == "bannissement"
    assert motif_code(Verdict("defi", "widget turnstile dans la page", "turnstile")) == "captcha"


def test_hacher_stable_et_sale(_memoire_isolee, tmp_path):
    a, b = hacher("ex.fr/annonce/{n}"), hacher("ex.fr/annonce/{n}")
    assert a == b and len(a) == 16 and int(a, 16) >= 0
    sel = _memoire_isolee / "sel"
    assert sel.is_file() and stat.S_IMODE(sel.stat().st_mode) == 0o600
    autre = hacher("ex.fr/annonce/{n}", tmp_path / "ailleurs")  # une autre installation, un autre sel
    assert autre != a
    import hashlib

    assert a != hashlib.sha256(b"ex.fr/annonce/{n}").hexdigest()[:16]  # jamais l'empreinte nue
