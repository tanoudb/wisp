# L'IA de Wisp : mémoire des sites, modèles de décision, langage courant (conception du 02/12/2026, version 3)

Statut : version 2 **validée par l’équipe** (02/12, partie 1 autorisée) ; **version 3** = version 2 + l'encodeur (§ 0, § 8 bis).
Version 1 relue par un constructeur (6 questions) et par une relecture indépendante (11 points) ; l’équipe a validé
l'approche A et les fondations, et demandé les révisions intégrées ici (§ 0).

## 0. Ce qui change
**Version 3 (encodeur, demandé par l’équipe le 02/12)** :
- L'**encodeur** (ce qui transforme une observation en vecteur) devient un composant **indépendant, interchangeable et
  versionné**, sans dépendance avec le moteur ; trois familles à comparer plus tard : classique, neuronal maison,
  hybride, avec un espace latent utilisable par le futur modèle du monde (§ 8 bis).
- La mémoire garde des **observations brutes typées**, jamais des vecteurs encodés : tout encodeur futur se réentraîne
  sur les mêmes données. Elle garde aussi un **bloc structurel** (nombres et énumérations sur la réponse, sans contenu)
  qui donne de la matière à un encodeur neuronal (§ 7).
- Les trajectoires s'exportent dans un format de séquences prêt pour les architectures temporelles (GRU, LSTM,
  Transformer, SSM) ; l'encodeur travaille pas à pas, l'état temporel appartient au modèle temporel (§ 8 bis, § 10).
- Aucune architecture neuronale ni taille n'est choisie d'avance : les résultats décident (§ 8 bis).
- Partie 1 : seulement l'interface, l'encodeur classique de référence, le registre et l'export de séquences.

**Version 2 (depuis la version 1)** :
- Le bandit contextuel devient une **architecture de référence**, pas le modèle du monde de Wisp ; un vrai modèle du
  monde maison (transitions d'état, conséquences dans le temps) est l'horizon (§ 10).
- La mémoire devient un **jeu de données évolutif** : épisodes immuables et versionnés, provenance, réel et synthétique
  séparés, instantanés figés, faits dérivés recalculables, isolation stricte des missions sensibles (§ 7).
- **Apprentissage contrôlé** : registre des modèles, chaque version évaluée par un juge indépendant avant activation,
  retour à la version précédente en une commande (§ 8).
- **Principes scientifiques** écrits (modèles indépendants, ablations, généralisation, reproductibilité, juge
  indépendant, comparaison systématique aux règles fixes) (§ 5).
- **Gardes hors de l'IA**, avec la table des arrêts (§ 6) ; expériences limitées aux environnements locaux et aux sites
  explicitement autorisés.
- Points corrigés de la relecture : épisodes définis à la tentative, aucune donnée de page (projection en liste
  blanche), mémoire qui ne peut ni bloquer ni casser une récolte, critères mesurés contre une vérité connue, partie 1
  bornée aux crans et au ralentissement, critère de la partie 3 durci, aucun nom d'autre projet dans ce dépôt.

## 1. L'intention
Wisp doit devenir un moteur d'acquisition qui **choisit lui-même la meilleure méthode** pour un site, avec le moins
d'intervention humaine, de temps et de coût. Aujourd'hui il sait faire beaucoup (blocage, montée de cran, débit,
JSON embarqué, API, sitemap, cache, identités qui se renouvellent), mais chaque récolte repart de zéro et les choix sont
des règles écrites à la main.

Choix de l’équipe (02/12) : reprendre l'approche et la **philosophie scientifique de son projet de recherche interne** (une
IA maison qui apprend de ses expériences : mémoire, modèle du monde, exploration, décision, juge séparé), en
**approche A** :
- des **modèles de décision maison**, petits, appris sur l'expérience de Wisp ;
- un **modèle de langue local existant** (Qwen 3.6 35B-A3B, servi par LM Studio sur `127.0.0.1:1234`) pour le langage ;
- la **mémoire** comme jeu de données commun.
Ordre : **mémoire → modèles de décision → langage courant**. Chaque partie est livrée, mesurée et fusionnée avant la
suivante. **La V1 reste simple ; ses fondations (le format des données et les interfaces) doivent permettre d'aller
jusqu'au modèle du monde sans reconstruire Wisp.**

