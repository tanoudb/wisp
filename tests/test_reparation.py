"""Étape 6 : signatures, détection de la casse, relocalisation (HTML et JSON), trace des versions. Sans réseau :
les pages sont écrites ici et la lecture est un dictionnaire d'adresses."""

from __future__ import annotations

import json
import re

import pytest
import yaml

from wisp import reparation as rep
from wisp.boucle import Options
from wisp.parcours import Reponse
from wisp.qualite import SpecChamp
from wisp.recettes import extraire, lire_texte

CHAMPS = [SpecChamp("titre"), SpecChamp("prix", "nombre"), SpecChamp("ville"), SpecChamp("lien", "lien")]
RACINE = "http://127.0.0.1:1"
VILLES = ("Lyon", "Nantes", "Lille", "Rennes", "Dijon")


def carte(i, classes, *, ville=True, ordre="normal"):
    titre = f'<a class="{classes["lien"]}" href="/fiche/{i}"><h2 class="{classes["titre"]}">Maison {i}</h2></a>'
    prix = f'<span class="{classes["prix"]}">{100 + i} 000 €</span>'
    lieu = f'<span class="{classes["ville"]}">{VILLES[i % 5]}</span>' if ville else ""
    corps = f"{lieu}{titre}{prix}" if ordre == "ville-d-abord" else f"{titre}{prix}{lieu}"
    return f'<article class="{classes["bloc"]}">{corps}</article>'


ANCIENNES = {"bloc": "annonce", "titre": "titre", "prix": "prix", "ville": "ville", "lien": "lien"}
NOUVELLES = {"bloc": "k9", "titre": "t7", "prix": "m3", "ville": "l5", "lien": "u1"}


def page(classes, n=8, **options):
    corps = "".join(carte(i, classes, **options) for i in range(1, n + 1))
    return f"<html><head><title>Annonces</title></head><body><main>{corps}</main></body></html>"


RECETTE = f"""recette: 1
nom: essai
autorisation: banc local
moteur: http
hotes: [127.0.0.1]
depart: [{{url: '{RACINE}/', type: liste}}]
pages:
  liste:
    url: '^/$'
    enregistrements:
      - collection: annonces
        cle: [lien]
        similaires: "article.annonce"
        champs:
          titre: "h2.titre"
          prix: {{css: "span.prix", format: nombre}}
          ville: "span.ville"
          lien: {{css: "a.lien", attribut: href, lien: true}}
"""


def lecteur(pages):
    def lire(adresse):
        corps = pages.get(adresse)
        return Reponse(200, adresse, corps, 1.0) if corps is not None else Reponse(404, adresse, "", 1.0)

    return lire


def lignes_de(texte, html):
    recette = lire_texte(texte, "essai")
    return [e.donnees for e in extraire(recette, html, f"{RACINE}/", "liste").enregistrements]


@pytest.fixture
def signatures():
    html = page(ANCIENNES)
    lignes = lignes_de(RECETTE, html)
    return rep.memoriser(RECETTE, [("liste", f"{RACINE}/", html)], lignes, methode="M6")


# ── Les moules ──────────────────────────────────────────────────────────────────────────────────────


def test_le_moule_d_une_valeur():
    assert rep.forme("125 000 €") == "9 9 €"
    assert rep.forme("Maison 3") == "Aa 9"
    assert rep.forme("Lyon") == "Aa"
    assert rep.forme("http://x.test/fiche/1") == "adresse"
    assert rep.forme("") == "vide"
    assert rep.genre(102500.0) == "nombre"
    assert rep.genre("102 500 €") == "montant"
    assert rep.genre("Lyon") == "mot"


# ── Mémoriser ───────────────────────────────────────────────────────────────────────────────────────


def test_chaque_champ_a_une_signature(signatures):
    assert set(signatures.champs) == {"titre", "prix", "ville", "lien"}
    assert signatures.volume == 8 and signatures.collection == "annonces" and signatures.methode == "M6"
    prix = signatures.champs["prix"]
    assert prix.source == "html" and prix.balise == "span" and prix.formes == {"9 9 €": 1.0}
    assert prix.completude == 1.0 and prix.exemples[0] == "101 000 €"
    assert signatures.champs["lien"].attribut == "href" and signatures.champs["lien"].genres == {"adresse": 1.0}


