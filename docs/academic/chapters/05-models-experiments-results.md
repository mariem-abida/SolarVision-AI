# 5. Modèles, protocole expérimental et résultats

## 5.1. Deux problèmes scientifiques et quatre modèles

SolarVision AI comporte deux détecteurs YOLO11n et deux classifieurs thermiques évalués historiquement. Le détecteur Panel localise une seule catégorie de panneau ; le détecteur Defect localise une seule catégorie de défaut. ResNet18 et ViT-Tiny attribuent une des dix étiquettes PVF-10 à un recadrage thermique compatible. Les scores de ces tâches ne partagent ni la même définition ni le même jeu de test.

ResNet18 appartient à la famille des réseaux résiduels décrite par [He et al., CVPR 2016](https://openaccess.thecvf.com/content_cvpr_2016/html/He_Deep_Residual_Learning_CVPR_2016_paper.html). Le comparateur Transformer est instancié par timm sous le nom vit_tiny_patch16_224 ; le principe de la classification par séquences de patches est documenté dans [Dosovitskiy et al., ICLR 2021](https://arxiv.org/abs/2010.11929). Ces références fondent les familles de modèles ; les expériences SolarVision ne reproduisent pas les grands protocoles de préentraînement de ces articles.

Les deux détecteurs utilisent la variante nano YOLO11. La [documentation officielle Ultralytics](https://docs.ultralytics.com/models/yolo11/) distingue le logiciel et ses modèles des articles de recherche et indique l'absence de publication scientifique formelle dédiée à YOLO11. Elle est citée comme documentation technique ; aucun article YOLO11 fictif n'est ajouté.

Les trois modèles opérationnels servis par l'API sont Panel, Defect et ResNet18. ViT-Tiny reste un comparateur scientifique et une entrée du registre, sans quatrième endpoint. Les méthodes d'inférence actuelles sont indépendantes ; aucune boucle automatique détecteur de panneaux → recadrage → classifieur n'est revendiquée.

## 5.2. Sources, checkpoints et niveaux de reproductibilité

Les quatre [JSON d'évaluation](../../../reports/) constituent les sources numériques principales. Les [scripts d'évaluation](../../../src/classification/) documentent le calcul ; ils ont été lus comme texte et n'ont pas été importés ou exécutés. L'[annexe scientifique](../annexes/scientific-evidence.json) conserve valeurs exactes, sources SHA256, paramètres et historiques CSV. Les empreintes des checkpoints proviennent des contrôles de conservation déjà réalisés ; aucun poids n'a été désérialisé pendant cette rédaction.

| Modèle / checkpoint retenu | Taille en octets | Époque du checkpoint démontrée | SHA256, préfixe ; valeur complète dans l'annexe |
|---|---:|---|---|
| YOLO Panel — panel_detection_full/weights/best.pt | 5 461 530 | Non établie par les métadonnées textuelles examinées | 6271a06dc9bea634… |
| YOLO Defect — defect_detection_full-2/weights/best.pt | 5 472 218 | Non établie par les métadonnées textuelles examinées | f9cbac6b64c1aa19… |
| ResNet18 — resnet18_best.pth | 44 807 819 | 11, reprise dans le JSON d'évaluation historique | 60589bcc89401e49… |
| ViT-Tiny — vit_tiny_best.pth | 22 165 315 | 9, reprise dans le JSON d'évaluation historique | ec4686efa0c3f539… |

Les chemins complets et MD5 sont également reliés aux pointeurs DVC : [Panel](../../../runs/detect/runs/solarvision/panel_detection_full/weights/best.pt.dvc), [Defect](../../../runs/solarvision/defect_detection_full-2/weights/best.pt.dvc), [ResNet18](../../../models/classification/resnet18_best.pth.dvc) et [ViT-Tiny](../../../models/classification/vit_tiny_best.pth.dvc). Les binaires privés ne sont pas inclus dans le chapitre.

Une époque du meilleur checkpoint n'est pas le nombre total d'époques exécutées. De même, le maximum d'une colonne CSV ne prouve pas directement l'époque interne du fichier best.pt. Les versions exactes de tous les logiciels et des poids de préentraînement au moment des entraînements historiques ne sont pas entièrement consignées dans les sources examinées. L'épinglage de l'environnement CI final ne remplace pas ces informations.

## 5.3. Protocole de classification PVF-10

Les deux classifieurs utilisent les mêmes partitions groupées : train 4 485, validation 533, test 559, dix classes. Les scripts de test chargent le checkpoint, imposent la concordance de l'ordre des classes avec ImageFolder, passent en mode évaluation et calculent accuracy, précision macro, rappel macro et F1 macro avec zero_division=0. Les rapports texte par classe sont arrondis à deux décimales ; les JSON globaux gardent davantage de précision.

Pour la classification, l'accuracy est le nombre de prédictions correctes divisé par N. Pour chaque classe c considérée face aux autres classes, P_c=TP_c/(TP_c+FP_c), R_c=TP_c/(TP_c+FN_c) et F1_c=2P_cR_c/(P_c+R_c), avec la convention zero_division=0 des scripts. Le F1 macro est la moyenne des dix F1_c ; il n'est pas le F1 calculé en combinant la précision macro et le rappel macro.

| Paramètre observé dans les scripts | ResNet18 | ViT-Tiny |
|---|---|---|
| Instanciation timm | resnet18 | vit_tiny_patch16_224 |
| Préentraînement demandé | pretrained=True | pretrained=True |
| Taille d'entrée | 224×224 | 224×224 |
| Optimiseur | AdamW | AdamW |
| Learning rate | 0,0001 | 0,00003 |
| Weight decay | 0,0001 | 0,0001 |
| Batch | 8 | 8 |
| Maximum configuré | 15 époques | 15 époques |
| Arrêt anticipé | Patience 5 sur absence d'amélioration du F1 macro validation | Même règle |
| Sélection sauvegardée | Amélioration du F1 macro validation | Même règle |
| Graine | 42, Python/NumPy/PyTorch ; réglages cuDNN déterministes demandés | Même réglage |
| Précision mixte dans le source | Pas de bloc AMP explicite | Autocast et GradScaler activés si CUDA |

AdamW utilise une décroissance des poids découplée de l'étape d'adaptation, selon [Loshchilov et Hutter, ICLR 2019](https://arxiv.org/abs/1711.05101). L'article explique l'optimiseur ; il ne prouve pas à lui seul la meilleure configuration pour PVF-10.

Les poids de la CrossEntropyLoss suivent la formule N/(10 n_c), calculée à partir des effectifs d'entraînement de chaque classe. Les mêmes augmentations de flips, la taille et la normalisation sont détaillées au chapitre 4. Les données de validation/test ne reçoivent pas ces flips aléatoires. La durée totale réellement exécutée de chaque entraînement et la révision exacte du préentraînement restent inconnues dans les artefacts exploités ici.

### Résultats globaux sur les 559 images test

| Modèle | Accuracy | Précision macro | Rappel macro | F1 macro | Époque sauvegardée |
|---|---:|---:|---:|---:|---:|
| ResNet18 | 90,6977 % | 84,0428 % | 86,7576 % | 85,0233 % | 11 |
| ViT-Tiny | 86,7621 % | 79,8339 % | 82,1524 % | 80,7117 % | 9 |

Sources : [ResNet18 test_metrics.json](../../../reports/classification/resnet18/test_metrics.json) et [ViT-Tiny test_metrics.json](../../../reports/classification/vit_tiny/test_metrics.json).

Sur ce test et ce protocole précis, ResNet18 dépasse ViT-Tiny de **3,94 points d'accuracy** et **4,31 points de F1 macro**, par simple différence des valeurs enregistrées. Aucun intervalle de confiance, essai sur plusieurs graines ou test de significativité n'a été produit pour cette rédaction. Cette différence ne permet donc pas d'affirmer une supériorité générale des CNN sur les Transformers.

### Lecture par classe

| ID / classe | Support test | F1 ResNet18 | F1 ViT-Tiny |
|---|---:|---:|---:|
| 0 — bottom dirt | 20 | 0,88 | 0,87 |
| 1 — break | 8 | 0,63 | 0,50 |
| 2 — debris cover | 45 | 0,79 | 0,76 |
| 3 — junction box heat | 80 | 0,99 | 0,96 |
| 4 — hot cell | 110 | 0,91 | 0,85 |
| 5 — shadow | 48 | 0,84 | 0,80 |
| 6 — short circuit panel | 35 | 0,80 | 0,83 |
| 7 — string short circuit | 13 | 0,71 | 0,62 |
| 8 — substring open circuit | 54 | 0,99 | 0,98 |
| 9 — healthy panel | 146 | 0,95 | 0,90 |

Sources arrondies : [rapport ResNet18](../../../reports/classification/resnet18/classification_report.txt) et [rapport ViT-Tiny](../../../reports/classification/vit_tiny/classification_report.txt). Les valeurs du tableau ne doivent pas être moyennées à nouveau pour remplacer les valeurs macro exactes des JSON.

La classe break est difficile dans les deux rapports, avec un support de huit images et des précisions respectives de 0,55 et 0,42. String short circuit possède également un petit support et un F1 plus faible que plusieurs classes majoritaires. Inversement, ViT-Tiny obtient un F1 supérieur sur short circuit panel : 0,83 contre 0,80. Les résultats ne sont donc pas uniformes selon les catégories.

L'accuracy est pondérée implicitement par les effectifs, tandis que le F1 macro donne la même importance à chaque classe. La classe healthy panel apporte 146 des 559 exemples test ; cette distribution rend nécessaire une lecture des deux indicateurs. Les chiffres ne suffisent pas à attribuer chaque erreur au déséquilibre.

Des matrices de confusion PNG existent dans les dossiers des deux modèles, mais aucun tableau numérique des cellules hors diagonale n'a été trouvé parmi les exports textuels examinés. Ces images n'ont pas été décodées pendant cette collecte. Aucun couple précis de classes confondues, ni nombre FP/FN par classe reconstruit à partir de valeurs arrondies, n'est inventé.

## 5.4. Protocole des deux détecteurs

Les [scripts de détection](../../../src/detection/) et les args.yaml des runs complets enregistrent epochs=50, imgsz=640, batch=8, device=0, workers=0, patience=12, AdamW, lr0=0,001, seed=42 et AMP demandé. Les paramètres enregistrés comprennent weight_decay=0,0005, lrf=0,01 et un warmup de trois époques. Ce sont des configurations observées ; elles ne constituent pas une reconstitution de tous les états internes de la bibliothèque.

Le run Panel démarre depuis yolo11n.pt préentraîné. Le script Defect charge le best.pt du pilote avant le run complet, avec resume=false dans ses arguments. Il s'agit d'une initialisation depuis un checkpoint pilote ; ce champ n'est pas présenté comme une reprise avec restauration de tous les états d'optimisation.

Les augmentations enregistrées comprennent notamment hsv_h=0,015, hsv_s=0,7, hsv_v=0,4, translate=0,1, scale=0,5, fliplr=0,5, flipud=0, mosaic=1 et close_mosaic=10. Les paramètres déclarés pour des tâches différentes dans la configuration générique Ultralytics ne sont pas tous présumés appliqués à la détection. Les args et courbes numériques sont repris dans l'annexe.

Cinq CSV historiques sont identifiés : Panel pilote 3 lignes, Panel complet 50, Defect pilote 3, Defect full 3 et Defect full-2 50. Le checkpoint évalué pour les défauts est celui de full-2. Le nom « full » du dossier de trois lignes ne prouve pas cinquante époques terminées ; les deux dossiers ne sont pas concaténés artificiellement en un entraînement de 53 époques.

Les scripts evaluate_panel.py et evaluate_defect.py appellent model.val avec split=test, imgsz=640 et batch=8. Les colonnes metrics/* des CSV d'entraînement proviennent au contraire de la validation. Une dernière ligne CSV et un score test ne sont pas deux mesures interchangeables.

## 5.5. Définition et résultats des métriques de détection

La précision mesure la proportion de détections correctes parmi les détections retenues ; le rappel mesure la proportion d'objets de référence retrouvés selon les règles d'association. L'IoU compare l'intersection et l'union des boîtes. L'AP résume la relation précision/rappel à un seuil d'IoU ; mAP50 utilise 0,50, et mAP50:95 agrège les seuils de 0,50 à 0,95 par pas de 0,05. Le [code primaire d'évaluation COCO](https://github.com/cocodataset/cocoapi/blob/master/PythonAPI/pycocotools/cocoeval.py) documente ces seuils ; l'implémentation utilisée ici est celle d'Ultralytics, sans revendication d'identité complète de tous les réglages COCO.

| Modèle, une classe chacun | Précision test | Rappel test | mAP50 test | mAP50:95 test |
|---|---:|---:|---:|---:|
| YOLO11n Panel | 98,9819 % | 98,7443 % | 99,4730 % | 87,7508 % |
| YOLO11n Defect | 57,0543 % | 63,3739 % | 58,7474 % | 36,9909 % |

Sources exactes : [Panel test_metrics.json](../../../reports/detection/panel/test_metrics.json) et [Defect test_metrics.json](../../../reports/detection/defect/test_metrics.json).

Les JSON stockent les moyennes metrics.box.mp, mr, map50 et map de l'évaluateur. Le seuil de confiance exact associé aux valeurs P/R n'y est pas exporté ; il n'est pas assimilé au conf=0,25 du service d'inférence. Aucun F1 de détection absent de ces sources n'est créé à partir des moyennes P et R.

Une mAP de 99,47 % en détection de panneaux ne représente pas une accuracy de classification de défauts. Elle ne mesure ni le même objectif ni la difficulté de la même population. Aucun classement global des quatre modèles sur une seule échelle n'est scientifiquement justifié.

## 5.6. Analyse approfondie du détecteur de défauts

### Résultat test et précision de localisation

Le score test Defect est nettement inférieur au score Panel sur leurs tâches respectives. Le passage de mAP50 à mAP50:95 réduit le score Defect de **21,76 points**, contre environ 11,72 points pour Panel. Cette sensibilité aux associations plus strictes est compatible avec une difficulté de localisation ; elle ne permet pas, seule, de séparer l'effet de la localisation de celui du classement des détections.

Précision et rappel restent modérés au point retourné par l'évaluateur. Les valeurs autorisent à constater des erreurs et des omissions, mais pas à chiffrer des FP/FN absolus sans les décomptes correspondants. Les effectifs test YOLO et les AP par taille ou par seuil d'IoU ne sont pas exportés dans les JSON exploités.

Le détecteur ne possède qu'une classe « defect ». Une analyse par dix types de défauts lui attribuerait à tort les classes du classifieur PVF-10. Les matrices et courbes PNG de test sont répertoriées, mais aucune série numérique précision/rappel par seuil ni matrice numérique n'est disponible dans les sources examinées. Elles ne sont pas transcrites par estimation visuelle.

### Ce que montrent les cinquante lignes de validation

Le [CSV complet Defect](../../../runs/solarvision/defect_detection_full-2/results.csv) apporte une histoire numérique distincte du test :

| Étape du run full-2 | Précision validation | Rappel validation | mAP50 validation | mAP50:95 validation |
|---|---:|---:|---:|---:|
| Époque 1 | 0,37473 | 0,42935 | 0,34705 | 0,17508 |
| Époque 39, maximum mAP50:95 du CSV | 0,56897 | 0,63587 | 0,59769 | 0,33705 |
| Époque 46, maximum mAP50 du CSV | 0,57944 | 0,63145 | 0,59860 | 0,33514 |
| Époque 50, dernière ligne | 0,57640 | 0,63723 | 0,59780 | 0,33432 |

Entre les premières et dernières lignes, les pertes train box/cls/dfl passent respectivement de 1,93453/1,85525/1,37175 à 1,56288/1,10225/1,15544 ; les pertes validation correspondantes passent de 1,76015/1,86245/1,23071 à 1,53415/1,27130/1,07652. Il existe donc une amélioration mesurée sur ces indicateurs.

La mAP50 finit très proche de son maximum observé ; la mAP50:95 de la dernière ligne est inférieure de 0,273 point à son maximum de l'époque 39. Cette évolution décrit un gain puis un palier avec fluctuations. Elle ne constitue pas, à elle seule, un diagnostic de surapprentissage ni une preuve qu'une autre époque serait meilleure sur un site externe.

La mAP50:95 test de 0,36991 est supérieure au maximum validation du CSV de 0,33705. Ces deux nombres portent sur des partitions différentes et le fichier best.pt est évalué séparément : cette différence ne prouve ni une fuite ni une incohérence à corriger en remplaçant l'une des valeurs.

### Causes non établies et suite méthodologique possible

Les artefacts disponibles ne permettent pas d'attribuer causalement le niveau de performance à la taille des défauts, à une annotation bruitée, à la résolution, au mélange de sites ou à l'architecture nano. Ces pistes restent des hypothèses à examiner dans une future étude, avec exemples d'erreurs et annotations autorisés, effectifs d'objets, AP par taille/IoU, seuils numériques et protocole de site documenté.

De même, aucun nouvel entraînement, réglage sur le test, choix de seuil optimal ou campagne externe n'a été réalisé pour améliorer le score présenté. Le résultat de 58,75 % / 36,99 % reste une limite scientifique explicite du détecteur actuel, même lorsque les contrôles fonctionnels du service réussissent.

## 5.7. Résultats scientifiques, exemples d'inférence et CI

Les quatre évaluations précédentes sont historiques. Elles sont séparées des exemples réels de la validation fonctionnelle Kubernetes : 14 panneaux sur une image, un défaut sur une autre et ResNet18 prédisant Bottom Dirt pour la classe attendue 0 avec une confiance de 97,78 %. Une confiance sur une image n'est ni une accuracy ni une mesure de calibration probabiliste.

La phase 3 a ajouté exactement quatre inspections, incluant une image haute résolution, à un historique passant de 17 à 21. Elle vérifie l'intégration des vrais modèles, la géométrie et les exports. Les variations constatées entre CPU et CUDA, notamment 14 contre 15 boîtes sur l'exemple Panel des candidats, ne sont pas corrigées artificiellement pour forcer une égalité numérique.

Les trois artefacts ONNX ont passé des smokes CPU et des contrôles de graphe sur des exemples, sans étude exhaustive de parité. Les latences modèle, traitement serveur et navigateur sont distinctes ; elles ne constituent pas une campagne comparative chronométrée sur un protocole matériel identique.

Enfin, les 170 tests backend et 124 frontend et les quatre jobs réussis de la CI du commit ae52ff9 valident des contrats, builds et smokes sans poids privés. Ils ne produisent aucune nouvelle prédiction scientifique. Les images Kubernetes validées en phase 3 restent distinctes du dernier code publié ; le correctif Pillow de phase 4 n'y a pas été redéployé.

## 5.8. Portée des conclusions

Les sources permettent de conclure que ResNet18 obtient les meilleurs scores globaux des deux classifieurs sur le test PVF-10 groupé local, que les deux détecteurs sont fonctionnels sur les cas réels exercés et que le détecteur Defect reste sensiblement plus limité que le détecteur Panel sur leurs métriques respectives.

Elles ne démontrent ni généralisation multi-sites indépendante, ni absence exhaustive de fuite, ni robustesse radiométrique universelle, ni supériorité statistique multi-graines, ni qualité garantie en exploitation. Le découpage groupé, les faibles supports, les versions historiques incomplètes et les exports numériques manquants délimitent les conclusions et accompagnent toute présentation des scores.
