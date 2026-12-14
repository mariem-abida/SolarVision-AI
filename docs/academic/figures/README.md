# Figures, diagrammes et conditions de lecture

Les six premiers schémas sont des représentations conceptuelles reconstruites à partir du code. Les quatre autres figures représentent uniquement des valeurs déjà enregistrées. Aucune image de dataset ou d’inspection utilisateur n’est intégrée.

SVG : insertion vectorielle. PNG : insertion bureautique. DOT et Mermaid : sources éditables des schémas ; `diagram-specifications.json` est leur source commune. Les manifestes de rendu contiennent les empreintes et les valeurs tracées.

## Figure 1 — Pipeline de données et preuves expérimentales

Les sept corpus décrits ne sont pas tous utilisés par les quatre expériences. Le regroupement PVF-10 est un protocole local distinct du split publié. Le flux est historique, sans entraînement exécuté en phase 5.

![Figure 1 : Pipeline de données et preuves expérimentales](01-data-pipeline.png)

[SVG](01-data-pipeline.svg) · [PNG](01-data-pipeline.png)
 · [Source Mermaid](../diagrams/01-data-pipeline.mmd) · [Source DOT](../diagrams/01-data-pipeline.dot)

Sources du dépôt : [src/data/prepare_pvf10_grouped.py](../../../src/data/prepare_pvf10_grouped.py); [src/detection/train_panel_full.py](../../../src/detection/train_panel_full.py); [src/detection/train_defect_full.py](../../../src/detection/train_defect_full.py); [src/classification/train_resnet18.py](../../../src/classification/train_resnet18.py); [src/classification/train_vit.py](../../../src/classification/train_vit.py).

## Figure 2 — Modèles indépendants et domaines d'entrée

Le logiciel ne chaîne pas automatiquement les boîtes YOLO vers ResNet18. Le crop thermique est fourni par l'utilisateur. ViT-Tiny est un comparateur hors endpoint ; le dessin ne prétend pas reproduire toutes les couches internes.

