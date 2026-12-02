# L'IA de Wisp : mémoire des sites, cerveau de décision, langage courant (conception du 02/12/2026)

Statut : **conception à faire approuver par l’équipe**. Rien n'est construit tant qu'il ne l'a pas validée.

## 1. L'intention
Wisp doit devenir un moteur d'acquisition qui **choisit lui-même la meilleure méthode** pour un site, avec le moins
d'intervention humaine, de temps et de coût. Aujourd'hui il sait faire beaucoup (blocage, montée de cran, débit,
JSON embarqué, API, sitemap, cache, identités qui se renouvellent), mais chaque récolte repart de zéro et les choix sont
des règles écrites à la main.

Choix de l’équipe (02/12) : reprendre l'approche de son projet **Spirale** (une IA maison qui apprend de ses expériences :
mémoire, modèle du monde, exploration, décision, juge séparé) pour faire l'IA de Wisp, en **approche A** :
- un **cerveau de décision maison**, petit, dans la lignée de Spirale, appris sur l'expérience de Wisp ;
- un **modèle de langue local existant** (Qwen 3.6 35B-A3B, servi par LM Studio sur `127.0.0.1:1234`) pour le langage ;
- la **mémoire des sites** comme matière première commune.
Ordre : **mémoire → cerveau de décision → langage courant**. Chaque partie est livrée, mesurée et fusionnée avant la
suivante.

## 2. Buts, non-buts, anti-buts
**Buts**
1. Wisp se souvient de chaque site : ce qui a marché, ce qui a bloqué, à quel rythme, avec quelle méthode.
2. Une deuxième récolte d'un site connu part directement de la bonne méthode et du bon rythme.
3. Sur un site inconnu, le cerveau choisit mieux que les règles fixes, et s'améliore à chaque récolte.
4. Une consigne en langage courant (« les prix, surfaces et villes des annonces de ce site ») donne une récolte sans
   recette écrite à la main (une recette validée est produite et mémorisée : 1 appel au modèle par site, 0 par page).

**Non-buts**
- Pas de grand modèle maison : le cerveau de décision fait de quelques milliers à quelques millions de paramètres.
- Pas d'entraînement d'un modèle de langue de zéro (l'affinage d'un petit modèle existant viendra peut-être plus tard,
  hors de ce document).
- Pas de calcul distribué ni de nuage : tout tourne sur le Mac.

**Anti-buts** (ce qui ferait échouer le projet même s'il « marche »)
- Le cerveau ne lève **jamais** une garde de sécurité : `robots.txt`, hôtes de la recette, refus et bannissements
  (arrêt), budget de renouvellement, option des défis. Il choisit **parmi** les actions permises, rien d'autre.
- Aucune décision sans trace : chaque choix est journalisé avec ses raisons (les signaux qui ont pesé).
- La mémoire ne garde **aucun contenu de page** ni donnée personnelle : des faits sur la méthode (statuts, verdicts,
  durées, fournisseurs reconnus, cran, rythme), jamais le texte récolté.
- Le cerveau doit pouvoir être coupé (`--sans-cerveau`) : Wisp retombe alors sur ses règles fixes d'aujourd'hui.

## 3. Contraintes
- Python 3.12, `uv`, dépôt privé ; aucun nom ni numéro de décision du laboratoire dans Wisp.
- Aucune dépendance lourde nouvelle sans raison écrite (le cerveau tient en NumPy ou en code pur ; MLX seulement si un
  réseau le justifie, mesures à l'appui).
- Tests sans réseau (faux site local, faux modèle de langue) ; les essais réels se limitent aux sites d'entraînement
  déjà utilisés (toscrape, scrapethissite, web-scraping.dev) et au laboratoire de mesure local.
- Spirale reste un projet de recherche à part : **on ne l'importe pas** comme dépendance (il bouge, ses tests ratent
  encore leurs contrôles) ; on **reprend ses idées et, si utile, des morceaux de code copiés avec leur provenance**
  (`PROVENANCE.md`).

## 4. Approches considérées (choix de l’équipe : A)
| | Approche | Ce qu'elle coûte | Ce qu'elle rapporte |
|---|---|---|---|
| **A** | Petit cerveau de décision maison (Spirale) + modèle de langue local existant | 3 parties à construire dans l'ordre | Décisions rapides, explicables, qui apprennent en continu ; langage de bonne qualité tout de suite |
| B | Un modèle maison d'environ 1B qui fait tout, entraîné de zéro | Milliards de mots, semaines de calcul, données que nous n'avons pas | Incertain ; moins bon que le modèle local pour le langage, trop gros pour décider |
| C | Affiner un petit modèle de langue (1 à 2 B) pour tout | Rapide | Pas « notre » IA ; un modèle de langue décide mal sur des chiffres et apprend mal en continu |

## 5. Partie 1 — La mémoire des sites
**Ce que c'est** : une base locale (SQLite, **une seule mémoire partagée par toutes les récoltes** de l'installation :
`outputs/memoire/sites.sqlite3`, ignorée par git) qui garde, **par hôte**, ce que Wisp a appris, et un journal
d'**épisodes** (une décision et son issue). Choix de l’équipe (02/12) : une seule mémoire, avec un mode pour isoler une mission.

