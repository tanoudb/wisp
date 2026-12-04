# La boucle produit de Wisp : conception (04/12/2026)

Document de conception seulement : aucun code n'est modifié. Rédigé par Claudette, sans pouvoir poser de question : les choix
ouverts sont décidés ici et listés au § 8 avec une recommandation.

## La décision du client (reprise telle quelle)

On finit la consolidation, puis on construit **la boucle produit** : une seule commande `wisp "<ce que je veux extraire>" <adresse>`
(ou un mode interactif) qui (1) profile le site seule (sitemap, API JSON, JSON embarqué, HTML, Chrome), (2) écrit, essaie et corrige
ses sélecteurs seule (déterministe d'abord, modèle de langue local si besoin, relocalisation quand le site change), (3) récolte, (4)
contrôle la qualité (doublons, champs vides, valeurs douteuses). Essayée sur 10 à 20 **vraies cibles autorisées** choisies par le
client. Règle : chaque étape apporte un gain mesurable ; pas de complexité gratuite. Le choix de la **méthode d'acquisition** (pas
seulement le cran de transport) est le vrai levier (étude réelle, et le bandit ne fait pas mieux que le hasard sur le cran).

## Principes retenus

- **La recette reste le contrat.** La boucle ne récolte pas « en direct » : elle **fabrique une recette** (format de
  `docs/recettes.md`), l'essaie, la corrige, puis lance la récolte existante avec elle. Tout ce que Wisp sait déjà faire
  (gardes, robots.txt, rythme, escalade, reprise, mémoire) reste inchangé et s'applique à la recette produite.
- **Les gardes passent avant la boucle, jamais après.** Autorisation, robots.txt, périmètre d'hôtes, refus explicite (401, 451,
  bannissement) : la boucle ne peut que proposer parmi ce qu'ils permettent. Le modèle de langue ne décide jamais d'un accès.
- **Déterministe d'abord.** Le modèle de langue local n'est appelé que si l'extraction sans recette est peu sûre ; au plus
  un appel par site (déjà la règle de `recette_llm.py`).
- **Une méthode se juge à ses champs remplis**, pas à son code HTTP 200.

## 1. Ce qui existe déjà

