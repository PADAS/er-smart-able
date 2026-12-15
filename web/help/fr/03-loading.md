# Charger un jeu de données

Un chargement place une zone de conservation d'un jeu de données dans un site. Lancez-le depuis la page du jeu de données avec **Charger dans EarthRanger**, dans sa **Vue d'ensemble**, ou sous **Chargements** dans la barre latérale, en choisissant la zone de conservation, le site, la langue des libellés, les modèles à charger, le groupe (la liste des écogardes) dans lequel les écogardes sont choisis, et la catégorie d'événements.

## Un plan, puis la confirmation

Chaque chargement commence par un **plan** : un essai à blanc qui interroge le site mais n'écrit rien. Il montre ce que la vraie exécution créerait, mettrait à jour ou désactiverait, les constats sur lesquels elle s'arrêterait, et les patrouilles qu'elle importerait. Lisez-le, puis appuyez sur **Confirmer et charger**. Si le plan montre déjà des constats bloquants, le bouton indique où l'exécution s'arrêtera ; l'exécution écrit tout de même tout ce qui précède ce point, de sorte que confirmer est la façon normale d'avancer.

## Les quatre étapes

Une exécution parcourt les étapes dans l'ordre. Chacune est idempotente : une seconde exécution la refait sans dommage et atteint ce qui reste.

| Étape | Ce qu'elle écrit dans EarthRanger |
|---|---|
| **Types d'événement** | La catégorie d'événements et un type d'événement par catégorie SMART, avec leurs champs et leurs listes de choix, à partir du modèle de données (et du modèle configurable, s'il en a été choisi un). Les types existants sont mis à jour, pas dupliqués. |
| **Configuration des patrouilles** | Les types de patrouille, les champs de patrouille universels, les sujets écogardes (un par employé SMART qui a patrouillé), leur appartenance au groupe de la liste des écogardes, et les choix de station. Tout ce que l'API ne peut pas faire devient un constat : équipes, icônes, autorisations. |
| **Vérification préalable** | N'écrit rien. Vérifie que le site a tout ce dont les patrouilles ont besoin : types de patrouille, équipes, sujets, types d'événement, champs. |
| **Patrouilles et incidents** | Les patrouilles elles-mêmes, chacune avec ses étapes de patrouille, ses membres, son tracé et les événements issus de ses waypoints, et les incidents indépendants, chacun sous forme d'événements hors patrouille avec ses photos et ses documents. Un registre consigne chaque patrouille et chaque incident au moment où ils arrivent, de sorte qu'une exécution peut être reprise sans rien dupliquer. |

## La règle d'arrêt

Après la configuration des patrouilles et après la vérification préalable, l'exécution s'arrête si un constat est **bloquant**. Le statut du chargement devient `needs_attention` et les constats disent quoi faire. Rien de ce qui a déjà été écrit n'est annulé. Corrigez le site, puis appuyez sur **Continuer** : l'exécution repart de la première étape, ce qui est rapide puisque tout est déjà là, et atteint les patrouilles.

Les **avertissements** n'arrêtent jamais une exécution. Ils consignent quelque chose qu'il est utile de savoir, comme une catégorie désactivée ou un waypoint dont les événements ne peuvent pas être regroupés.

Les patrouilles qui échouent pendant l'import n'arrêtent pas les autres. À la fin, elles deviennent un seul constat bloquant qui énumère chaque erreur ; **Continuer** ne réessaie que ces patrouilles.

## Groupe des écogardes {#load-roster}

Le groupe des écogardes est le groupe de sujets EarthRanger dans lequel on choisit les écogardes d'une patrouille. Le chargement crée un sujet pour chaque employé SMART qui a patrouillé et les ajoute à ce groupe.

- **Laissez le champ vide** pour utiliser le premier groupe listé sous **Patrol configuration › member subject groups** sur le site.
- **Nommez un groupe** pour utiliser celui-là. Il doit déjà exister sur le site : le chargement ne le crée pas.

Si aucun groupe n'est nommé et que la configuration des patrouilles du site n'en liste aucun, les écogardes sont créés quand même, et la page du chargement vous donne l'étape pour [les mettre dans un groupe](#finding-roster_group).

## Catégorie d'événements {#load-category}

La catégorie d'événements est la catégorie EarthRanger où vont les types d'événement que ce chargement crée. Par défaut, c'est `smart-<conservation area id>`, ou `SMART` pour un chargement avec un modèle configurable : EarthRanger affiche la catégorie comme « SMART » suivi du nom du modèle. Un chargement dont l'ensemble de types d'événement a son propre nom, différent de celui du modèle, reçoit `smart-<event type set name>`. Quand le site a déjà les types d'événement de ce chargement, ils restent dans leur catégorie et les nouveaux les y rejoignent, quoi qu'on saisisse ici. La page du chargement nomme cette catégorie une fois le plan établi.

