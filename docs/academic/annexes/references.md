# Références et bibliographie de travail

Les références primaires ci-dessous ont été vérifiées pendant la préparation documentaire du 23 novembre 2026. Les articles expliquent des méthodes ou des corpus ; ils ne fournissent pas les résultats SolarVision AI. Les scores locaux sont sourcés séparément dans les quatre JSON d'évaluation et les annexes de provenance. Les pages de documentation sont évolutives ; leurs versions courantes ne remplacent pas les versions historiques exécutées.

| Clé | Référence | Source primaire et usage |
|---|---|---|
| R1 | He, K., Zhang, X., Ren, S., Sun, J. (2016). *Deep Residual Learning for Image Recognition*. CVPR, 770–778. | [CVF](https://openaccess.thecvf.com/content_cvpr_2016/html/He_Deep_Residual_Learning_CVPR_2016_paper.html), [arXiv 1512.03385](https://arxiv.org/abs/1512.03385). Principe résiduel, sans reprendre les performances ImageNet comme résultats du projet |
| R2 | Dosovitskiy, A., et al. (2021). *An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale*. ICLR. | [arXiv 2010.11929](https://arxiv.org/abs/2010.11929). Principe ViT, distinct du checkpoint Tiny et de son protocole local |
| R3 | Touvron, H., et al. (2021). *Training data-efficient image transformers & distillation through attention*. ICML, PMLR 139. | [Publication PMLR](https://proceedings.mlr.press/v139/touvron21a.html), [arXiv 2012.12877](https://arxiv.org/abs/2012.12877). Contexte de l'efficacité des Transformers ; aucune distillation locale revendiquée |
| R4 | Wang, B., et al. (2024). *PVF-10: A high-resolution unmanned aerial vehicle thermal infrared image dataset for fine-grained photovoltaic fault classification*. Applied Energy 376, 124187. | [DOI 10.1016/j.apenergy.2024.124187](https://doi.org/10.1016/j.apenergy.2024.124187), [dépôt auteur](https://github.com/wangbobby1026/PVF-Dataset). Publication 5 579 images/8 centrales, corpus local 5 577 : écart et protocole local à expliciter |
| R5 | Jocher, G., Qiu, J. (2024). *Ultralytics YOLO11*. Logiciel et documentation. | [Documentation officielle](https://docs.ultralytics.com/models/yolo11/). Référence logicielle, pas article scientifique YOLO11 inventé ; version du modèle et version du package à distinguer |
| R6 | Loshchilov, I., Hutter, F. (2019). *Decoupled Weight Decay Regularization*. ICLR. | [arXiv 1711.05101](https://arxiv.org/abs/1711.05101). Définition AdamW, sans attribution causale d'un gain local |
| R7 | Lin, T.-Y., et al. (2014). *Microsoft COCO: Common Objects in Context*. | [arXiv 1405.0312](https://arxiv.org/abs/1405.0312). Contexte d'évaluation de détection ; aucun dataset COCO local affirmé |
| R8 | Dollár, P., Lin, T.-Y. (2015). *COCOeval*. Code de référence. | [cocoeval.py](https://github.com/cocodataset/cocoapi/blob/master/PythonAPI/pycocotools/cocoeval.py). Seuils IoU de référence ; ne certifie pas tous les paramètres historiques Ultralytics |
| R9 | Sculley, D., et al. (2015). *Hidden Technical Debt in Machine Learning Systems*. Advances in Neural Information Processing Systems 28. | [Article primaire](https://papers.nips.cc/paper_files/paper/2015/file/86df7dcfd896fcaf2674f757a2463eba-Paper.pdf). Risques de dépendance/configuration et maintenance |
| R10 | scikit-learn, *GroupShuffleSplit*. Documentation, consultée le 23 novembre 2026. | [Documentation primaire](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupShuffleSplit.html). Partition de groupes, pas stratification automatique ni garantie par centrale |
| R11 | DVC Project, *User Guide*. Documentation, consultée le 23 novembre 2026. | [Guide officiel](https://doc.dvc.org/user-guide). Versionnement par métadonnées ; aucun transfert distant exécuté ici |
| R12 | MLflow Project, *Model Registry*. Documentation, consultée le 23 novembre 2026. | [Registre officiel](https://www.mlflow.org/docs/latest/registry/). Registre et lignage ; état enregistré distinct d'un modèle réellement chargé |

La [bibliographie BibTeX](bibliography.bib) fournit les entrées modifiables. Le style imposé par l'établissement reste à compléter. Les versions de logiciels réellement observées figurent dans le manifeste de reproductibilité.

## Références internes et preuves du projet

- [Code de référence ae52ff9](https://github.com/mariem-abida/SolarVision-AI/commit/ae52ff9b5f16ef02943d22b8ddea8b0586954aad).
- [CI GitHub 45162795286](https://github.com/mariem-abida/SolarVision-AI/actions/runs/45162795286), quatre jobs réellement réussis, 170 tests API et 124 frontend.
- [Évaluation Panel](../../../reports/detection/panel/test_metrics.json), [Defect](../../../reports/detection/defect/test_metrics.json), [ResNet18](../../../reports/classification/resnet18/test_metrics.json), [ViT-Tiny](../../../reports/classification/vit_tiny/test_metrics.json).
- [Synthèse Kubernetes publique](../../validation/kubernetes-validation.md), datée et distincte de la CI du dernier code.
- [Annexe scientifique](scientific-evidence.json) et [manifeste de reproductibilité](reproducibility-manifest.json) : valeurs et empreintes des sources, sans données ou poids privés.

Le dépôt auteur PVF-10 comporte des conditions de recherche non commerciale ; la licence applicable à la copie locale et l'autorisation de redistribution doivent être confirmées. Aucun transfert de droits sur les sept corpus ou les poids n'est déduit de leur disponibilité locale. La phase 5 ne choisit pas une licence de code à la place du propriétaire et ne publie aucun de ces artefacts.