| Étape | Fichier | Ce que ça fait | Ce qui manque |
|---|---|---|---|
| Entrée « ce que je veux » | `cli.py` (`profiler --champs`) | `--champs prix,surface` sert déjà à classer les API | Aucune commande unique ; la demande n'est pas un texte libre, elle n'est pas transformée en liste de champs ni en types |
| Profil | `profil.py` | robots.txt, page, 301/308 internes, sitemap compté, JSON embarqué, signes de JS, verdict du détecteur ; recommande `api`, `http`, `json`, `navigateur`, `arret` ; avec `--navigateur` : compare HTTP et rendu, relève les réponses JSON | Ne teste pas si la méthode **donne les champs demandés** ; une seule page ; ne propose ni sitemap comme source d'adresses, ni API POST ; la sortie est un texte, pas un plan exécutable |
| API JSON | `api_json.py` | décrit les réponses JSON vues pendant le rendu : clés, taille de liste, chemin `results[*]` | Lecture passive seulement (GET vus) ; pas de pagination devinée ; pas de POST ; ne devine pas le chemin de chaque champ |
| JSON embarqué | `json_embarque.py` | cinq formes de bloc (`ld+json`, `next_data`, `etat:`, `variable:`, `reponse`), chemins `a.b[*]` | Aucune induction de champs : un humain ou le modèle doit écrire les chemins |
| Sitemap | `sitemap.py` | `urlset` et index imbriqués, bornes, `lastmod` | Utilisé comme **départ** de recette ; jamais choisi automatiquement comme méthode |
| Extraction sans recette | `sans_recette.py` | blocs répétés, champs typés (prix, surface, date…), libellé voisin, confiance par champ, champ vide plutôt que valeur fausse, `confiance_faible`, ré-induction par signature de colonne | Spécialisée annonces immobilières (types, lexique) ; pas de sortie en recette YAML ; ne lit que du HTML |
| Recette par modèle local | `recette_llm.py` | un appel par site, sélecteurs seuls, schéma strict, contrôle contre les pages d'échantillon, une relance, brouillon à relire | Le brouillon exige une `autorisation` remplie à la main ; contrôle sur une page d'exemple ; ne produit que du HTML (pas d'API ni de JSON embarqué) ; pas de notion de « champ demandé » |
| Recettes | `recettes.py` | format YAML, HTML et JSON, POST JSON (`post: {corps}`), `adaptatif: true` (relocalisation), `requis`, `montant`, alertes de champ vide | Le POST est écrit à la main, jamais deviné ; `adaptatif` ne vaut que pour un champ HTML en `css`, et il faut le déclarer à l'avance |
| Relocalisation | `extraction.py` | signature d'un élément (balise, classes, id, texte, profondeur) gardée, ressemblance si le sélecteur casse | Seulement sur demande, sans seuil d'alerte global ni report vers une recette corrigée |
| Escalade | `escalade.py` | HTTP → navigateur → navigateur à identité ; monte sur `bloque`/`defi`/`vide` ; niveau par type de page | Choisit un cran, pas une méthode d'acquisition ; ne change jamais de méthode (ex. passer de HTML à l'API) |
| Récolte | `parcours.py`, `recolte.py`, `etat.py`, `export.py` | file, reprise, rythme, concurrence, sitemap incrémental, exports | Aucun contrôle de qualité de la **sortie** |
| Arrêt sur alerte | `sentinelle.py` | 401/403/429/503, défi, hôte hors périmètre, `requis` absent 3 pages de suite, 5 échecs sur 20 | `requis` n'attrape que l'absence totale ; pas de seuil sur le taux de champs vides, les doublons ou la dérive |
| Décision apprise | `ia/`, `wisp modele` | bandit sur 3 crans, rythme, retrait ; inactif par défaut | Ne voit que le cran ; le client constate qu'il ne bat pas le hasard sur le cran |
| Mémoire des sites | `memoire/` (`wisp memoire qualite`) | épisodes de tentatives par hôte, cran qui suffit | `qualite` contrôle **la mémoire**, pas les données récoltées. Aucune mémoire de « méthode qui a marché sur ce site pour ces champs » |
| Hôtes d'expérience | `experiences/sites-autorises.yaml` | liste vide ; seuls les hôtes listés avec autorisation écrite peuvent servir à l'exploration | À remplir avec les cibles du client |

Constat : presque toutes les briques existent ; ce qui manque, c'est (a) **le chef d'orchestre** qui les enchaîne, (b) **le critère
« champs demandés remplis »** appliqué à chaque méthode, (c) **le contrôle de la sortie**, (d) **la réparation qui écrit une
recette corrigée**.

## 2. Le parcours de la commande

```
wisp "prix, surface, ville, lien de chaque annonce" https://exemple.fr/annonces
```

### Déroulé

0. **Garde d'entrée (seule, sans question).** L'hôte doit avoir une `autorisation` écrite dans le registre des cibles
   (`experiences/sites-autorises.yaml`, étendu en § 6) ; robots.txt est lu avec le client de Wisp. Pas d'autorisation, ou
   robots.txt interdit : arrêt avant toute page, avec la raison.
1. **Comprendre la demande (seule).** La phrase est découpée en **champs demandés** : nom, type attendu (prix, surface, texte,
   date, lien, nombre), obligatoire ou non. Règle déterministe d'abord (lexique de `sans_recette`, virgules, « et ») ; si un mot
   n'est pas reconnu, il devient un champ « texte » sans type. Le résultat est affiché (étape 2 de la sortie) et il est la
   **seule donnée** qui juge la suite.
2. **Profiler (seule).** `profil.py` étendu : robots, page, sitemap, JSON embarqué, signes de JS ; puis, si la page est vide ou
   douteuse, une lecture Chrome avec relevé des réponses JSON (`--navigateur`). Au plus une dizaine de requêtes.