## Plusieurs zones de conservation sur un même site {#load-sets}

Les zones de conservation qui utilisent le même modèle de données partagent ses types d'événement sur un site ; une seule requête les couvre donc toutes.

- **Sans modèle configurable**, chaque chargement sur le site écrit le même ensemble de types d'événement et de listes d'options.
- **Avec un modèle configurable**, les chargements qui ont le même nom d'**ensemble de types d'événement** partagent un seul ensemble. Ce nom est celui du modèle configurable, sauf si vous le changez. Donnez-lui un autre nom pour garder les types d'événement d'un modèle à part de ceux d'un autre modèle du même nom. Donnez un même nom à deux modèles pour les réunir.
- **Avec plusieurs modèles** dans un chargement, cochez chacun sous **Modèles à charger** : le modèle de données de base et n'importe lequel des modèles configurables de la zone. Chaque modèle reçoit ses propres types d'événement et sa propre catégorie d'événements, et le plan montre les types d'événement de chaque modèle sous son nom. Quand le chargement comporte des patrouilles ou des incidents, **Enregistrer les patrouilles et les incidents avec** choisit le seul modèle dont les types d'événement servent à les enregistrer. Dans un même chargement, chaque modèle configurable a besoin de son propre nom d'ensemble.

Un chargement ne fait qu'ajouter à un ensemble. Il crée les types d'événement et les options de liste qui manquent au site. Ce qu'il fait de ceux que le site a déjà dépend de votre choix (voir « Modifications faites sur le site » ci-dessous). Il ne désactive jamais une option ni un type d'événement, et ne déplace jamais un type d'événement vers une autre catégorie. Une option ou un type d'événement retiré de SMART reste donc actif sur le site jusqu'à ce qu'un administrateur le désactive.

Si le modèle de cette zone de conservation diffère de ce que le site a déjà sous le même nom, le plan liste les types d'événement qui diffèrent, et avertit quand le chargement ajouterait des options aux listes du site.

Une zone de conservation chargée avant le partage des types d'événement garde ses propres types d'événement sur ce site. La page du chargement le dit, et le nom de l'ensemble ne s'applique pas.

## Historique par modèle {#load-history}

Lorsqu'un chargement comporte un modèle configurable et des patrouilles ou des incidents, **Enregistrer les patrouilles et les incidents avec** propose **Le modèle auquel appartient chaque observation**. C'est le choix de départ pour un jeu de données extrait depuis que smart-able conserve le modèle de chaque waypoint. Chaque observation va alors aux types d'événement d'un modèle :

1. le modèle configurable qui a enregistré son waypoint, lorsque ce modèle est coché et possède la catégorie. SMART 8 enregistre le modèle ; les waypoints plus anciens n'en nomment aucun.
2. Sinon, le seul modèle configurable coché qui possède la catégorie.
3. Sinon, le modèle de données de base. L'historique par modèle le charge toujours, de sorte que chaque observation a un type d'événement où aller : sa case reste cochée et verrouillée tant que ce choix est fait.

Une catégorie que possèdent deux modèles configurables cochés va au modèle de données de base, sauf si le waypoint nomme l'un d'eux. Une observation dont le waypoint nomme un modèle qui n'est pas coché est laissée de côté. Elle ne va pas à un autre modèle.

**Historique à charger** liste, sous chaque modèle coché, les catégories qu'il prendrait et le nombre d'observations de chacune. Décochez une catégorie pour laisser son historique de côté ; son type d'événement est tout de même créé. Une patrouille ou un incident sans aucune observation à charger n'est pas créé, et sa trace n'est pas chargée. **Charger les patrouilles sans observation** décide pour les patrouilles qui n'en ont jamais eu. Les nombres de la boîte de dialogue viennent du jeu de données. Le tableau **Observations par modèle** du plan indique ce que les types d'événement du site donnent à chaque modèle, et ce qui est laissé de côté.

## Modifications faites sur le site {#load-existing}

Après un chargement, un administrateur peut modifier sur le site les types d'événement migrés : ajouter un champ, renommer un type d'événement, reformuler ou réordonner des options de liste, en désactiver une. Le formulaire de chargement demande ce qu'un chargement ultérieur fait des **types d'événement déjà sur le site**.