## 2. Buts, non-buts, anti-buts
**Buts**
1. Wisp se souvient de chaque site : ce qui a marché, ce qui a bloqué, à quel rythme, avec quelle méthode.
2. Une deuxième récolte d'un site connu part directement de la bonne méthode.
3. Sur un site inconnu, le modèle de décision choisit mieux que les règles fixes, et s'améliore de version en version.
4. Une consigne en langage courant donne une récolte sans recette écrite à la main.
5. Les données recueillies dès la V1 suffisent à entraîner plus tard un modèle du monde (trajectoires complètes).
6. Les représentations (encodeurs) sont des composants indépendants, versionnés et comparables scientifiquement.
7. Wisp survit à un redémarrage, à une coupure réseau ou à un arrêt brutal sans perdre sa progression (mesuré par
   l'endurance).

**Non-buts (V1)**
- Pas de grand modèle maison ; pas d'entraînement d'un modèle de langue de zéro.
- Pas de modèle du monde en V1 (seulement ses données et son interface).
- Pas d'encodeur neuronal ni d'espace latent appris en V1 (seulement leur interface et les données qui les permettront) ;
  aucune architecture ni nombre de paramètres choisi sans résultat expérimental.
- Pas d'activation automatique d'un modèle : une version s'active par une commande, après évaluation.
- Pas de calcul distribué ni de nuage : tout tourne sur le Mac.

**Anti-buts** (ce qui ferait échouer le projet même s'il « marche »)
- L'IA contrôle **une** contrainte d'accès ou de sécurité (§ 6).
- Une décision sans trace : chaque choix est journalisé avec la version du modèle et les signaux qui ont pesé.
- Un contenu de page, une donnée personnelle ou une valeur d'URL en mémoire.
- Une donnée d'une mission sensible dans la mémoire partagée, un instantané ou un modèle partagé.
- Un résultat non reproductible présenté comme acquis.

## 3. Contraintes
- Python 3.12, `uv`, dépôt privé ; aucun nom d'autre projet ni numéro de décision extérieur dans ce dépôt.
- Aucune dépendance lourde nouvelle sans raison écrite (NumPy ou code pur ; MLX seulement si un réseau le justifie,
  mesures à l'appui).
- Tests sans réseau (faux site local, faux modèle de langue). Les **expériences** (entraînement, exploration,
  évaluation) n'ont lieu que dans nos environnements locaux (faux site à règles cachées, laboratoire de mesure local) et
  sur les sites explicitement autorisés pour l'expérience (liste écrite, § 6).
- Le projet de recherche interne n'est **pas importé** : on reprend ses idées et, si utile, du code copié avec sa
  provenance (`PROVENANCE.md`, sans nommer le projet).

## 4. Approches considérées (choix de l’équipe : A)
| | Approche | Ce qu'elle coûte | Ce qu'elle rapporte |
|---|---|---|---|
| **A** | Petits modèles de décision maison + modèle de langue local existant | 3 parties dans l'ordre | Décisions rapides, explicables, évaluables ; langage de bonne qualité tout de suite |
| B | Un modèle maison d'environ 1B qui fait tout, entraîné de zéro | Milliards de mots, semaines de calcul | Incertain ; trop gros pour décider, moins bon pour le langage |
| C | Affiner un petit modèle de langue (1 à 2 B) pour tout | Rapide | Pas « notre » IA ; décide mal sur des chiffres |

## 5. Principes scientifiques (valables pour toutes les parties)
1. **Modèles indépendants** : le modèle qui prédit (modèle du monde, d'abord le bandit), celui qui décide et le juge sont
   trois composants séparés, testables seuls.
2. **Juge indépendant** : les mesures de Wisp (verdicts, complétude, coût, gardes), calculées hors des modèles ; aucun
   modèle n'écrit ni ne lit ses propres notes pendant l'évaluation.
3. **Comparaison systématique aux règles fixes** : toute évaluation présente le même banc avec les règles fixes
   d'aujourd'hui ; un modèle qui ne les bat pas ne s'active pas.
4. **Ablations** : chaque gain se prouve en retirant ce qui est censé le produire (mémoire coupée, groupe de signaux
   retiré, modèle remplacé par le hasard ou par la fréquence observée).
5. **Généralisation** : entraînement et évaluation séparés **par hôte et par période** ; un résultat sur des hôtes vus à
   l'entraînement ne compte pas comme généralisation.
6. **Reproductibilité** : chaque résultat cite l'instantané de données (empreinte), la version du code (commit), la
   configuration et la graine ; le relancer donne les mêmes chiffres (au bruit du réseau près, mesuré par répétitions).
7. **Critères écrits avant la mesure**, jamais ajustés après.

**Porte de chaque nouvelle brique IA** (exigée par l’équipe le 02/12, avant toute fusion) : comparaison avec une base
déterministe (les règles fixes) ; tests sur des données jamais vues pendant l'apprentissage ; mesure de la qualité, de la
vitesse, du coût et des ressources ; ablations qui montrent ce qui apporte vraiment un gain ; résultats reproductibles et
versionnés ; aucune régression sur les fonctionnalités existantes. Le **banc indépendant et rejouable** (hors de ce
dépôt) fournit la mesure de référence **avant** la partie 2 ; les trois encodeurs y passent dans des conditions
identiques.

## 6. Les gardes, hors de l'IA
Toutes les contraintes d'accès et de sécurité restent dans le code de Wisp, appliquées **avant** (elles fixent la liste
des actions permises) et **après** (elles filtrent l'action choisie) tout modèle. Aucun modèle ne les lit comme des
réglages ni ne peut les modifier : `robots.txt`, hôtes de la recette et `autorisation`, périmètre réseau et verrou du
navigateur, redirections, option des défis, budget de pages, budget de renouvellement, seuil d'usure (le modèle peut
seulement l'avancer), et **toutes** les contraintes du rythme (tirage du délai, quota horaire, pauses, pénalité
serveur, `Crawl-delay`, rythme de la recette) : le modèle ne choisit qu'un multiplicateur **≥ 1** du délai calculé.

**Table des arrêts** (appliquée hors modèle ; une garde terminale prime toujours sur l'exploration) :

| Situation | Action imposée | Portée |
|---|---|---|
| Alerte de la sentinelle, refus marqué `bannissement`, identité `banni` | identité retirée ; remplacement seulement dans le budget de renouvellement | identité |
| Défi non franchi, ou défis coupés par l'option | page abandonnée (comportement actuel) | page |
| 429 ou 503 avec `Retry-After` | attente imposée, jamais raccourcie | hôte |
| Refus (403) au cran courant | montée de cran selon les règles actuelles ; aucun retour à un cran déjà refusé dans la passe | page puis hôte |
| Budget de pages ou de renouvellement épuisé | arrêt propre de la passe | passe |

**Gardes et représentations** : aucune garde ne lit une représentation apprise (sortie d'un encodeur, espace latent,
prédiction) ; elles ne lisent que des signaux explicites calculés par le code de Wisp. Un test de frontière d'import le
vérifie (`wisp.gardes` n'importe ni `wisp.encodeurs` ni `wisp.ia`).

**Où l'on expérimente** : l'exploration (essayer une action peu connue) n'a lieu que sur le faux site, le laboratoire de
mesure local et les sites d'une liste explicite (`experiences/sites-autorises.yaml`, chaque ligne avec son
`autorisation`). Sur tout autre site, le modèle actif ne fait qu'exploiter, et une vraie récolte n'est jamais une
expérience.

## 7. Partie 1 — La mémoire, jeu de données évolutif
**Deux couches** :
- les **épisodes** : le jeu de données, en ajout seul, jamais modifiés (seulement retirés par `oublier`) ;
- les **faits** : des vues **dérivées** des épisodes (cran qui a marché, rythme qui a tenu, pages avant un défi…),
  recalculables à tout moment ; changer leur calcul ne demande aucune migration des épisodes.

**Un épisode** = une **tentative** (une requête d'un cran pour une adresse), liée aux autres tentatives de la même page
et à la trajectoire de l'identité sur l'hôte, pour que les transitions soient apprenables plus tard :
`id` unique · `version_schema` · `mission` · `passe` · `source` (`reel` | `synthetique` | `labo` | `rejeu`) ·
`commit` de Wisp · empreinte de la recette · hôte normalisé · type de page · alias haché de l'identité · numéro de
séquence dans la trajectoire · **observation avant** (signaux bruts figés avant d'agir) · **action** ·
**issue** (`ok | bloque | defi | limite | vide | 304 | erreur_reseau`) · **coût** (ms, octets, requêtes) ·
**observation après** (les mêmes signaux, juste après, avec le bloc structurel de la réponse) · **écart de temps** avec
la tentative précédente · horodatage. Doublons impossibles (`passe` + adresse hachée + numéro de tentative).

**Observation brute, versionnée** (`version_observation`) : un **bloc explicite** (les signaux nommés : cran, compteurs de
l'hôte dans la passe, débit, type de page, fournisseur reconnu…) et un **bloc structurel** de la réponse (statut,
tailles, durées, nombre de redirections, type de contenu, présence d'en-têtes d'une liste fixe, nombre de cookies posés,
nombre de balises d'une liste fixe — scripts, formulaires, iframes, liens, images —, ressources demandées et refusées en
navigateur). Seulement des nombres et des énumérations à vocabulaire fixe, jamais un texte ni une valeur ; calcul borné
(2 ms médianes par page, mesurées, sinon le champ est retiré). Aucun vecteur encodé n'est stocké comme donnée : les
encodages sont dérivés et recalculables (§ 8 bis).

**Provenance, réel et synthétique** : chaque épisode porte sa source et ses versions ; les données réelles et
synthétiques sont dans des partitions séparées, et tout jeu d'entraînement déclare ses filtres (jamais de mélange
implicite).

**Instantanés** : `wisp memoire geler <nom>` écrit une copie figée des épisodes choisis (manifeste : filtres, nombre
d'épisodes par source et par hôte, empreinte, version du schéma). Tout entraînement et toute évaluation partent d'un
instantané.

**Aucune donnée de page** : projection en **liste blanche** typée (nombres, énumérations, empreintes, hôte
normalisé) ; motifs en codes fermés (jamais de texte venu d'une réponse) ; adresses réduites à un modèle de chemin sans
valeur de requête (chiffres remplacés), API et blocs JSON gardés sous cette forme ; tests avec des marqueurs placés dans
le corps, l'URL, les clés JSON et les en-têtes, cherchés jusque dans les exports et les instantanés.

**Mission sensible** (`--sensible [<nom>]`, identifiant unique généré sinon) : mémoire à part
(`outputs/memoire/sensible/<identifiant>.sqlite3`), mémoire partagée ouverte en **lecture seule**, mode enregistré dans
l'état de la passe et repris tel quel par `reprendre`, transmis à tous les producteurs (parcours, escalade, débit,
gestionnaire et ses processus, profileur). Les identités utilisées en mode sensible sont marquées ; leurs compteurs
d'usure ne sont jamais versés au jeu partagé. Les épisodes sensibles n'entrent dans aucun instantané partagé ni aucun
modèle partagé ; `exporter` les exclut sauf demande explicite de cette mission.

**Une mémoire qui ne casse rien** : fichier séparé de l'état de récolte ; écriture par une file bornée et un fil
d'écriture, attente de verrou courte ; l'interface n'envoie **jamais** d'exception au moteur ni au parcours (hors du
chemin des nouveaux essais réseau) ; file pleine ou base illisible : épisodes perdus, comptés, une alerte, la récolte
continue. Tests : verrou tenu, base corrompue, disque plein.

**Réutilisation** : faits clés par hôte normalisé + type de page + empreinte de recette (crans), par identité
(bannissements) ; expiration par défaut 30 jours ; priorité mémoire sensible > partagée ; un fait inutilisable (cran
avec identité sans identité fournie, recette changée, fait expiré) fait retomber sur les règles fixes.

**Ce que la partie 1 fait des faits** (sans modèle) : choisir le **cran de départ** et **ralentir** le rythme ; les API
et blocs JSON vus sont inventoriés sans être utilisés (la partie 3 s'en servira).
**Activation** : l'enregistrement est actif par défaut (il ne change aucune conduite) ; `--sans-memoire` coupe lecture
et écriture ; les règles de mémoire, puis le modèle, s'activent par `--cerveau` ou `cerveau: true` dans la recette ;
`--sans-cerveau` l'emporte sur la recette (priorité : ligne de commande > recette > défaut).
**Commandes** : `wisp memoire voir <hote> | oublier <hote> | exporter | geler <nom>` (`oublier` retire faits et
épisodes de l'hôte dans la mémoire partagée et le note).

**Critère de fin** (mesuré avant d'être annoncé, sur le faux site à règles cachées, qui connaît pour chaque type de page
le cran le moins coûteux qui suffit) : à état identique (état de récolte neuf, `--sans-cache`, sans incrémental),
5 répétitions avec et sans mémoire : avec mémoire, 0 montée de cran depuis un cran que la vérité donne perdant (contre au
moins 1 sans), et au moins 30 % de requêtes en moins avant le premier enregistrement (médiane) ; tests de marqueurs,
d'isolation sensible et de panne de la mémoire verts ; la récolte reste identique (mêmes enregistrements).

## 8. Modèles et apprentissage contrôlé (fondations posées dès la partie 2)
- **Interface stable** : un modèle reçoit (état, action permise) et rend une distribution des issues, du coût et, plus
  tard, de l'état suivant ; la décision consomme ces prédictions ; les gardes entourent les deux. Le bandit puis le
  modèle du monde se branchent sur cette même interface, sans toucher au parcours.
- **Registre** : `outputs/modeles/<type>/<nom>/<version>/` (`type` = `encodeur` ou `modele`) avec un manifeste
  (architecture, réglages, instantané et empreinte, graine, commit, rapport d'évaluation, statut
  `candidat | actif | retire`) ; un modèle cite l'encodeur (nom et version) avec lequel il a été entraîné ; une seule
  version active par nom ; la lignée (§ 7) couvre encodeurs et modèles.
- **Activation contrôlée** : un entraînement ne produit qu'un **candidat**. Le juge l'évalue sur des épisodes mis de
  côté (autres hôtes, période plus récente) et sur le banc rejouable ; il ne s'active que par
  `wisp modele activer <nom> <version>`, et seulement s'il égale ou bat la version active **et** les règles fixes sur
  les critères écrits d'avance, sans aucune garde franchie. `wisp modele revenir <nom>` rétablit la version précédente ;
  `wisp modele lister | evaluer` montrent l'historique.

## 8 bis. Représentations : l'encodeur (fondations dès la partie 1)
**Rôle** : transformer une observation brute (§ 7) en vecteur `z`, pas à pas, sans état. L'état temporel (ce qui s'est
passé avant) appartient au modèle temporel ou au modèle du monde, pas à l'encodeur.

**Contrat** (`wisp.encodeurs`, aucune dépendance au moteur, au parcours ni au navigateur ; test de frontière d'import) :
nom, version, type (`classique | neuronal | hybride`), version d'observation acceptée, dimension, noms des dimensions
quand ils existent ; `encoder(observation) → z` et `encoder_lot(observations) → matrice` ; un encodeur qui reçoit une
version d'observation inconnue refuse au lieu de deviner ; il s'enregistre au registre (§ 8) et sa lignée suit ses
données d'entraînement.

**Les trois familles, à comparer plus tard** :
- **classique** : des caractéristiques explicites, fiables et interprétables (chaque dimension a un nom) ; c'est la
  référence, construite en partie 1 ;
- **neuronal maison** : apprend sa représentation sur nos épisodes ; architecture et taille choisies par l'expérience ;
- **hybride** : le vecteur classique et le vecteur appris, ensemble ; il garde des dimensions lisibles.

**Espace latent** : la sortie d'un encodeur, avec sa dimension, sa normalisation et sa version ; c'est l'entrée du futur
modèle du monde. Changer d'encodeur ne change ni le parcours, ni les gardes, ni le format des données.

**Compatibilité temporelle** : les trajectoires s'exportent en séquences (une trajectoire par identité, hôte et passe :
observations, actions, issues, coûts, écarts de temps, marques de début, de fin et d'incomplétude, version du schéma) ;
le même export nourrit un GRU, un LSTM, un Transformer ou un SSM sans transformation propre à chacun.

**Protocole de comparaison** (écrit avant toute expérience, § 5) : mêmes instantanés, mêmes séparations par hôte et par
période, même tête de prédiction simple posée sur chaque représentation, mêmes graines, répétitions ; critères :
**généralisation** (hôtes et périodes jamais vus), **précision** (perte logarithmique, Brier, calibration),
**coût de calcul** (temps d'encodage par observation, mémoire, paramètres, temps d'entraînement), **capacité
d'apprentissage** (courbe de performance selon le nombre d'épisodes, oubli). Les tailles essayées sont une grille
déclarée d'avance ; une famille ne remplace la référence que si elle la bat sur ces critères.

## 9. Partie 2 — Le modèle de décision de référence
**Le bandit contextuel est l'architecture de référence** (régression logistique par action, échantillonnage de
Thompson, quelques milliers de paramètres, décision en moins de 5 ms) : la première version du modèle, le témoin que
tout modèle suivant devra battre, pas le modèle du monde de Wisp.
**Points de décision** : (1) cran de départ d'une page (`rapide`, `navigateur`, `navigateur-identite`) ;
(2) multiplicateur de délai ≥ 1 ; (3) retrait anticipé d'une identité ; plus tard : repasser une porte, s'arrêter.
**Données** : instantanés de la partie 1 ; faux site à règles cachées ; laboratoire de mesure local quand il saura faire
tourner Wisp.
**Critère de fin** : le bandit prédit l'issue mieux que la fréquence observée sur l'hôte (perte logarithmique, épisodes
mis de côté par hôte et période) ; sur le banc rejouable, il atteint au moins la réussite des règles fixes avec moins de
requêtes ; sur des hôtes jamais vus, il choisit le cran le moins coûteux qui suffit dans au moins 90 % des pages après
au plus 20 épisodes ; ablations publiées (sans mémoire, sans chaque groupe de signaux, hasard) ; aucune garde franchie ;
chaque décision journalisée avec la version du modèle.

## 10. Horizon — un vrai modèle du monde maison (après la V1, hors de ce plan)
Un modèle qui apprend, dans l'espace latent d'un encodeur (§ 8 bis), les **transitions d'état** (état, action) →
(état suivant, écart de temps) et les
**conséquences temporelles** des actions permises (par exemple : ce rythme maintenant, un défi dans deux heures), pour
planifier plusieurs pas à l'avance. Entraîné et évalué seulement dans nos environnements de test (faux site, laboratoire
de mesure local) et sur les sites autorisés pour l'expérience, avec le même protocole (§ 5) et le même registre (§ 8).
Les architectures temporelles (GRU, LSTM, Transformer, SSM) y seront comparées sur le même protocole, sans choix
d'avance. La V1 lui prépare : les observations brutes et les trajectoires complètes (avant, après, écart de temps,
séquence par identité et par hôte), l'export en séquences, les instantanés, l'interface d'encodeur, le registre et le
juge.

## 11. Partie 3 — Le langage courant
`wisp recolter "<consigne>" <url>` : le modèle local transforme la consigne et un échantillon des pages en recette
(base : `wisp recette proposer`) ; Wisp valide, récolte, puis garde la recette par **site, consigne normalisée et
version**, avec le statut `brouillon` ou `approuvee` (seule une recette approuvée se réutilise sans relecture).
**Critère de fin** : sur trois sites d'entraînement, mesuré sur des pages **non montrées** au modèle, un champ demandé
mais absent compte comme une erreur ; taux de champs justes au moins égal à celui d'une recette écrite à la main moins
5 points ; au plus 2 appels au modèle par site (1 et une relance) ; la recette passe le contrôle de Wisp.

## 12. Réponses aux relectures
Tranché par la coordination, révisable par l’équipe :
1. Actions de la partie 2 : les crans du moteur `auto` ; choisir la façon de lire (DOM, JSON, API) relève de la partie 3.
2. Rythme : toutes ses contraintes restent des planchers (§ 6) ; aller plus vite que le rythme écrit exigera une clé de
   recette explicite, définie avec la partie 2, jamais par défaut.
3. Exploration : seulement là où § 6 le permet, et seulement après le critère de la partie 2 sur le banc.
4. Usure : le modèle peut avancer le retrait, jamais le retarder ; contrôle aux mêmes moments qu'aujourd'hui (entre
   visites).
5. Activation : § 7 (enregistrement passif par défaut ; règles et modèle sur demande).
6. Clé de la mémoire : par hôte et par identité, regroupée par hôte pour la décision.

Tranché par l’équipe (02/12, ses mots) : « je prend ta recommandation de tout manière quand ça sera en cli comme Claude ou tu
peut mettre des mode tu fera wisp -sensible par exemple et faut que ça sert a entraîner le model de monde en vrai ».
7. Une seule mémoire partagée ; `--sensible` isole une mission (§ 7) ; plus tard, ce sera un mode d'une interface
   interactive.
8. La mémoire sert de données d'entraînement au modèle du monde (§ 7, § 10).

Demandé par l’équipe (02/12) : bandit = architecture de référence ; modèle du monde maison à étudier ; mémoire = jeu de
données évolutif (versions, provenance, réel et synthétique séparés, historique des modèles, isolation stricte) ;
apprentissage continu contrôlé avec retour arrière ; philosophie scientifique de son projet de recherche ; gardes hors
de l'IA ; expériences en local et sur sites autorisés ; V1 simple mais fondations durables (§ 0 à § 10).

Demandé par l’équipe (02/12, version 3) : encodeur indépendant, interchangeable et versionné, sans dépendance au moteur ;
trois architectures à comparer (classique, neuronale, hybride) sur la généralisation, la précision, le coût de calcul et
la capacité d'apprentissage ; espace latent pour le futur modèle du monde ; compatibilité avec GRU, LSTM, Transformer et
SSM ; gardes indépendantes des représentations apprises ; aucune architecture ni taille choisie sans résultat ;
fondations seulement (§ 0, § 7, § 8, § 8 bis, § 10).

## 13. Ce qui est décidé, ce qui est laissé au constructeur
**Décidé** (l’équipe) : approche A ; IA légère, locale ; une seule mémoire partagée avec `--sensible` ; la mémoire est un
jeu de données qui entraîne les modèles ; bandit de référence, modèle du monde à l'horizon ; activation contrôlée et
retour arrière ; gardes hors de l'IA ; encodeur indépendant et versionné, trois familles à comparer, aucune architecture
neuronale ni taille choisie d'avance.
**Décidé** (coordination, révisable) : ordre mémoire → décision → langage ; épisode = tentative ; faits dérivés ;
partie 1 bornée aux crans et au ralentissement ; activation par commande ; encodeur pas à pas sans état ; observations
brutes avec un bloc structurel ; en partie 1 : interface d'encodeur, encodeur classique de référence, registre (encodeurs
et modèles) et export en séquences.
**Laissé au constructeur** : le schéma SQLite exact, la liste des signaux de l'état (versionnée), la taille de la file
d'écriture, les hyperparamètres, la forme du journal des décisions — dans les bornes ci-dessus.
