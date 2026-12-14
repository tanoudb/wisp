"""Le proxy de sortie du transport rapide, lu dans l'environnement (décision du 14/12/2026, carte `t_b716dff0`).

Ce que ces tests montrent, sans réseau hors de la machine :
- `HTTP_PROXY` est lu dans **les deux casses** (le transport `empreinte` ne lisait que `http_proxy` en
  minuscules, d'où une variable posée qui ne voyait rien) ;
- `WISP_PROXY` (la variable de Wisp, celle du Chrome du moteur) passe avant tout, pour les deux schémas ;
- `HTTPS_PROXY` vaut pour https seulement, `ALL_PROXY` est le repli des deux ;
- `NO_PROXY` dit ce qui reste direct : `*`, un nom et ses sous-domaines, `.exemple.fr`, `*.exemple.fr`,
  `hôte:port`, une IP ; un réseau (`10.0.0.0/8`) n'est pas lu, et un avis le dit ;
- une valeur qui n'est pas un proxy HTTP(S) (`socks5://…`) n'est jamais prise pour un proxy : elle est dite ;
- une adresse avec identifiant est montrée masquée (`masquer`, `dire`) : jamais un mot de passe dans un rapport.
"""

from __future__ import annotations

import httpx
import pytest
from httpx._utils import URLPattern

from wisp.proxy_environnement import Direct, Proxys, masquer, montages_httpx, reglages

PROXY = "http://proxy.exemple:3128"


def test_rien_dans_l_environnement_ne_change_rien():
    proxys = reglages({})
    assert proxys == Proxys()
    assert not proxys.actif()
    assert proxys.pour("http://exemple.fr/page") is None
    assert proxys.dire() is None


def test_http_proxy_en_majuscules_est_lu():
    """Mesuré le 14/12 : le proxy posé en `HTTP_PROXY` (majuscules) ne voyait rien, le transport par défaut
    (`empreinte`) ne lisant que `http_proxy` en minuscules."""
    proxys = reglages({"HTTP_PROXY": PROXY})
    assert proxys.http == PROXY and proxys.https is None
    assert proxys.pour("http://exemple.fr/page") == PROXY
    assert proxys.pour("https://exemple.fr/page") is None  # `HTTPS_PROXY` n'est pas posé : https reste direct


def test_http_proxy_en_minuscules_est_lu_de_meme():
    assert reglages({"http_proxy": PROXY}).pour("http://exemple.fr/page") == PROXY


def test_une_adresse_qui_n_est_pas_http_ne_sort_pas_par_le_proxy():
    """Le périmètre refuse déjà un autre schéma ; le proxy ne s'applique qu'à http et https, dit pareil."""
    proxys = reglages({"HTTP_PROXY": PROXY})
    assert proxys.pour("ftp://exemple.fr/fichier") is None
    assert proxys.pour("file:///tmp/page.html") is None


def test_https_proxy_vaut_pour_https_seulement():
    proxys = reglages({"https_proxy": "http://proxy.exemple:3129"})
    assert proxys.pour("https://exemple.fr/page") == "http://proxy.exemple:3129"
    assert proxys.pour("http://exemple.fr/page") is None


def test_all_proxy_est_le_repli_des_deux_schemas():
    proxys = reglages({"ALL_PROXY": PROXY})
    assert proxys.pour("http://exemple.fr/page") == PROXY
    assert proxys.pour("https://exemple.fr/page") == PROXY


def test_wisp_proxy_passe_avant_les_variables_standard():
    """Le transport rapide est le même visiteur que le Chrome du moteur : `WISP_PROXY` est sa variable, et elle
    passe avant tout, pour les deux schémas."""
    proxys = reglages({"WISP_PROXY": PROXY, "HTTP_PROXY": "http://autre.exemple:8080"})
    assert proxys.pour("http://exemple.fr/page") == PROXY
    assert proxys.pour("https://exemple.fr/page") == PROXY


def test_une_adresse_sans_schema_prend_http():
    proxys = reglages({"HTTP_PROXY": "proxy.exemple:3128"})
    assert proxys.http == PROXY


@pytest.mark.parametrize("valeur", ["socks5://proxy.exemple:1080", "socks5h://proxy.exemple:1080", "pas une adresse:"])
def test_une_valeur_qui_n_est_pas_un_proxy_http_est_dite(valeur):
    """Un proxy que les deux transports ne savent pas lire n'est jamais pris pour un proxy : l'avis le dit (le
    transport `nu` n'a pas de client SOCKS sans `socksio`, et les deux transports doivent faire la même chose)."""
    proxys = reglages({"HTTP_PROXY": valeur})
    assert not proxys.actif() and proxys.http is None
    assert proxys.avis and valeur.split(":")[0] in proxys.avis[0]
    assert proxys.pour("http://exemple.fr/page") is None


def test_no_proxy_etoile_laisse_tout_direct():
    proxys = reglages({"HTTP_PROXY": PROXY, "NO_PROXY": "*"})
    assert not proxys.actif()
    assert proxys.pour("http://exemple.fr/page") is None
    assert proxys.motifs() == []


