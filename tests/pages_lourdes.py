"""Une page d'annonces lourde, comme celle d'un site d'annonces le 05/12/2026 (près de 1 Mo, 196 s de repérage) :
beaucoup de blocs répétés (cartes d'annonces, vignettes, filtres), des cartes profondément imbriquées avec des dizaines
d'éléments, du JSON volumineux. Écrite d'après la trace ; servie par les tests, jamais téléchargée."""

from __future__ import annotations


def _icone(i: int) -> str:
    return (
        f'<svg class="icone icone-{i % 5}" viewBox="0 0 24 24"><g><path d="M{i} 1l2 3-4 5z"/></g></svg>'
        if i % 2
        else f'<i class="picto picto-{i % 5}"><b></b></i>'
    )


def _carte(i: int, profondeur: int = 14, lignes: int = 8) -> str:
    """Une annonce : un emballage de `profondeur` divs, puis des lignes de détail aussi imbriquées."""
    debut = "".join(f'<div class="niveau niveau-{n % 4} bloc-{n}">' for n in range(profondeur))
    fin = "</div>" * profondeur
    details = "".join(
        f'<div class="ligne ligne-{k}"><div class="ligne-cadre"><span class="picto-cadre">{_icone(i + k)}</span>'
        f'<span class="etiquette">Critère {k}</span><span class="valeur">{(i * 7 + k) % 9} pièces</span></div></div>'
        for k in range(lignes)
    )
    return (
        f'<article class="annonce-carte carte-{i % 3}" data-id="{i}">{debut}'
        f'<a class="annonce-lien" href="/annonce/{i}">'
        f'<h3 class="annonce-titre">Maison {i % 6} pièces à Ville{i % 11}</h3></a>'
        f'<div class="annonce-prix"><span class="prix-valeur">{150000 + i * 1337} €</span>'
        f'<span class="prix-detail">dont honoraires {3 + i % 2} %</span></div>'
        f'<div class="annonce-lieu"><span class="ville">Ville{i % 11}</span>'
        f'<span class="cp">{33000 + i % 90}</span></div>'
        f"{details}{fin}</article>"
    )


def page_lourde(cartes: int = 30, vignettes: int = 400, profondeur: int = 14, lignes: int = 8) -> str:
    """Environ 1 Mo avec `cartes` annonces (profondes) et `vignettes` petits blocs répétés (carrousel, filtres)."""
    filtres = "".join(
        f'<li class="filtre"><label class="filtre-lib"><input type="checkbox" value="{i}">Option {i}</label>'
        f'<span class="filtre-n">({i % 50})</span></li>'
        for i in range(vignettes)
    )
    vignettes_html = "".join(
        f'<div class="vignette"><div class="v-cadre"><img src="/p/{i}.jpg" alt="Photo {i}">'
        f'<span class="v-leg">Vue {i}</span></div></div>'
        for i in range(vignettes)
    )
    donnees = ('{"cle":"' + "x" * 60 + '","n":1},') * 7000  # près de 450 Ko de JSON embarqué
    return (
        '<html><head><title>Acheter</title></head><body><header><nav><ul class="menu">'
        + "".join(f'<li class="menu-item"><a href="/m/{i}">Rubrique {i}</a></li>' for i in range(40))
        + f'</ul></nav></header><aside><ul class="filtres">{filtres}</ul></aside><main><section class="resultats">'
        + "".join(_carte(i, profondeur, lignes) for i in range(cartes))
        + f'</section><div class="carrousel">{vignettes_html}</div></main>'
        + f'<script type="application/json" id="donnees">[{donnees}{{}}]</script></body></html>'
    )