**Mode sensible** (`--sensible`, sur toute commande de récolte) : la mission lit la mémoire partagée (elle profite de ce
qui est connu) mais n'y écrit rien ; ses faits et ses épisodes vont dans une mémoire à part
(`outputs/memoire/sensible-<nom de la recette>.sqlite3`) et n'entraînent jamais le modèle partagé. Plus tard, quand Wisp
aura une interface interactive à la manière de Claude Code, ce sera un de ses modes.

**Ce qu'elle garde, par hôte** : dernier profil (`wisp profiler`), fournisseurs reconnus, méthode qui a marché (cran
atteint, bloc JSON, adresse d'API, sitemap), montées de cran et leurs motifs, verdicts observés par cran, `Retry-After`
et 429 vus, rythme qui a tenu sans refus, nombre de pages avant un défi ou un bannissement par identité, validateurs
(ETag) présents ou non, recette validée (référence au fichier, pas le contenu des pages), dates.

**Un épisode** = (contexte, action, issue, coût) : le contexte est un vecteur de signaux connus avant d'agir (profil,
historique de l'hôte, type de page, cran courant, débit récent) ; l'action est un choix parmi une liste fermée (cran de
départ, tranche de délai, identité neuve ou non…) ; l'issue est le verdict (`ok|bloque|defi|limite|vide`) ; le coût est
le temps et les octets.

**La mémoire est faite pour entraîner le modèle du monde** (demande de l’équipe, 02/12) : chaque épisode est un exemple
d'entraînement complet (contexte chiffré connu avant d'agir, action, issue, coût, date, source : vraie récolte, faux site
ou laboratoire). Les vraies récoltes en produisent dès la partie 1, même sans cerveau actif : le modèle apprend de ce qui
s'est passé, sans rien essayer de risqué (l'exploration reste réglée au § 8, point 3).

**Qui l'écrit** : le parcours, l'escalade, le débit, le gestionnaire d'identités et le profileur, à la fin de chaque
page ou décision (écriture groupée, jamais bloquante pour la récolte ; une mémoire illisible est ignorée avec une
alerte, jamais une récolte arrêtée).

**Qui la lit, dès la partie 1 (sans IA)** : des règles simples qui exploitent la mémoire — démarrer au cran qui a marché,
au rythme qui a tenu, sur l'API ou le bloc JSON connus. C'est déjà un gain mesurable, et c'est le témoin qui servira à
juger le cerveau.

