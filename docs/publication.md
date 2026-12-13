# Politique de publication

Le dépôt public contient le code, les tests autonomes, les configurations, les évaluations numériques, les pointeurs DVC revus, les dépendances verrouillées pour la CI CPU et le snapshot public de métadonnées.

La publication validée au 23 novembre 2026 est le commit [`ae52ff9b5f16ef02943d22b8ddea8b0586954aad`](https://github.com/mariem-abida/SolarVision-AI/commit/ae52ff9b5f16ef02943d22b8ddea8b0586954aad), sur `codex/phase4-publication-ci`. Son [run `45162795286`](https://github.com/mariem-abida/SolarVision-AI/actions/runs/45162795286) compte quatre jobs SUCCESS, dont 170 tests backend, 124 tests frontend, les builds et smokes Docker. Aucune PR ou fusion dans `main` n'a été réalisée pendant cette publication. Les modifications ultérieures ne sont pas couvertes automatiquement par ce résultat.

Les éléments suivants restent locaux et sont exclus de Git et des contextes Docker concernés : datasets, checkpoints/exports de modèles, bases SQLite et journaux, identifiants OAuth, clés, fichiers d'environnement privés, archives de sauvegarde, historiques et preuves brutes sous `reports/audits/`.

Le snapshot `configs/dashboard-snapshot.json` est une exception explicite : il ne contient que des métadonnées publiques allowlistées, avec provenance et empreintes. Il n'embarque ni `mlflow.db`, ni dataset, ni poids, ni URL privée de remote ou credential. Ses valeurs doivent provenir des sources réelles ; la CI vérifie leur structure/intégrité et ne les régénère pas à partir de valeurs artificielles.

Les captures sous `docs/assets/` montrent uniquement des pages de métadonnées. Elles ne contiennent aucune image d'inspection, aucune ligne d'historique et aucun secret. Les douze mosaïques `val_batch*.jpg` d'évaluation contenant des pixels de datasets ont été retirées du suivi dans `2ee035158e306b0920d1afc39dc8cf88e3eed12c` ; leurs fichiers locaux sont préservés. Leur contenu reste présent dans les anciens commits : l'historique Git a été conservé, sans réécriture.

Les pointeurs `.dvc` sont des descripteurs de contenu, pas les artefacts qu'ils référencent. Les anciens pointeurs de sauvegarde n'autorisent pas la publication des archives correspondantes. Aucune opération DVC distante n'est nécessaire à la CI et aucune synchronisation n'est annoncée sans vérification.

## Préparation avant commit

Utiliser une liste explicite de chemins revus. Vérifier les contenus réellement destinés au commit avec `scripts/check_publication_safety.py`, y compris les blobs de l'index après staging. Un `.gitignore` seul ne protège pas un fichier déjà suivi ; l'audit de l'arbre complet et des retraits prévus est donc distinct de la liste des nouveaux fichiers.

Les bases, datasets et sauvegardes ne sont jamais supprimés pour obtenir un arbre de publication propre. L'export de validation est une copie du code autorisé, sans ces données. Un retrait prévu de fichier sensible ou de mosaïque utilise uniquement un retrait de l'index Git après autorisation, en conservant le fichier de travail.

Les commits et pushes de phase 4 ont été autorisés puis vérifiés au SHA exact ; la CI de `ae52ff9` a réellement réussi. Toute nouvelle publication conserve une sélection explicite et une décision séparée. Un ancien run réussi n'est pas une preuve pour de nouveaux changements.

Le scanner réduit le risque de publication accidentelle avec des règles de chemins, types et signatures de secrets. Il ne remplace pas la revue humaine et n'affirme pas une absence universelle de secrets dans tout l'historique Git. Les valeurs détectées sont toujours masquées dans ses rapports.

## Dossier académique et démonstration

Le [dossier académique](academic/README.md) organise le récit, les figures et la remise. Le [scénario de soutenance](academic/08-demo-defense.md) distingue consultation de l'historique existant et inférence dans un environnement isolé après choix explicite. Les captures publiques existantes peuvent illustrer les métadonnées ; une image de dataset, un export d'inspection ou un historique privé demande une revue de partage avant toute inclusion publique.

Publier le code ou réussir la CI ne met pas à jour Kubernetes. Le cluster conserve les images `postfix-20261121` validées avec les modèles réels ; le correctif Pillow récent reste distinct de cette livraison. Les limites DVC distante, MLflow HTTP et WCAG exhaustive restent indiquées dans la [synthèse de validation](validation/kubernetes-validation.md).