def test_les_signatures_se_relisent_a_l_identique(signatures, tmp_path):
    rep.ecrire(tmp_path, signatures)
    assert rep.lire(tmp_path) == signatures
    assert rep.lire(tmp_path / "absent") is None
    (tmp_path / rep.FICHIER_SIGNATURES).write_text("pas du json", encoding="utf-8")
    assert rep.lire(tmp_path) is None


# ── Détecter ────────────────────────────────────────────────────────────────────────────────────────


def qualite(lignes, **completude):
    return {"verdict": "ACCEPTÉ", "collections": {"annonces": {"lignes": lignes, "completude": completude}}}


def test_une_recolte_comme_avant_n_est_pas_cassee(signatures):
    casse = rep.detecter(signatures, qualite(8, titre=1, prix=1, ville=1, lien=1), None)
    assert casse.vide


def test_un_champ_qui_se_vide_est_une_casse(signatures):
    casse = rep.detecter(signatures, qualite(8, titre=1, prix=1, ville=0.5, lien=1), None)
    assert list(casse.champs) == ["ville"] and "effondrée" in casse.champs["ville"]
    petite = rep.detecter(signatures, qualite(8, titre=1, prix=1, ville=0.85, lien=1), None)
    assert petite.vide  # 15 points : sous le seuil des 20 points


def test_un_volume_qui_chute_est_une_casse(signatures):
    casse = rep.detecter(signatures, qualite(4, titre=1, prix=1, ville=1, lien=1), None)
    assert casse.volume and "8 à 4" in casse.volume and not casse.champs


def test_des_valeurs_d_une_autre_forme_sont_une_casse(signatures):
    lignes = [
        {"titre": f"Maison {i}", "prix": "Voir le détail", "ville": "Lyon", "lien": f"{RACINE}/fiche/{i}"}
        for i in range(8)
    ]
    casse = rep.detecter(signatures, qualite(8, titre=1, prix=1, ville=1, lien=1), lignes)
    assert list(casse.champs) == ["prix"] and "autre forme" in casse.champs["prix"]


# ── Réparer : HTML ──────────────────────────────────────────────────────────────────────────────────


def reparer(signatures, pages, **options):
    return rep.reparer(RECETTE, signatures, CHAMPS, lire=lecteur(pages), raison="essai", **options)


def test_des_classes_renommees_sont_retrouvees_par_la_signature(signatures):
    html = page(NOUVELLES)
    r = reparer(signatures, {f"{RACINE}/": html})
    assert {c.champ for c in r.changements} == {"prix", "ville"} or {c.champ for c in r.changements} >= {
        "prix",
        "ville",
    }
    assert all(c.score >= rep.SEUIL_ACCEPTE for c in r.changements)
    assert r.non_retrouves == [] and r.a_verifier == []
    lignes = lignes_de(r.texte, html)
    assert len(lignes) == 8
    assert lignes[0] == {"titre": "Maison 1", "prix": 101000, "ville": "Nantes", "lien": f"{RACINE}/fiche/1"}
    assert "# Recette réparée par Wisp (version 2)" in r.texte


def test_un_champ_deplace_est_retrouve(signatures):
    html = page(ANCIENNES)
    for i in range(1, 9):  # la ville quitte la fin de la carte : en tête, sous une autre balise et sans la classe
        html = html.replace(f'<span class="ville">{VILLES[i % 5]}</span></article>', "</article>", 1)
        html = html.replace(
            f'<article class="annonce"><a class="lien" href="/fiche/{i}">',
            f'<article class="annonce"><small class="loc">{VILLES[i % 5]}</small><a class="lien" href="/fiche/{i}">',
            1,
        )
    r = reparer(signatures, {f"{RACINE}/": html})
    assert [c.champ for c in r.changements] == ["ville"]
    assert lignes_de(r.texte, html)[2]["ville"] == "Rennes"


def test_un_champ_disparu_reste_vide_et_c_est_dit(signatures):
    html = page(NOUVELLES, ville=False)
    r = reparer(signatures, {f"{RACINE}/": html})
    assert [m.split(" : ")[0] for m in r.non_retrouves] == ["ville"]
    assert "ville" not in yaml.safe_load(r.texte)["pages"]["liste"]["enregistrements"][0]["champs"]
    lignes = lignes_de(r.texte, html)
    assert len(lignes) == 8 and all("ville" not in ligne for ligne in lignes)  # jamais une autre valeur à sa place
    assert any("non retrouvé" in ligne and "jamais deviné" in ligne for ligne in r.lignes())