- **Les laisser tels quels** est choisi, sauf si vous le changez. Le chargement n'écrit rien dans un type d'événement que le site a : son nom, ses champs et son état actif ou non restent. Il en va de même pour une option de liste : son texte, sa place dans la liste et son état actif ou non restent. Le chargement crée toujours les types d'événement et les options qui manquent au site.
- **Les mettre à jour depuis SMART** remplace le nom et les champs de chaque type d'événement qui diffère de SMART. Choisissez-le quand le modèle de données SMART lui-même a changé et que le site doit suivre. Un champ ajouté sur le site est supprimé.

Le plan liste chaque type d'événement du site qui diffère de SMART, avec les champs que seul le site a et ceux que seul SMART a. Il ne peut pas dire de quel côté vient une modification. Lisez la liste avant de lancer un chargement qui met à jour.

Quand un chargement laisse les types d'événement tels quels et que le modèle de cette zone de conservation a un champ qui manque au type d'événement du site, le plan vous en avertit. Ajoutez le champ sur le site, ou refaites le plan avec une mise à jour.

Un site qui a encore des types d'événement SMART sous l'ancienne forme d'EarthRanger (version 1) fait exception : choisissez **Les mettre à jour depuis SMART** pour son premier chargement, afin que le chargement les convertisse. Un chargement qui laisse les types d'événement tels quels ne les convertit pas, ignore ceux qui ont la même valeur, et le contrôle préalable signale alors ces types d'événement comme manquants.

Le choix porte sur les types d'événement et leurs listes d'options. Les types de patrouille et les champs de patrouille universels sont configurés comme avant.

## Charger une partie d'un jeu de données {#load-part}

**Que charger**, dans la boîte de dialogue du chargement, propose deux choix.

- **Le modèle de données, les patrouilles et les incidents**, le choix par défaut. Laissez **Patrouilles et incidents du** et **au** vides pour charger toutes les patrouilles et tous les incidents indépendants, ou renseignez l'un ou les deux pour ne charger que les patrouilles qui commencent ces jours-là ou entre eux et les incidents enregistrés ces jours-là ou entre eux. Les observations, les photos et le tracé d'une patrouille viennent avec elle ; les observations, les photos et les documents d'un incident viennent avec lui. Les dates sont celles de la zone de conservation, telles que SMART les a enregistrées. Une patrouille que SMART a stockée sans date de début est exclue de toute période. Une période ne restreint que les patrouilles et les incidents : le chargement met tout de même en place tout le modèle de données, de sorte que les actions qu'il demande à un administrateur, comme la création d'équipes, couvrent toutes les équipes de la zone de conservation, y compris celles que seules d'anciennes patrouilles ont utilisées.
- **Le modèle de données seulement** : les types d'événement, les types de patrouille et leurs champs, les écogardes en tant que sujets, et la liste des écogardes. C'est ce dont une équipe a besoin pour commencer à patrouiller et à enregistrer dans EarthRanger sans transférer son historique. Ce chargement s'arrête tout de même sur ce qu'un administrateur doit d'abord faire sur le site, comme créer des équipes.

Un chargement ultérieur dans le même site peut élargir la période ou ajouter les patrouilles et les incidents. Tout ce qui est déjà importé est ignoré. La page du chargement et la page **Chargements** du jeu de données nomment ce que chaque chargement a écrit, par exemple « Modèle de données seulement » ou « Patrouilles et incidents du 2023-01-01 au 2024-12-31 ».

## Un jeu de données fait de fichiers du modèle de données {#load-model-only}

Un chargement d'un jeu de données **Modèle de données seulement** n'a qu'une étape, **Types d'événement**. Il crée les types d'événement, leurs choix de listes déroulantes et la catégorie d'événements, et rien d'autre : ni types de patrouille, ni champs universels de patrouille, ni écogardes, ni effectif, ni patrouilles. La fenêtre de chargement ne demande ni ce qu'il faut charger, ni le groupe des écogardes, ni les dates.

- Un chargement peut prendre plusieurs modèles : cochez-les sous **Modèles à charger**. Six modèles configurables peuvent faire un seul chargement, chacun dans son propre ensemble de types d'événement.
- Rien n'est modifié dans vos fichiers en chemin : les types d'événement sont créés à partir d'eux exactement tels que vous les avez téléversés.
- Une sauvegarde complète ou un export de zone de conservation de la même zone, téléversé plus tard, est un **nouveau jeu de données**. Son chargement dans le même site retrouve les mêmes types d'événement, tant que le nom de l'**ensemble de types d'événement** et la catégorie d'événements restent tels quels. Avec **Les laisser tels quels**, il les conserve et ne crée que ce qui manque ; son plan liste ceux qui diffèrent. Si quelqu'un donne à l'un des deux chargements un autre nom d'ensemble ou une autre catégorie, le plan montre les types d'événement comme nouveaux : c'est le signe qu'il faut s'arrêter et vérifier.