**Commandes** : `wisp memoire voir <hote>`, `wisp memoire oublier <hote>`, `wisp memoire exporter` (épisodes en JSON
Lines pour l'entraînement).

**Critère de fin** : sur le faux site et sur deux sites d'entraînement, la 2ᵉ récolte d'un site connu fait 0 montée de
cran inutile (contre au moins 1 à la première quand le site l'exige), atteint son premier enregistrement plus vite
(chiffres), et la mémoire ne contient aucun texte de page (test qui cherche des valeurs récoltées dans la base).

## 6. Partie 2 — Le cerveau de décision (lignée Spirale)
**Rôle** : à chaque point de décision, choisir l'action la plus prometteuse parmi les actions permises, à partir du
contexte et de la mémoire, puis apprendre de l'issue.

**Ce qu'on reprend de Spirale** (idées, éventuellement code copié avec provenance) :
- **mémoire épisodique à capacité fixe, tirage équilibré par type d'issue** (les blocages, rares, ne sont pas noyés) ;
- **modèle du monde** séparé de la décision : il prédit l'issue (probabilité de `bloque`, `defi`, `limite`) et le coût
  d'une action dans un contexte ;
- **décision** séparée : choisit en combinant gain espéré, coût et risque ;
- **exploration** mesurée (incertitude du modèle) : essayer une action peu connue seulement quand le risque prédit est
  faible, jamais sur un site qui a déjà banni ;
- **juge séparé** : les mesures de Wisp (verdicts, complétude, coût), que le cerveau n'écrit jamais.

**Forme proposée** (à confirmer par les mesures, laissée au constructeur dans ces bornes) : d'abord un **bandit
contextuel** (régression logistique par action, échantillonnage de Thompson), quelques milliers de paramètres ; un petit
réseau seulement si le bandit plafonne, mesures à l'appui. Décision en moins de 5 ms.

**Points de décision, dans l'ordre** : (1) cran de départ d'une page (crans du moteur `auto` : `rapide`,
`navigateur`, `navigateur-identite`, voir § 8) ; (2) tranche de
délai entre deux pages ; (3) quand retirer une identité avant son bannissement ; (4) plus tard : quand repasser une porte,
quand s'arrêter.

**Entraînement du modèle du monde** : sur tous les épisodes de la mémoire partagée (jamais ceux d'une mission
sensible), en continu ou par une commande, au choix du constructeur ; le bandit est la première forme de ce modèle (il
prédit, pour chaque action, la probabilité de chaque issue). Il est jugé sur des épisodes mis de côté, jamais vus à
l'entraînement.

**D'où vient l'expérience** : la mémoire (partie 1) ; les sites d'entraînement ; et le **laboratoire de mesure local**
(son Arena : sept niveaux de protection aux règles cachées, un « monde » au sens de Spirale) une fois qu'il pourra faire
tourner Wisp lui-même (question en attente de l’équipe : le laboratoire mesure-t-il Wisp directement ?).

**Critère de fin** : le modèle du monde prédit l'issue d'une action mieux que la simple fréquence observée sur
l'hôte (perte logarithmique sur les épisodes mis de côté) ; sur un banc rejouable (faux site à règles cachées, sites
d'entraînement, et laboratoire si disponible), le cerveau atteint au moins le taux de réussite des règles fixes avec un coût moindre (requêtes, temps), et,
sur un site nouveau, choisit le bon cran de départ dans au moins 90 % des pages après au plus 20 épisodes ; aucune garde
de sécurité franchie (tests) ; chaque décision expliquée dans le journal.

## 7. Partie 3 — Le langage courant
**Rôle** : `wisp recolter "<consigne>" <url>` : le modèle local transforme la consigne et un échantillon des pages en
recette (le travail du chantier en cours, `wisp recette proposer`, en est la base) ; Wisp valide la recette, la récolte,
et la **mémorise** pour ce site (les fois suivantes : 0 appel au modèle). Le cerveau choisit ensuite la méthode comme
pour toute recette.

**Critère de fin** : sur trois sites d'entraînement, une consigne en français donne les champs demandés avec un taux de
champs justes au moins égal à celui d'une recette écrite à la main moins 5 points ; 1 appel au modèle par site ;
la recette produite passe le contrôle de Wisp et reste relisible.

## 8. Réponses aux questions du constructeur (relecture du 02/12)
Tranché par la coordination, révisable par l’équipe :
1. **Actions de la partie 2** : le cerveau choisit parmi les **crans du moteur `auto`** (`rapide`, `navigateur`,
   `navigateur-identite`). Choisir la façon de lire (DOM, bloc JSON, API) suppose des recettes produites à la volée :
   c'est la partie 3. La mémoire de la partie 1 garde quand même bloc JSON et API vus (le profileur et la partie 3 s'en
   servent).
2. **Rythme** : le `Crawl-delay` de `robots.txt` et le rythme de la recette restent des **planchers** que ni les règles
   de mémoire ni le cerveau ne descendent ; ils ne peuvent que ralentir. Pour laisser le cerveau aller plus vite que le
   rythme écrit, la recette doit le dire (`rythme: auto`, avec un plancher explicite), jamais par défaut.
3. **Exploration** : aucune pendant une vraie récolte tant que le critère de la partie 2 n'est pas atteint sur le banc ;
   ensuite, exploration bornée (budget d'essais par récolte, jamais sur un hôte qui a banni, jamais au prix d'une
   identité : un essai raté repasse au cran sûr pour la page suivante).
4. **Usure** : le cerveau peut **avancer** le retrait d'une identité, jamais le retarder au-delà du seuil réglé.
5. **Activation** : l'enregistrement en mémoire est actif par défaut (passif, il ne change aucune conduite) ; les règles
   de mémoire et le cerveau s'activent par `--cerveau` ou la clé de recette `cerveau: true`, et ne deviendront le défaut
   qu'après le critère de la partie 2 et une campagne de non-régression sur les recettes d'exemple.
6. **Clé de la mémoire** : les faits sont gardés **par hôte et par identité** (un bannissement vise une identité),
   regroupés par hôte pour la décision ; le profil et les fournisseurs sont par hôte.

Tranché par l’équipe (02/12, ses mots) : « je prend ta recommandation de tout manière quand ça sera en cli comme Claude ou tu
peut mettre des mode tu fera wisp -sensible par exemple et faut que ça sert a entraîner le model de monde en vrai ».
7. **Une mémoire ou plusieurs** : une seule mémoire partagée ; `--sensible` isole une mission (§ 5).
8. **But de la mémoire** : servir de données d'entraînement au modèle du monde (§ 5 et § 6).

## 9. Ce qui est décidé, ce qui est laissé au constructeur
**Décidé** (l’équipe) : approche A ; reprendre Spirale ; IA légère, locale ; une seule mémoire partagée avec un mode
`--sensible` ; la mémoire entraîne le modèle du monde.
**Décidé** (coordination, révisable) : ordre mémoire → cerveau → langage ; pas d'import de Spirale (idées et code copié
avec provenance) ; bandit contextuel d'abord ; aucune garde de sécurité sous le contrôle du cerveau ; aucun contenu de
page en mémoire.
**Laissé au constructeur** : le schéma exact de la base, la liste précise des signaux du contexte, le format des
épisodes, les hyperparamètres du bandit, la forme du journal des décisions — dans les bornes ci-dessus.