def test_deux_candidats_aussi_probables_ne_sont_pas_departages(signatures):
    # Une seconde ville, de même forme et de même rang à peu de chose près : rien ne départage les deux, le champ reste
    # vide plutôt que de prendre la mauvaise.
    suivante = {v: VILLES[(k + 1) % 5] for k, v in enumerate(VILLES)}
    html = re.sub(
        r'<span class="l5">(\w+)</span></article>',
        lambda m: m.group(0).replace("</article>", f'<span class="r2">{suivante[m.group(1)]}</span></article>'),
        page(NOUVELLES),
    )
    r = reparer(signatures, {f"{RACINE}/": html})
    assert "ville" not in {c.champ for c in r.changements}
    assert any(m.startswith("ville : ambigu") for m in r.non_retrouves)
    assert all("ville" not in ligne for ligne in lignes_de(r.texte, html))


def test_une_page_de_depart_illisible_sans_recours_est_irreparable(signatures):
    with pytest.raises(rep.Irreparable, match="404"):
        reparer(signatures, {})


def test_une_page_inchangee_n_est_pas_a_reparer(signatures):
    with pytest.raises(rep.SansCasse):
        reparer(signatures, {f"{RACINE}/": page(ANCIENNES)})


def test_la_methode_est_refaite_quand_la_page_de_depart_ne_se_lit_plus(signatures):
    html = page(NOUVELLES)
    appels = []

    def refaire():
        appels.append(1)
        from wisp.fabrique import Fabrication
        from wisp.plan import Methode

        texte = (
            RECETTE.replace("article.annonce", "article.k9")
            .replace("h2.titre", "h2.t7")
            .replace("span.prix", "span.m3")
            .replace("span.ville", "span.l5")
            .replace("a.lien", "a.u1")
        )
        recette = lire_texte(texte, "refaite")
        return Fabrication(
            Methode.M6,
            recette,
            texte,
            par_champ={"titre": 1.0, "prix": 1.0, "ville": 1.0, "lien": 1.0},
            modeles=[("liste", f"{RACINE}/", html)],
        )

    r = reparer(signatures, {}, refaire=refaire)
    assert appels == [1] and r.methode_refaite == "M6" and r.non_retrouves == []
    assert len(lignes_de(r.texte, html)) == 8


# ── Réparer : JSON ──────────────────────────────────────────────────────────────────────────────────

RECETTE_JSON = f"""recette: 1
nom: api
autorisation: banc local
moteur: http
hotes: [127.0.0.1]
depart: [{{url: '{RACINE}/api/annonces', type: api}}]
pages:
  api:
    url: '^/api/annonces$'
    reponse: json
    enregistrements:
      - collection: annonces
        cle: [lien]
        json: {{bloc: reponse, elements: '[*]'}}
        champs:
          titre: {{json: titre}}
          prix: {{json: prix, format: nombre}}
          ville: {{json: ville}}
          lien: {{json: lien, lien: true}}
"""


def api(cles, n=8, sans=()):
    elements = [
        {
            cles["titre"]: f"Maison {i}",
            cles["prix"]: 100000 + 2500 * i,
            cles["ville"]: VILLES[i % 5],
            cles["lien"]: f"{RACINE}/fiche/{i}",
        }
        for i in range(1, n + 1)
    ]
    return json.dumps([{k: v for k, v in e.items() if k not in sans} for e in elements])


@pytest.fixture
def signatures_json():
    corps = api({c: c for c in ("titre", "prix", "ville", "lien")})
    recette = lire_texte(RECETTE_JSON, "api")
    lignes = [e.donnees for e in extraire(recette, corps, f"{RACINE}/api/annonces", "api").enregistrements]
    return rep.memoriser(RECETTE_JSON, [("api", f"{RACINE}/api/annonces", corps)], lignes, methode="M1")