![Figure 2 : Modèles indépendants et domaines d'entrée](02-deep-learning-models.png)

[SVG](02-deep-learning-models.svg) · [PNG](02-deep-learning-models.png)
 · [Source Mermaid](../diagrams/02-deep-learning-models.mmd) · [Source DOT](../diagrams/02-deep-learning-models.dot)

Sources du dépôt : [src/inference/pipeline.py](../../../src/inference/pipeline.py); [src/classification/train_resnet18.py](../../../src/classification/train_resnet18.py); [src/classification/train_vit.py](../../../src/classification/train_vit.py).

## Figure 3 — Frontend, FastAPI, modèles et historique

Le navigateur appelle une URL accessible depuis l'hôte, pas le DNS privé du cluster. Le cache est partitionné par URL API ; l'import legacy exige une action explicite. Les exports utilisent les résultats réels et ne réécrivent pas les anciennes inspections.

![Figure 3 : Frontend, FastAPI, modèles et historique](03-fastapi-frontend.png)

[SVG](03-fastapi-frontend.svg) · [PNG](03-fastapi-frontend.png)
 · [Source Mermaid](../diagrams/03-fastapi-frontend.mmd) · [Source DOT](../diagrams/03-fastapi-frontend.dot)

Sources du dépôt : [src/api/main.py](../../../src/api/main.py); [src/api/history.py](../../../src/api/history.py); [src/api/contracts.py](../../../src/api/contracts.py); [frontend/src/components/solar/workspace.tsx](../../../frontend/src/components/solar/workspace.tsx).

## Figure 4 — Traçabilité DVC, MLflow et snapshot public

Les checkpoints sont chargés depuis le système de fichiers, pas automatiquement depuis le registre MLflow. Les remotes configurés ne prouvent ni accès distant ni synchronisation. Le snapshot est une capture datée, pas une liaison active aux services.

![Figure 4 : Traçabilité DVC, MLflow et snapshot public](04-dvc-mlflow.png)

[SVG](04-dvc-mlflow.svg) · [PNG](04-dvc-mlflow.png)
 · [Source Mermaid](../diagrams/04-dvc-mlflow.mmd) · [Source DOT](../diagrams/04-dvc-mlflow.dot)

Sources du dépôt : [src/api/dashboard.py](../../../src/api/dashboard.py); [src/api/dashboard_snapshot.py](../../../src/api/dashboard_snapshot.py); [configs/dashboard-snapshot.json](../../../configs/dashboard-snapshot.json); [src/inference/pipeline.py](../../../src/inference/pipeline.py).

## Figure 5 — CI validée et livraison sous contrôle explicite

Run 45162795286, tentative 1, commit ae52ff9 : quatre jobs SUCCESS. Les images du runner sont éphémères, sans poids. Aucun registre d'images n'est alimenté et aucun déploiement n'est déclenché par ce workflow.

![Figure 5 : CI validée et livraison sous contrôle explicite](05-ci-delivery.png)

[SVG](05-ci-delivery.svg) · [PNG](05-ci-delivery.png)
 · [Source Mermaid](../diagrams/05-ci-delivery.mmd) · [Source DOT](../diagrams/05-ci-delivery.dot)

Sources du dépôt : [.github/workflows/ci.yml](../../../.github/workflows/ci.yml); [scripts/ci_smoke_images.py](../../../scripts/ci_smoke_images.py).

## Figure 6 — Déploiement local actuellement documenté

Topologie issue des manifestes et des preuves de phase 3, relue sans commande Kubernetes en phase 5. Les images postfix-20261121 sont distinctes du code publié ae52ff9. Les accès port-forward sont une procédure documentée, pas une opération lancée pour créer cette figure.

![Figure 6 : Déploiement local actuellement documenté](06-kubernetes-deployed.png)

[SVG](06-kubernetes-deployed.svg) · [PNG](06-kubernetes-deployed.png)
 · [Source Mermaid](../diagrams/06-kubernetes-deployed.mmd) · [Source DOT](../diagrams/06-kubernetes-deployed.dot)

Sources du dépôt : [kubernetes/solarvision-api.yaml](../../../kubernetes/solarvision-api.yaml); [kubernetes/solarvision-frontend.yaml](../../../kubernetes/solarvision-frontend.yaml).

## Figure 7 — Détection : évaluations de test enregistrées

Deux tâches et corpus distincts : comparaison descriptive, pas compétition contrôlée entre architectures. Les barres reprennent les JSON existants, sans réévaluation.

![Figure 7 : Détection : évaluations de test enregistrées](07-detection-benchmarks.png)

[SVG](07-detection-benchmarks.svg) · [PNG](07-detection-benchmarks.png)

Sources du dépôt : [reports/detection/panel/test_metrics.json](../../../reports/detection/panel/test_metrics.json); [reports/detection/defect/test_metrics.json](../../../reports/detection/defect/test_metrics.json).

## Figure 8 — Classification : test groupé PVF-10

Même test groupé de 559 images. Résultats des checkpoints existants ; aucune répétition multi-seeds ni estimation de significativité nouvelle.

![Figure 8 : Classification : test groupé PVF-10](08-classification-benchmarks.png)

[SVG](08-classification-benchmarks.svg) · [PNG](08-classification-benchmarks.png)

Sources du dépôt : [reports/classification/resnet18/test_metrics.json](../../../reports/classification/resnet18/test_metrics.json); [reports/classification/vit_tiny/test_metrics.json](../../../reports/classification/vit_tiny/test_metrics.json).

## Figure 9 — YOLO Defect : historique de validation

50 lignes numériques du CSV historique. Ce sont des scores de validation, pas la courbe du jeu de test. L’époque interne exacte de best.pt n’est pas déduite du maximum d’une métrique.

![Figure 9 : YOLO Defect : historique de validation](09-defect-validation-history.png)

[SVG](09-defect-validation-history.svg) · [PNG](09-defect-validation-history.png)

Sources du dépôt : [runs/solarvision/defect_detection_full-2/results.csv](../../../runs/solarvision/defect_detection_full-2/results.csv).

## Figure 10 — F1 par classe : rapports de test existants

Scores TXT déjà arrondis, supports du test groupé. La classe break ne compte que huit exemples ; aucun intervalle de confiance n’a été fabriqué.

![Figure 10 : F1 par classe : rapports de test existants](10-classification-class-f1.png)

[SVG](10-classification-class-f1.svg) · [PNG](10-classification-class-f1.png)

Sources du dépôt : [reports/classification/resnet18/classification_report.txt](../../../reports/classification/resnet18/classification_report.txt); [reports/classification/vit_tiny/classification_report.txt](../../../reports/classification/vit_tiny/classification_report.txt).

## Reconstruction

Les outils de documentation sont séparés du runtime applicatif. Utiliser un environnement dédié ; ne pas réinstaller les dépendances CUDA existantes. Voir [le guide des outils](../tools/README.md).

Les courbes de validation ne sont pas des courbes de test. Les valeurs par classe issues des rapports TXT conservent leur arrondi d’origine. Les graphiques de détection décrivent deux tâches distinctes et ne prouvent pas une comparaison contrôlée de modèles.