def test_no_proxy_couvre_le_nom_et_ses_sous_domaines():
    proxys = reglages({"HTTP_PROXY": PROXY, "NO_PROXY": "exemple.fr"})
    assert proxys.pour("http://exemple.fr/page") is None
    assert proxys.pour("http://www.exemple.fr/page") is None
    assert proxys.pour("http://malexemple.fr/page") == PROXY


@pytest.mark.parametrize("entree", [".exemple.fr", "*.exemple.fr"])
def test_no_proxy_couvre_le_point_et_l_etoile(entree):
    proxys = reglages({"HTTP_PROXY": PROXY, "no_proxy": entree})
    assert proxys.directes == (Direct("exemple.fr"),)
    assert proxys.pour("http://exemple.fr/page") is None
    assert proxys.pour("http://www.exemple.fr/page") is None
    assert proxys.pour("http://exemple.fr.invalid/page") == PROXY


def test_no_proxy_avec_un_port_ne_couvre_que_ce_port():
    proxys = reglages({"HTTP_PROXY": PROXY, "NO_PROXY": "exemple.fr:8081"})
    assert proxys.pour("http://exemple.fr:8081/page") is None
    assert proxys.pour("http://exemple.fr:8082/page") == PROXY
    assert proxys.pour("http://exemple.fr/page") == PROXY  # le port par défaut n'est pas celui de l'entrée


def test_no_proxy_couvre_la_boucle_locale():
    proxys = reglages({"HTTP_PROXY": PROXY, "NO_PROXY": "127.0.0.1,localhost,::1"})
    assert proxys.pour("http://127.0.0.1:8000/page") is None
    assert proxys.pour("http://localhost/page") is None
    assert proxys.pour("http://[::1]:8000/page") is None
    # `0:0:0:0:0:0:0:1` est la même adresse, écrite autrement
    assert proxys.pour("http://[0:0:0:0:0:0:0:1]:8000/page") is None


def test_no_proxy_avec_un_reseau_est_dit_et_non_lu():
    """`10.0.0.0/8` n'est pas un hôte : les deux transports ne savent pas l'exprimer, l'entrée est dite."""
    proxys = reglages({"HTTP_PROXY": PROXY, "NO_PROXY": "10.0.0.0/8"})
    assert proxys.directes == ()
    assert any("10.0.0.0/8" in avis for avis in proxys.avis)
    assert proxys.pour("http://10.1.2.3/page") == PROXY


def test_les_motifs_httpx_disent_la_meme_chose_que_le_direct():
    """Une seule règle pour les deux transports : chaque motif de montage de `httpx` couvre exactement ce que
    `direct()` couvre (un test, sinon les deux transports divergeraient en silence)."""
    proxys = reglages(
        {
            "HTTP_PROXY": PROXY,
            "NO_PROXY": "127.0.0.1,localhost,::1,exemple.fr,autre.exemple:8081,[::1]:9000",
        }
    )
    adresses = [
        "http://127.0.0.1:8000/page",
        "http://localhost:8000/page",
        "http://exemple.fr/page",
        "http://www.exemple.fr/page",
        "http://malexemple.fr/page",
        "http://autre.exemple:8081/page",
        "http://autre.exemple:8082/page",
        "http://[::1]:9000/page",
        "http://[::1]:9001/page",
        "https://exemple.fr/page",
    ]
    motifs = [URLPattern(motif) for motif in proxys.motifs()]
    for adresse in adresses:
        url = httpx.URL(adresse)
        hote = url.host or ""
        port = url.port or (443 if url.scheme == "https" else 80)
        monte = any(motif.matches(url) for motif in motifs)
        assert monte == proxys.direct(hote, port), adresse


def test_le_rapport_montre_le_proxy_masque():
    proxys = reglages({"HTTP_PROXY": "http://utilisateur:motdepasse@proxy.exemple:3128"})
    assert proxys.pour("http://exemple.fr/page") == "http://utilisateur:motdepasse@proxy.exemple:3128"
    dire = proxys.dire()
    assert dire is not None
    assert dire["http"] == "http://***@proxy.exemple:3128"
    assert "motdepasse" not in str(dire)


def test_masquer_une_adresse_sans_identifiant_la_rend_telle_quelle():
    assert masquer(PROXY) == PROXY
    assert masquer("http://utilisateur@proxy.exemple:3128") == "http://***@proxy.exemple:3128"


def test_les_montages_httpx_ne_sont_poses_que_si_un_proxy_s_applique():
    limites = httpx.Limits()
    assert montages_httpx(Proxys(), verify=True, limits=limites) is None
    assert montages_httpx(reglages({"NO_PROXY": "*", "HTTP_PROXY": PROXY}), verify=True, limits=limites) is None
    monts = montages_httpx(reglages({"HTTP_PROXY": PROXY, "NO_PROXY": "exemple.fr"}), verify=True, limits=limites)
    assert monts is not None and set(monts) == {"http://", "all://*exemple.fr"}
