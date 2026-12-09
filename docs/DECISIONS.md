# Décisions de Wisp

Format : `D-xx — date — décision (pourquoi)`. Une décision remplacée est barrée tout de suite, avec renvoi vers la
nouvelle. La numérotation continue celle du registre du labo (dernier numéro avant celui-ci : D-140 ; D-139 : aucun
solveur de CAPTCHA, aucune forge de jeton).

- **D-141 — 09/12/2026 — `wisp recolte lancer --godmode` : un mode sans garde-fou configurable, lignes dures intactes.**
  Éteint par défaut. Il lève les garde-fous **configurables** : robots.txt (ignoré même si la recette dit
  `robots: {respecter: true}` ou si `--robots` est passé), ligne `autorisation` de la recette non exigée et verrou
  d'hôtes ouvert (`*`), rythme `libre` (aucun délai, aucun plafond par heure, aucun `Crawl-delay`), aucune borne de
  volume de la recette (`bornes.pages_max` et `par_type` ; `--pages-max` seulement si l'utilisateur le passe), abandons
  « mous » de la sentinelle (pages sans leur sélecteur requis, trop d'échecs : la passe va au bout). Appliqué après la
  recette et les options (il l'emporte), gardé dans l'état de la passe (une reprise reste en godmode), annoncé par une
  ligne d'avertissement à l'écran et noté `godmode: true` dans `resume.json`. **Famille 2 (solveur/forge, D-139)
  inchangée ; point d'extension solveur externe NON inclus.** godmode ne touche ni `--defis` ni `resoudre_defis`, ne
  crée aucun chemin de franchissement : un vrai défi, un CAPTCHA, un refus (401, 403, 407, 429, 503), un bannissement ou
  une sortie du site arrêtent la passe comme avant ; le ralentissement sur 429, 503 et `Retry-After` reste actif.
  godmode ne crée aucune autorisation : il enlève les limites techniques, pas le droit (affaire du propriétaire de la
  cible). Limite connue : avec `--identites`, l'ordonnanceur de visites (plage 8 h à 23 h, 120 pages par heure et 200
  par jour) n'est pas levé (réglages à part : `--plage`, `--pages-visite`, `--ecart`). L’équipe, à « j'aimerais qu'il y ait
  un mode sans garde-fou wisp godmode » : « oui » (pour ce périmètre précis : garde-fous configurables levés, lignes
  dures gardées). Pourquoi : la cible C3 (bac à sable DataDome autorisé) a un robots.txt `Disallow: /` ; le lanceur
  `scripts/c3_datadome.py --godmode` retire `--robots` et passe `--godmode`. Code : `src/wisp/godmode.py`, tests :
  `tests/test_godmode.py`.