def test_une_cle_json_changee_est_retrouvee(signatures_json):
    corps = api({"titre": "intitule", "prix": "montant_eur", "ville": "localite", "lien": "url_fiche"})
    r = rep.reparer(
        RECETTE_JSON, signatures_json, CHAMPS, lire=lecteur({f"{RACINE}/api/annonces": corps}), raison="essai"
    )
    assert {c.champ: c.apres for c in r.changements} == {
        "titre": "intitule",
        "prix": "montant_eur",
        "ville": "localite",
        "lien": "url_fiche",
    }
    recette = lire_texte(r.texte, "réparée")
    lignes = [e.donnees for e in extraire(recette, corps, f"{RACINE}/api/annonces", "api").enregistrements]
    assert lignes[0] == {"titre": "Maison 1", "prix": 102500, "ville": "Nantes", "lien": f"{RACINE}/fiche/1"}


def test_un_champ_en_liste_casse_n_est_jamais_devine():
    en_liste = '          villes: {css: "span.ville", tous: true}\n'
    texte = RECETTE.replace('          ville: "span.ville"\n', '          ville: "span.ville"\n' + en_liste)
    ancienne = page(ANCIENNES)
    signatures = rep.memoriser(texte, [("liste", f"{RACINE}/", ancienne)], lignes_de(texte, ancienne), methode="M6")
    assert "villes" in signatures.champs and signatures.champs["villes"].tous
    r = rep.reparer(texte, signatures, CHAMPS, lire=lecteur({f"{RACINE}/": page(NOUVELLES)}), raison="essai")
    assert any(m.startswith("villes : champ en liste") for m in r.non_retrouves)
    assert "villes" not in yaml.safe_load(r.texte)["pages"]["liste"]["enregistrements"][0]["champs"]
    assert {c.champ for c in r.changements} >= {"ville", "prix"}


def test_une_cle_json_disparue_reste_vide(signatures_json):
    corps = api(
        {"titre": "intitule", "prix": "montant_eur", "ville": "localite", "lien": "url_fiche"}, sans=("localite",)
    )
    r = rep.reparer(
        RECETTE_JSON, signatures_json, CHAMPS, lire=lecteur({f"{RACINE}/api/annonces": corps}), raison="essai"
    )
    assert [m.split(" : ")[0] for m in r.non_retrouves] == ["ville"]
    assert "ville" not in yaml.safe_load(r.texte)["pages"]["api"]["enregistrements"][0]["champs"]


# ── Garder la trace ─────────────────────────────────────────────────────────────────────────────────


def test_l_ancienne_recette_est_gardee_et_la_raison_ecrite(signatures, tmp_path):
    html = page(NOUVELLES)
    r = reparer(signatures, {f"{RACINE}/": html})
    (tmp_path / "recette.yaml").write_text(RECETTE, encoding="utf-8")
    assert rep.ecrire_version(tmp_path, RECETTE, r, signatures) == 2
    assert (tmp_path / "recette.v1.yaml").read_text(encoding="utf-8") == RECETTE
    assert "version 2" in (tmp_path / "recette.yaml").read_text(encoding="utf-8").splitlines()[0]
    journal = json.loads((tmp_path / rep.FICHIER_JOURNAL).read_text(encoding="utf-8"))
    assert journal[0]["version"] == 2 and journal[0]["raison"] == "essai" and journal[0]["changements"]
    assert rep.lire(tmp_path).version == 2
    # une seconde réparation garde la version 2 et écrit la 3
    (tmp_path / "recette.yaml").write_text(r.texte, encoding="utf-8")
    assert rep.ecrire_version(tmp_path, r.texte, r, signatures) == 3
    assert (tmp_path / "recette.v2.yaml").is_file() and len(
        json.loads((tmp_path / rep.FICHIER_JOURNAL).read_text())
    ) == 2


# ── La commande ─────────────────────────────────────────────────────────────────────────────────────


def test_un_defi_ou_un_refus_n_est_pas_une_casse_de_la_recette():
    from wisp.boucle import _arret_externe

    assert _arret_externe({"arret": {"signe": "defi", "page": "x"}}) == "defi"
    assert _arret_externe({"arret": {"signe": "refus_explicite"}}) == "refus_explicite"
    assert _arret_externe({"arret": None}) is None
    assert _arret_externe({}) is None


def test_l_option_reparer_existe(tmp_path):
    from wisp import cli

    args = cli.construire_parser_demande().parse_args(["prix et lien", "http://127.0.0.1:1/", "--reparer"])
    assert args.reparer is True
    assert Options(sortie=tmp_path).reparer is False