3. **Dresser la liste des méthodes possibles** (§ 3), classées par coût croissant.
4. **Essayer chaque méthode sur un échantillon** (3 pages ou 3 appels), dans l'ordre. Pour chacune : écrire une recette
   provisoire, lire l'échantillon, mesurer la **complétude** (§ 3). S'arrêter à la première méthode qui passe le seuil ; sinon
   garder la meilleure et appeler le modèle de langue local (une fois) pour les champs manquants en HTML.
5. **Écrire la recette** (`outputs/boucle/<nom>/recette.yaml`) avec `autorisation` reprise du registre, et l'afficher.
6. **Récolter** avec la recette (moteur `auto`, rythme prudent, mémoire des sites si elle est active).
7. **Contrôler la qualité** (§ 5), écrire le rapport, sortir les données.
8. **Se souvenir** : la méthode gagnante, les champs et leur signature sont gardés pour la prochaine fois (§ 4).

### Ce que Wisp décide seul
Le découpage de la demande, la méthode, le cran de transport, le rythme (prudent), la recette, l'ordre des pages, la réparation
d'un sélecteur qui casse, la mise de côté d'une valeur douteuse, l'arrêt sur alerte.

### Quand Wisp demande (le moins possible)
Une seule question à la fois, en mode interactif ; en mode non interactif (`--oui`, ou sans terminal), Wisp prend la valeur
par défaut ou s'arrête. Cas :
1. **Pas d'autorisation enregistrée pour l'hôte** : demander le texte de l'autorisation (jamais déduit).
2. **Demande ambiguë** (un mot recouvre deux champs de la page, ex. « prix » : prix barré ou remisé) : montrer deux
   exemples tirés de la page et demander lequel.
3. **Aucune méthode n'atteint le seuil** : proposer d'aller avec les champs obtenus ou de s'arrêter.
4. **Défi nécessitant une personne** (déjà géré par `intervention_humaine`) : pause.
Tout le reste est décidé sans interrompre.

### Exemple de sortie

```
$ wisp "prix, surface, ville, lien de chaque annonce" https://exemple.fr/annonces

[1/6] Cible        exemple.fr : autorisation enregistrée (accord écrit du 12/11/2026) ; robots.txt permet /annonces
[2/6] Demande      4 champs : prix (nombre, €), surface (nombre, m²), ville (texte), lien (adresse) — tous obligatoires
[3/6] Profil       page 200, 14 Ko, coquille JavaScript vide ; sitemap annoncé (1 240 adresses)
                   Chrome : la page appelle https://api.exemple.fr/v2/ads?page=1 (JSON, 24 éléments)
[4/6] Méthodes     essai sur 3 pages, 9 lignes
   1. API GET api.exemple.fr/v2/ads      prix 100 %  surface 100 %  ville 100 %  lien 100 %   0,4 s   ✔ retenue
   2. sitemap + HTML                     non essayée (méthode 1 suffit)
   3. HTML rendu par Chrome              non essayée
[5/6] Recette      outputs/boucle/exemple-fr/recette.yaml (à relire si tu veux ; rien à remplir)
[6/6] Récolte      1 240 annonces en 3 min 12 s, 0 alerte, 0 intervention
Qualité            doublons 0 · champs vides : prix 0,2 % surface 3,1 % ville 0 % lien 0 %
                   valeurs douteuses 4 (prix < 1 000 €, mises de côté, voir qualite.csv)
                   verdict : ACCEPTÉ avec 1 avertissement (surface vide 3,1 % > 3 %)
Sorties            outputs/boucle/exemple-fr/annonces.csv · annonces.json · rapport.md
```

Si une méthode échoue, la ligne le dit en clair (« HTML via HTTP : ville 12 % → rejetée, champ trop vide ») : l'utilisateur voit
pourquoi une méthode a été écartée, sans avoir à intervenir.

## 3. Les méthodes d'acquisition

L'étude réelle parle de « 9 méthodes combinables ». Elle n'en donne pas la liste numérotée : celle-ci est ma lecture, tirée de
ses exemples, et reste à confirmer par le client.

