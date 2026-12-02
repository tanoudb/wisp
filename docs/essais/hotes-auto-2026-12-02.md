# Essai réel : hôtes par joker (`*.toscrape.com`), 2026-12-02

But : vérifier qu'une recette n'a plus besoin d'être éditée quand un site met ses pages sur des sous-domaines, sans
ouvrir le périmètre à d'autres sites.

Site : `http://toscrape.com/`, une page d'accueil qui renvoie vers `books.toscrape.com` et `quotes.toscrape.com` (bacs
à sable publiés pour s'entraîner au scraping). Seuls accès réseau : ces trois hôtes (pages et `robots.txt`). Moteur
`http`, rythme courtois (0,5 à 3 s entre deux pages). Recette : `exemples/toscrape-hotes.yaml` (départ `toscrape.com`,
2 pages de liste au plus par sous-site : `bornes.par_type`).

## 1. Avec `hotes: [toscrape.com, "*.toscrape.com"]`

`uv run wisp recolte lancer exemples/toscrape-hotes.yaml`

| Mesure | Résultat |
|---|---|
| Pages lues | **5** : 1 accueil, 2 `liste_livres` (books.toscrape.com), 2 `liste_citations` (quotes.toscrape.com) |
| Enregistrements | 40 livres, 20 citations |
| Échecs, alertes de lecture | 0, 0 |
| Liens hors périmètre | 0 |
| `robots.txt` lus | **3**, un par hôte : `toscrape.com`, `books.toscrape.com`, `quotes.toscrape.com` (les trois en 404 : tout permis) |
| Durée | 3,0 s (passe 1) ; 4,0 s (même récolte relancée avec `--tout-refaire`, passe 2) |

Les trois `robots.txt` sont dans `resume.json` (`robots_origines`), lus chacun avant la première page de son hôte.

## 2. Avec `hotes: [toscrape.com]` seulement (même recette, joker retiré)

| Mesure | Résultat |
|---|---|
| Pages lues | **1** (l'accueil) ; **0** page de books ni de quotes |
| Liens hors périmètre écartés | **6**, aucun suivi : 3 vers `books.toscrape.com`, 3 vers `quotes.toscrape.com` |
| `robots.txt` lus | 1 (`toscrape.com`) : aucune requête vers les sous-sites |

La fin de la récolte, et `wisp recolte etat`, donnent le compte par hôte et la phrase à copier :

```
Liens hors périmètre écartés : 6, par hôte :
  3 vers books.toscrape.com : ajoutez --hote books.toscrape.com
  3 vers quotes.toscrape.com : ajoutez --hote quotes.toscrape.com
```

(`wisp recolte etat <nom> --json` donne `hors_site_hotes` : `total`, `hotes` (les 5 premiers) et `autres`.)

## 3. `--hote` à la place d'éditer la recette (reprise comprise)

Recette sans joker, `--hote "*.toscrape.com" --pages-max 2` : 2 pages lues (l'accueil et la première liste de livres),
puis `wisp recolte reprendre toscrape-hotes` **sans répéter `--hote`** :

- la reprise annonce `Périmètre de la reprise : les hôtes de la recette, plus ceux de --hote : *.toscrape.com.` ;
- elle va au bout : 5 pages, 40 livres, 20 citations, 0 lien hors périmètre ;
- `etat --json` : `"hotes_en_plus": ["*.toscrape.com"]` ; le fichier de la recette n'a pas été modifié.

## Ce qui n'est pas couvert par cet essai

Les redirections vers un autre hôte, le sitemap et le verrou réseau du navigateur ne sont pas exercés sur ce site
(toscrape.com ne redirige pas et n'a pas de sitemap) : ils sont couverts par les tests (`tests/test_hotes.py`,
`tests/test_hotes_parcours.py`), sans réseau.
