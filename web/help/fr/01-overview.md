# Vue d'ensemble

smart-able prend une sauvegarde ou un export de zone de conservation SMART, l'extrait pour que vous puissiez le parcourir ici, et le charge dans un site EarthRanger. Les étapes, dans l'ordre :

1. **Téléverser** un zip de sauvegarde du système SMART, un dossier d'installation de SMART Desktop compressé, ou un export de zone de conservation. Le jeu de données vous appartient ; partagez-le ensuite avec vos collègues depuis sa page.
2. **Extraire** : une tâche de fond de quelques minutes. Elle lit la base de données, écrit un site consultable pour chaque zone de conservation et publie un lot de migration pour chacune. La liste des jeux de données se met à jour d'elle-même pendant que la tâche s'exécute.
3. **Parcourir** les données extraites depuis la page du jeu de données (**Parcourir** dans sa **Vue d'ensemble**, ou les vues sous **Données** dans la barre latérale) : patrouilles, waypoints, observations, modèle de données, et les particularités que l'extraction a relevées.
4. **Enregistrer un site** : un hôte EarthRanger et un jeton d'API. Le jeton est vérifié avant d'être enregistré. Voir *Sites et jetons*.
5. **Charger** une zone de conservation dans un site depuis la page du jeu de données, dans sa **Vue d'ensemble**, ou sous **Chargements** dans la barre latérale. Un chargement produit d'abord un plan de tout ce qu'il écrirait ; vous confirmez le plan, et l'exécution l'écrit. Là où le site a besoin de quelque chose que seule une personne peut faire, l'exécution s'arrête et vous dit quoi. Voir *Charger un jeu de données* et *Quand un chargement s'arrête*.

Tout ce que vous téléversez, extrayez et chargez n'est partagé qu'avec les personnes avec qui vous le partagez. L'équipe d'assistance d'EarthRanger peut aussi consulter les jeux de données et les sites, pour aider à une migration ; elle ne peut ni les modifier ni charger de données. Supprimer un jeu de données supprime ses données extraites, ses lots et ses enregistrements de chargement ; cela ne retire jamais rien d'EarthRanger.

La sauvegarde téléversée elle-même est conservée pendant une durée limitée (30 jours sur l'application hébergée), puis supprimée automatiquement. La page du jeu de données indique la date, et le propriétaire du jeu de données peut supprimer la sauvegarde plus tôt. Les données extraites ne sont pas concernées : elles restent jusqu'à la suppression du jeu de données. Pour extraire de nouveau une fois la sauvegarde disparue, téléversez-la de nouveau depuis l'onglet **Sauvegarde** du jeu de données. Vous pouvez aussi y téléverser une sauvegarde plus récente de la même base de données SMART : elle remplace celle qui est conservée, et le jeu de données est extrait de nouveau à partir d'elle. Les chargements listés pour le jeu de données restent. Tant que la sauvegarde est stockée, vous et les personnes avec qui vous partagez le jeu de données pouvez la télécharger depuis l'onglet **Sauvegarde**. C'est la base de données SMART complète, avec ses comptes d'utilisateur ; ne partagez un jeu de données qu'avec des personnes autorisées à l'avoir. L'équipe d'assistance ne peut pas la télécharger.

## De SMART : une sauvegarde ou un export {#upload-file}

Il vous faut un seul fichier, pas les trois. L'application accepte n'importe lequel de ceux-ci, sous la forme d'un seul fichier `.zip` :

- **Un export de zone de conservation.** Il contient une seule zone de conservation. SMART le nomme `SMART_<area identifier>_<date>.bak.zip` (identifiant de la zone, puis date).
- **Une sauvegarde du système SMART.** SMART la nomme `SMART_<date>.bak.zip`. Elle contient toutes les zones de conservation de cette copie de SMART ; vous choisirez plus tard laquelle charger.
- **Un dossier SMART Desktop compressé.** Compressez en zip tout le dossier à partir duquel SMART Desktop s'exécute, SMART Desktop étant fermé. Utilisez cette solution lorsque vous ne pouvez pas lancer SMART pour faire un export ou une sauvegarde.

Téléversez le `.zip` tel quel. Ne le décompressez pas, et ne téléversez pas un fichier qui se trouve à l'intérieur.

## De SMART : fichiers du modèle de données seulement {#model-only}

Quand vous n'avez que ce que produit « exporter le modèle de données » de SMART, vous n'avez pas besoin d'une sauvegarde. Choisissez **Fichiers du modèle de données seulement** dans la fenêtre de téléversement et indiquez le **Code de la zone de conservation** : utilisez le code que la zone a dans SMART, pour qu'un export complet de cette zone, téléversé plus tard, arrive au même endroit. Choisissez ensuite un `.xml` de modèle de données et autant de `.xml` de modèles configurables que vous voulez, ensemble, ou un seul `.zip` qui les contient.

Le jeu de données apparaît comme **Modèle de données seulement**. Il montre l'onglet **Modèle de données** et aucun autre : il n'y a ni patrouilles, ni points de passage, ni observations à parcourir, ni à charger. **Télécharger les fichiers** vous rend les fichiers exactement tels que vous les avez téléversés. Le genre d'un jeu de données est fixé à sa création : on ne peut pas y téléverser une sauvegarde, ni téléverser des fichiers de modèle de données dans un jeu de données de sauvegarde. Pour téléverser une sauvegarde de la même zone, créez un nouveau jeu de données. Voir *Charger un jeu de données* pour ce que fait un chargement de celui-ci.