| # | Méthode | Exemple de l'étude | Détection (profil) | Coût |
|---|---|---|---|---|
| M1 | **API GET** même hôte | Bien'ici API, data.gouv REST | réponse JSON relevée en rendu (`api_json`), ou `Link`/`<link rel=…>` ; chemin vu dans la page | très faible |
| M2 | **API GET sur un sous-domaine** (`api.*`, `efts.*`) | OpenAlex, SEC EDGAR | idem M1, mais hôte du même site déclaré (la recette le liste dans `hotes`) ; jamais suivi hors site | très faible |
| M3 | **API POST JSON** (recherche, GraphQL) | TED Europe | requête POST relevée en rendu (méthode, corps) ; corps rejoué tel quel, **jamais inventé** | faible |
| M4 | **JSON embarqué** | Open Food Facts | blocs `ld+json`, `next_data`, `etat:`, `variable:` de `json_embarque` | très faible |
| M5 | **Sitemap comme source d'adresses** (+ fiches) | eWRC, Foncia, Europeana | sitemap annoncé dans robots.txt ou `/sitemap.xml` ; `depuis_lastmod` pour le suivi | faible, le plus économe pour revenir |
| M6 | **HTML servi (SSR)** en HTTP | data.gouv SSR | profil `http` : texte visible suffisant | faible |
| M7 | **HTML rendu par JavaScript** (Chrome) | PubMed, Internet Archive, Bien'ici SPA | profil `navigateur` : coquille vide, `racine_vide`, comparaison HTTP/rendu | élevé |
| M8 | **Chrome avec identité** (défi, empreinte) | sites sous défi | verdict `defi`/`bloque` en cran inférieur ; règles d'escalade déjà en place | le plus élevé |
| M9 | **Liste → fiches** (HTML, deux niveaux) | catalogues, annonces | `trouver_blocs` + liens des blocs ; complète M5–M8 quand les champs sont dans la fiche | selon la source |

M5 et M9 se **combinent** aux autres (sitemap pour les adresses, puis HTML ou JSON pour les champs). Une « méthode » est donc un
couple **(source des adresses, source des champs)**.

### Ordre d'essai
Du moins cher au plus cher, **mais** en sautant tout ce que le profil exclut :
M4 → M1/M2 → M3 → (M5 + M6) → M9 → M7 → M8.
- M1 à M4 sont premières : une API ou un JSON donne des champs propres et ne coûte presque rien.
- M3 passe après M1/M2 parce qu'elle demande un corps de requête relevé en rendu (donc déjà un Chrome).
- M7 et M8 arrivent en dernier ; M8 reste réglé par l'escalade existante (on n'y « choisit » pas, on y monte sur refus ou défi).
- La mémoire des sites peut **avancer** une méthode en tête si elle a déjà marché sur cet hôte pour les mêmes champs.

### Juger qu'une méthode a réussi : la complétude
Sur l'échantillon (3 pages, ou 3 appels, ou les 20 premiers éléments d'une API) :
- **Complétude par champ** = part des enregistrements où le champ est rempli **et du bon type** (nombre pour un prix, adresse
  absolue pour un lien).
- **Complétude globale** = moyenne des complétudes des champs *obligatoires* ; un champ obligatoire à moins de 50 % **rejette**
  la méthode à lui seul.
- Seuil d'acceptation : global **≥ 90 %** et aucun obligatoire sous 70 %. Ces seuils sont écrits **avant** toute mesure
  (§ 6) : on ne les change pas après avoir vu un résultat.
- Deux méthodes passent : on garde la **moins chère** ; on ne garde pas « la plus complète ». Si l'écart de complétude dépasse
  10 points au profit d'une méthode plus chère, on la prend (l'écart est affiché).
- Aucune ne passe : la meilleure est complétée par le modèle de langue (HTML seulement) ; sinon, question 3 du § 2.
- Un échantillon de moins de 5 enregistrements ne vaut pas : on élargit à 3 pages de plus avant de juger.
- Chaque essai est écrit dans la mémoire des sites (méthode, champs, complétude, secondes), ce qui sert à la mesure du § 6 et, plus
  tard, à une décision apprise **sur la méthode** (§ 7, étape 7).