## Longues exécutions et reprise

Une exécution importe d'abord chaque patrouille avec ses observations et ses photos, puis les tracés de chaque patrouille. La barre de progression montre la phase en cours, la vitesse, et le temps restant dans cette phase.

La durée d'une exécution dépend de la vitesse à laquelle le site EarthRanger écrit, pas de smart-able. Chaque observation prend environ 0,8 seconde, et les points de tracé en ajoutent un peu ; une zone de conservation de 70 000 observations prend donc environ une journée. Deux chargements dans deux sites différents s'exécutent côte à côte à pleine vitesse ; deux chargements dans le même site ne feraient que se ralentir.

Une tâche Cloud Run peut s'exécuter 24 heures au plus ; au bout de 22 heures d'exécution, la tâche cesse donc de prendre de nouvelles patrouilles, termine celle qui est en cours, enregistre son registre et lance une nouvelle exécution d'elle-même. Le statut du chargement est `continuing` pendant ce temps, et la page nomme la reprise qu'elle chronomètre. Rien n'est perdu et rien n'est importé deux fois. Un chargement peut reprendre jusqu'à dix fois avant d'être marqué en échec ; c'est bien plus que ce dont un jeu de données a besoin.

Si une tâche est tuée net, par une panne par exemple, elle ne peut pas rendre compte. Le chargement garde son dernier statut jusqu'à l'expiration de sa réservation, environ 25 heures après le démarrage de la tâche ; la page propose alors **Continuer**, qui reprend à partir du registre.

## Donner des comptes aux écogardes {#rangers-accounts}

La configuration des patrouilles crée un sujet par employé SMART qui figure dans une patrouille ou qui est encore en poste, et l'import y place ses patrouilles, ses tracés et ses rapports. Un écogarde qui utilise ensuite EarthRanger Mobile a besoin d'un compte d'utilisateur **lié à ce sujet** : les tracés d'un utilisateur vont à son sujet lié, et les événements qu'il rapporte le portent comme *reported by* (rapporté par). Sans ce lien, sa première connexion crée un second sujet et l'historique se scinde.

La section **Écogardes** de la page du chargement, et la page **Associer les écogardes** du jeu de données (qui montre le chargement le plus récent ayant atteint la configuration des patrouilles), énumèrent chacune de ces personnes, avec le nom exactement tel qu'il est sur le site, l'indication que la personne est encore active ou non dans SMART, et deux nombres de patrouilles : dans les patrouilles que ce chargement importe (sa période, s'il y en a une) et dans tout le jeu de données. Un écogarde encore en poste et sans patrouille affiche 0, et un chargement du modèle de données seulement, qui n'importe aucune patrouille, n'affiche que le nombre pour tout le jeu de données. Le fichier CSV téléchargeable a les mêmes lignes, plus une colonne e-mail vide.

Une ligne marquée *fiche d'employé supprimée dans SMART* est un membre de patrouille dont la fiche d'employé n'existe plus ; son sujet est nommé par un identifiant. Personne ne peut se connecter sous ce nom, il n'a donc pas besoin de compte.

Pour donner un compte à un écogarde, dans l'administration Django, ouvrez **Users › add**, saisissez le nom tel qu'il est listé et, dans le champ **linked subject**, choisissez son sujet par ce nom. Faites-le avant qu'il ne se connecte. Aujourd'hui, le lien ne peut être fait que du côté de l'utilisateur, et seulement par un administrateur.

Si les comptes sont créés autrement, assurez-vous que le prénom et le nom de l'utilisateur correspondent exactement au nom du sujet et que le réglage du sujet du fournisseur de source ER Track est « use existing » : EarthRanger lie alors le sujet à la première connexion de l'écogarde en faisant correspondre le nom. Un nom qui diffère d'une lettre reçoit à la place un nouveau sujet, vide.

## Refaire le plan et supprimer

**Refaire le plan** lance un nouveau plan pour un chargement planifié, arrêté, en échec ou terminé, par exemple après avoir corrigé le site, pour voir ce qui reste. **Supprimer ce chargement** retire l'enregistrement que smart-able garde du chargement, son registre, son plan et son journal. Cela ne retire rien d'EarthRanger.

Un seul chargement d'une zone de conservation donnée dans un site donné peut être actif à la fois. En lancer un autre est refusé jusqu'à ce que le premier se termine ou s'arrête.
