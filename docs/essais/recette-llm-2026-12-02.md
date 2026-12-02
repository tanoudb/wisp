# Essai réel : une recette écrite par un modèle local (2026-12-02)

Un modèle local (LM Studio, `qwen3.6-35b-a3b-mlx`, `http://127.0.0.1:1234/v1`) écrit la recette **une fois par site**
(`wisp recette proposer`), puis Wisp l'applique **sans modèle**. Sites touchés : `books.toscrape.com`,
`quotes.toscrape.com` et `www.scrapethissite.com/pages/simple/`, trois bacs à sable publiés pour s'entraîner au scraping.
Seuls ces sites ont reçu des requêtes : `robots.txt`, la page de départ, une fiche (books), puis la récolte du brouillon
et celle de la recette à la main. Le modèle ne reçoit jamais de requête vers un autre hôte que la machine.

## Ce que le modèle reçoit et rend

- **Un appel par site, zéro par page.** Une requête `POST /v1/chat/completions`, `temperature` 0, `max_tokens` 4000,
  `response_format` en `json_schema` strict.
- **Ce qu'il reçoit** (30 000 caractères au plus, schéma compris) : des consignes, le schéma de la réponse, puis un
  **échantillon compact** de chaque page (liste, et fiche si `--fiche`) : sans script, style ni commentaire, avec les
  blocs répétés regroupés par forme (trois exemplaires montrés, « [+80 autres blocs identiques] » pour le reste), les
  lignes de tableau toutes montrées, entre des délimiteurs `=== DÉBUT/FIN PAGE ===`. Le contenu de la page est présenté
  comme des données.
- **Ce qu'il rend** : seulement des sélecteurs CSS, des attributs, des formats, des motifs. Jamais d'hôte, de moteur, de
  rythme ni d'`autorisation` : Wisp les pose (rythme courtois, `autorisation` « À REMPLIR par un humain »).
- **Contrôle de Wisp** sur l'échantillon : champ qui ne lit rien → retiré avec alerte ; `requis` absent → retiré ; motif
  d'adresse élargi au chemin de la page d'échantillon ; liens hors hôte ou hors motif → une relance ; `lien_suivant` qui
  ne trouve rien → une relance, retiré avec alerte à la dernière chance. **Une seule relance** au plus, ensuite
  `RecetteLLMEchec` avec le motif.

## Ce qui a coupé le raisonnement

Le modèle « pense » avant de répondre : la pensée consomme le budget de jetons et allonge l'appel. Les options de désactivation du serveur
n'ont rien changé. Ce qui a marché : **préremplir la réponse de l'assistant avec `<think>\n\n</think>\n\n`**, plus
`response_format` strict. Sans pensée, la réponse tient en 200 à 1 200 jetons.

## Résultats (code final, un essai par site)

Comparaison du brouillon récolté à la recette écrite à la main (`exemples/`), champ par champ, sur les mêmes
enregistrements (retrouvés par la clé de la référence). « Juste » : valeur égale. « Souple » : la valeur attendue est
dans ce que le modèle a lu (22 dans « In stock (22 available) »).

| Site | Appels | Appel au modèle | Jetons de réponse | Récolte du brouillon | Champs justes | Champs souples |
|---|---|---|---|---|---|---|
| books (liste + fiche, 3 pages de liste, 30 fiches) | 1 | 14,8 s | 1 161 | 33 pages, 30 livres, 72,3 s | 60/120 (50 %) | 90/120 (75 %) |
| quotes | 1 | 2,3 s | 217 | 10 pages, 100 citations, 22,1 s | 300/300 (100 %) | 300/300 (100 %) |
| pays (scrapethissite `/pages/simple/`) | 1 | 2,8 s | 257 | 1 page, 250 pays, 0,8 s | 1000/1000 (100 %) | 998/1000 (99,8 %) |

- **books : le point faible.** Titre (30/30) et prix (30/30) justes. Le **stock** est lu en texte (« In stock (22
  available) ») au lieu d'un entier : juste au sens souple, faux au sens strict. La **note** (étoiles écrites en classe
  CSS, `class="star-rating Three"`) est **perdue** : le modèle a proposé `p.star-rating` en texte, Wisp l'a retiré (aucune
  valeur), alerte dans l'en-tête du brouillon. Les noms de champs sont en français (`titre`, `prix_ht`…) : le
  comparateur apparie par valeurs, pas par nom.
- **pays** : la référence est `exemples/pays-scrapethissite.yaml`, écrite à la main (`similaires: .country`). Les deux
  recettes lisent 250 pays ; deux superficies en notation `1.4E7` / `1.71E7` ne sont lues en nombre ni par l'une ni par
  l'autre (alerte de lecture, valeur gardée en texte), d'où 998 « souples ».
- **Nombre d'appels : 1 par site**, vérifié par le compteur du client (`1 appel(s)` dans la sortie de la commande).

## Itérations qui ont compté

1. **Échantillon par forme de bloc.** Premier échantillon : les premiers blocs de chaque balise. Sur scrapethissite, des
   `div.row` d'en-tête cachaient les blocs de données ; le modèle devinait des classes (`.capital`) et tous les champs
   étaient retirés. Regrouper par forme complète (balise, classe, enfants) a réglé le cas.
2. **Tableaux** : les `tr` cachés (2 sur 7) faisaient perdre des lignes ; les lignes de tableau sont toutes montrées.
3. **Nombres** : sans consigne, les nombres sortaient en texte (stock, note) ; la consigne « toute donnée numérique est un
   champ numérique » a fait passer books de 50 % à 75 % strict lors d'un essai précédent. **Au dernier essai le modèle
   ne l'a pas suivie pour le stock** : le résultat varie d'une exécution à l'autre (MLX n'est pas déterministe, même à
   température 0).
4. **`correspondance` en texte** (`One=1;Two=2`) : la forme liste d'objets sortait en `}, {` interminable.
5. **Motif d'adresse** : le motif du modèle refusait `/index.html` (relance à chaque essai) ; Wisp l'élargit lui-même.
6. **`lien_suivant` faux** (`nav.pager li.next a` sur quotes) : retiré en silence au début ; maintenant relance.

## Limites

- Trois sites de démonstration, simples et bien balisés : ces taux ne disent rien d'un site réel, avec des classes
  générées, du rendu côté navigateur ou une pagination par script.
- Un seul essai par site avec le code final. Un essai précédent de books donnait 75 % strict (stock juste), celui-ci
  50 % : l'écart est du bruit du modèle, pas une mesure.
- La recette à la main est la vérité : si elle se trompe, le modèle est jugé faux. La référence books n'a que quatre
  champs.
- Le contrôle ne voit que l'échantillon (une liste, une fiche) : un sélecteur juste sur la page d'exemple peut être faux
  ailleurs. Le brouillon se **relit** toujours avant de récolter ; l'`autorisation` est à remplir par un humain.
- Le repli `python -m wisp.sans_recette <url> --llm` n'est jamais automatique, et n'a été essayé que contre le faux serveur.