## 4. Auto-réparation quand un site change

### Détecter
À chaque passe (et à chaque 50e page d'une longue passe), comparer à la **référence** gardée par l'étape 8 du parcours :
- complétude par champ, sur les 30 derniers enregistrements, contre la complétude de référence ;
- taux de relocalisations (`relocalises` existe déjà dans la sortie d'extraction) ;
- forme de la page : nombre de blocs, signature de colonne (`sans_recette` la garde), chemin JSON trouvé ou non, statut de l'API.
Une dérive = un champ qui perd **plus de 20 points** de complétude, ou une page où le bloc/chemin attendu disparaît.

### Relocaliser (l'idée, à réécrire dans Wisp)
Dans le labo, quand un sélecteur ne trouve plus rien, on garde de l'élément qu'il visait une **signature** (balise, forme du
texte, position dans la structure, quelques mots voisins) et l'on cherche dans la page nouvelle l'élément qui lui **ressemble le
plus**, avec un score entre 0 et 1. Wisp a déjà la brique (`extraction.py`, `sans_recette` pour les colonnes). La boucle la
généralise, **à tous les champs de toute recette produite**, sans qu'on ait à déclarer `adaptatif`, et sur trois sources :
1. **HTML** : signature par champ (type, chemin, rang, balise, centroïde de valeurs) ; on ré-induit la page puis on rapparie
   chaque champ à la colonne la plus proche ; seuil d'acceptation **0,75** pour réparer sans demander.
2. **JSON (API, embarqué)** : signature = chemin, type, exemples de valeurs ; si le chemin a disparu, on cherche, dans le
   nouveau JSON, la clé de même type dont les valeurs ressemblent (même forme, même plage). Seuil identique.
3. **Méthode entière** : si la méthode retenue ne passe plus le seuil, on **ré-essaie les méthodes suivantes** de la liste du § 3,
   sur un échantillon, comme à la première fois (cas : l'API change d'adresse, le site passe en JavaScript).

### Ce qui suit une réparation
- La recette est **réécrite** (nouvelle version `recette.v2.yaml`, l'ancienne gardée), pas modifiée en silence.
- L'échantillon est relu : la complétude doit être revenue **à 90 % ou plus de la référence** ; sinon la réparation est annulée.
- Une ligne dans le rapport : « ville : sélecteur `.loc` → `.card__place` (score 0,86) ».

### Quand alerter
- **Réparation réussie, score ≥ 0,75** : pas d'alerte, une ligne de rapport.
- **Score 0,5 à 0,75** : valeurs mises de côté, alerte « à vérifier », la récolte continue sur les autres champs.
- **Score < 0,5, ou toutes les méthodes sous le seuil** : **arrêt** de la passe (comme la sentinelle : pas de nouvel essai en
  boucle) et message clair. Jamais une valeur fausse en silence (règle déjà celle de `sans_recette`).
- Trois réparations de suite sur le même champ en une semaine : alerte « site instable », sans arrêt.
- Un défi, un refus ou une limite : **pas** une dérive ; la sentinelle et l'escalade existantes répondent, pas la réparation.

## 5. Contrôle de qualité

Appliqué à la sortie, **après** la récolte (et sur l'échantillon pendant le choix de méthode). Rapport : `rapport.md` et
`qualite.csv` (les lignes mises de côté et la raison).

| Contrôle | Règle | Seuil | Effet |
|---|---|---|---|
| Doublons | même clé (champ `cle` de la recette, sinon lien, sinon empreinte des champs) | > 5 % des lignes | **bloque** la sortie ; sinon dédoublonne et signale le nombre |
| Champ obligatoire vide | part des lignes où il manque | > 10 % | **bloque** ; 3 % à 10 % : alerte |
| Champ optionnel vide | idem | > 50 % | alerte |
| Type | valeur qui ne se lit pas dans le type demandé (ex. « Sur demande » dans un prix) | > 5 % | alerte ; la valeur est mise à vide, jamais corrigée |
| Valeur douteuse numérique | hors de [Q1 − 3·IQR, Q3 + 3·IQR] du champ **et** hors d'une plage de bon sens du type (prix > 0, surface entre 1 et 10 000 m²) | toute | la ligne est marquée, mise de côté dans `qualite.csv`, comptée ; jamais supprimée sans trace |
| Valeur douteuse texte | champ identique sur plus de 90 % des lignes, ou contenant une consigne/du HTML/du texte de navigation | toute | alerte |
| Volume | nombre de lignes très différent de la passe précédente sur le même site (±50 %) | si une passe précédente existe | alerte |
| Adresses | lien relatif non résolu, hôte hors périmètre | toute | la ligne est écartée et comptée |

Règle d'ensemble : **bloquer** = les données ne sont pas écrites dans les fichiers de sortie finals (elles restent dans l'état de la
récolte, reprenables), et le rapport dit pourquoi ; **alerter** = elles sont écrites avec l'avertissement en tête du rapport.
Les seuils ci-dessus sont des **hypothèses de départ**, fixées avant la mesure ; ils ne se changent qu'en version nouvelle du
document.

## 6. Mesure sur vraies cibles

### Cibles et garde-fous (avant toute requête)
- **10 à 20 cibles choisies par le client**, chacune avec une **autorisation écrite** enregistrée (une ligne par hôte dans
  `experiences/sites-autorises.yaml` : hôte, texte, date, référence). Sans ligne : refus.
- robots.txt respecté, y compris quand il interdit une page utile (ex. Europeana `/search`) : on la saute et on le dit.
- Rythme prudent par défaut, concurrence 1 au premier passage ; plafond de pages par cible (200 pour la mesure) ; aucune
  résolution de défi hors des cas déjà permis par Wisp.
- Pas d'exploration (hasard) sur un hôte réel : l'exploration reste réservée aux hôtes listés **et** explicitement ouverts.
- Pas de données personnelles gardées : champs demandés choisis par le client, sorties dans `outputs/` (ignoré par git).
- Les noms de cibles réelles ne vont pas dans le code ni dans les tests ; ils restent dans le registre privé et le rapport.

### Les mesures (par cible, puis agrégées)
| Critère | Définition | Objectif proposé |
|---|---|---|
| Complétude | champs obligatoires remplis et bien typés / champs attendus | ≥ 90 % sur ≥ 70 % des cibles |
| Exactitude | sur **30 enregistrements tirés au hasard** (graine fixe), vérifiés à la main sur la page : valeurs exactes / valeurs vérifiées | ≥ 95 % |
| Doublons | lignes en double / lignes | ≤ 1 % après contrôle |
| Temps | de la commande à la sortie, et le temps de la première réussite d'un échantillon | à publier ; objectif : ≤ la moitié du temps d'écriture humaine d'une recette (mesuré une fois par cible) |
| Interventions | questions posées + corrections à la main de la recette | médiane 0 ; ≤ 1 pour 80 % des cibles |
| Requêtes | requêtes totales par enregistrement | à publier ; objectif : la méthode retenue ≤ la méthode par défaut |
| Alertes | alertes de la sentinelle ou de la qualité | à publier, non un objectif |
| Réparation | après une perturbation (§ ci-dessous), part des champs retrouvés sans intervention | ≥ 80 % |

### Protocole
1. **Geler avant de mesurer** : liste des cibles, champs demandés par cible, seuils du § 3 et du § 5 : un fichier daté, commité
   avant le premier lancement (même règle que les gels C3 et C5). Aucun seuil ne bouge après.
2. **Vérité de référence** : pour chaque cible, le client (ou l'agent, sur le même échantillon) donne à la main les valeurs de 30
   enregistrements tirés au hasard avant la lecture des résultats.
3. **Trois conditions par cible**, à comparer : (A) la boucle complète ; (B) une seule méthode figée, HTML en HTTP (le cas le plus
   courant de Wisp aujourd'hui) ; (C) méthode choisie à la main par le client (le meilleur cas humain). Mesure principale : A contre B
   sur la complétude et les requêtes ; A contre C sur le temps humain.
4. **Deux passes** par cible à 24 h d'écart minimum (la seconde sert à la réparation, aux volumes et à la mémoire). Une
   perturbation légitime **sur une copie locale** (jamais sur le site réel) teste la réparation : renommer des classes, déplacer un
   champ, changer une clé JSON ; le site réel n'est jamais modifié ni sollicité plus.
5. **Rapport généré**, jamais retouché à la main (`docs/essais/boucle-<date>.md`), avec les cibles où elle échoue et pourquoi,
   et les chiffres bruts.
6. **Verdict** : la boucle est validée si les critères de complétude, d'exactitude, de doublons et d'interventions sont tenus ; sinon
   le rapport dit quelle étape n'a pas gagné et on ne garde pas cette étape (règle « gain mesurable »).
7. **Honnêteté** : 10 à 20 cibles ne prouvent pas une généralité ; le rapport donne les intervalles (Wilson) et dit que le résultat
   vaut pour des cibles choisies par le client.

## 7. Découpage en étapes (dans l'ordre le plus rentable)

Chaque étape est livrable seule, se mesure sur un banc local (faux site) **puis** sur quelques cibles, et n'est gardée que si son
gain est tenu. Les étapes 1 à 3 donnent déjà un produit utilisable.

| # | Étape | Gain attendu | Test de réussite |
|---|---|---|---|
| 1 | **Le critère de complétude + le contrôle de qualité** (§ 3 et § 5) sur la sortie de Wisp actuel, sans autre changement | Une récolte ne sort plus jamais « vide ou faussée en silence » ; mesure de référence pour tout le reste | Sur le faux site : un champ vidé à 30 % bloque ; un doublon injecté est compté ; 0 régression de la suite |
| 2 | **Profil → plan de méthodes** : transformer la recommandation en liste ordonnée M1–M9 et un essai sur échantillon avec complétude | La bonne méthode trouvée seule au lieu d'un cran | Sur un banc de sites factices couvrant M1 à M8 : méthode attendue retenue dans ≥ 90 % des cas, sans l'avoir déclarée |
| 3 | **Demande → champs → recette** : parser la demande, fabriquer la recette (API, JSON embarqué, HTML), la commande `wisp "…" <adresse>` avec garde d'autorisation | Zéro écriture de recette à la main pour les cas M1, M2, M4, M5, M6 | Sur le banc : recette produite égale en sortie à la recette humaine de référence (mêmes valeurs) ; temps de commande mesuré |
| 4 | **Voie modèle local** branchée en repli (HTML), avec ses contrôles actuels et la notion de champs demandés ; correction de la relance par la complétude | Couvre les pages que le déterministe ne comprend pas, un appel par site | Sur des pages HTML hors annonces (banc) : complétude ≥ 90 % là où le déterministe est < 70 % ; jamais plus d'un appel + une relance |
| 5 | **POST JSON et pagination devinés par relevé** (M3), rejoués tels quels | Sites à recherche en POST sans écrire le corps à la main | Banc : corps relevé rejoué, résultat identique ; aucun corps inventé (test) |
| 6 | **Auto-réparation** (§ 4) : signatures par champ, nouvelle version de recette, repli sur la méthode suivante | Un site qui change ne casse plus la récolte | Banc de perturbations (classes renommées, champ déplacé, clé JSON changée, API déplacée) : ≥ 80 % de champs retrouvés sans intervention, 0 valeur fausse écrite |
| 7 | **Mémoire de la méthode gagnante par hôte et champs** ; au besoin, décision apprise **sur la méthode** (plus sur le cran) | Passes suivantes plus rapides et moins de requêtes ; ne se justifie que si les règles ne suffisent pas | Passe 2 sur une cible : ≥ 30 % de requêtes en moins à données égales (la mesure réelle de Foncia donne déjà 0,3 s) ; le modèle appris ne s'active que s'il bat les règles **et** le hasard sur ce choix |
| 8 | **Mode interactif** (questions du § 2, aperçu des 5 premières lignes) | Confort, moins de reprises | Scénarios scriptés : au plus 1 question dans les cas prévus, 0 dans les autres |
| 9 | **Mesure sur les vraies cibles** (§ 6) | Le verdict du client | Rapport généré, critères du § 6 |

Ordre : 1 d'abord parce qu'elle sert de règle du jeu à toutes les autres ; 2 et 3 apportent l'essentiel du levier (la méthode) ;
4 à 6 traitent les cas durs ; 7 et 8 ne sont faits que si la mesure intermédiaire montre un gain. Une première mesure rapide sur
3 à 5 cibles a lieu après l'étape 3 pour décider si 4 à 8 valent leur coût.

**Ce qu'on ne fait pas** : pas de nouveau bandit avant l'étape 7 et sa preuve ; pas de résolution de défi nouvelle ; pas de
contournement de robots.txt ; pas d'appel à un service externe de modèle de langue.

## 8. Questions pour le client

1. **Liste des cibles** : 10 à 20 sites, chacun avec son autorisation écrite, et pour chacun les champs voulus. Recommandation :
   commencer par 6 déjà connus de l'étude (une API GET, une API en sous-domaine, un JSON embarqué, un sitemap, un HTML servi,
   une SPA) avant d'en ajouter, pour que chaque méthode soit couverte au moins deux fois.
2. **Qui valide l'exactitude** : toi, ou moi sur un tirage au hasard que tu contrôles. Recommandation : 30 lignes par cible, tirées
   avec une graine fixe, vérifiées par toi sur 5 cibles et par moi sur les autres.
3. **Modèle de langue local** : garder `qwen3.6-35b-a3b-mlx` (LM Studio, `localhost:1234`) ou un autre ? Recommandation : garder
   celui-ci pour la mesure (cohérence avec `recette_llm.py`), le comparer à un second modèle seulement après l'étape 4.
4. **Rythme** : prudent par défaut, concurrence 1 puis jusqu'à 4 si le site le tolère. Recommandation : prudent, plafond de 200
   pages par cible pour la mesure, concurrence 1 jusqu'à validation du site par toi.
5. **Sorties attendues** : CSV et JSON suffisent-ils, ou une base (SQLite) / un export vers un autre outil ? Recommandation : CSV
   + JSON + `rapport.md` ; rien d'autre avant la mesure.
6. **Seuils de qualité** (§ 3 et § 5) : les valider ou les changer **avant** le gel. Recommandation : les garder tels quels.
7. **Doublons : quelle clé** quand la page n'en donne pas (lien, identifiant, empreinte des champs) ? Recommandation : lien
   absolu, sinon empreinte des champs obligatoires.
8. **Le mot « mode interactif »** : texte guidé dans le terminal, ou une interface ? Recommandation : terminal
   uniquement, une question à la fois ; l'interface plus tard si besoin.
9. **Cibles sous défi** (M8) : les inclure dans la mesure ? Recommandation : en inclure au plus 2, avec une fenêtre visible, car
   cela dépend de la réponse du site et brouille la comparaison des méthodes.
10. **Exploration sur sites réels** : toujours interdite (liste vide), ou ouverte pour 1 ou 2 cibles pour que la décision apprise
    puisse s'entraîner ? Recommandation : rester interdit jusqu'à l'étape 7 ; ne l'ouvrir qu'avec autorisation écrite explicite.
11. **Liste des 9 méthodes** (§ 3) : est-ce bien ta numérotation ? Recommandation : si elle diffère, on garde la mienne comme
    grille de mesure et on la fait correspondre à la tienne dans le rapport.

## Points que je n'ai pas pu vérifier
- Les chiffres de l'étude réelle sont ceux du client, non revérifiés (le document le dit lui-même).
- Les seuils des § 3, 4 et 5 sont des **hypothèses** posées sans mesure ; seul leur gel avant la mesure leur donne un sens.
- La réutilisation du code de `sans_recette.py` pour d'autres domaines que l'immobilier n'a pas été essayée : son lexique est
  centré sur les annonces ; c'est un risque de l'étape 3, à mesurer sur le banc avant de promettre.
