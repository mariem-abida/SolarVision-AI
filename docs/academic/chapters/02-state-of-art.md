# 2. État de l'art et positionnement

## 2.1 Délimitation de la revue

Cette revue ciblée explique les choix d'architecture du projet. Elle s'appuie sur des publications fondatrices et des documentations primaires vérifiées ; elle ne prétend pas être une revue systématique exhaustive de toute l'inspection photovoltaïque. Les résultats externes ne sont pas transférés aux jeux de test SolarVision AI.

## 2.2 Détection d'objets et YOLO11

Une détection associe une catégorie et un score à une localisation. La famille YOLO traite cette tâche dans un réseau spécialisé. La documentation officielle de YOLO11 décrit une organisation en extraction de caractéristiques, fusion multiéchelle et tête de détection. SolarVision AI utilise la variante `n` pour deux checkpoints spécialisés ; leurs paramètres et performances doivent être attribués aux expériences locales, pas aux tableaux COCO de l'éditeur. [Ultralytics, YOLO11](https://docs.ultralytics.com/models/yolo11/).

Le projet distingue la présence d'un panneau et une région portant l'étiquette binaire `defect`. Ces deux cibles ne sont pas interchangeables : leurs annotations, jeux d'apprentissage et difficultés diffèrent. La mAP seule ne permet ni d'identifier une cause électrique ni de mesurer une température.

## 2.3 Classification et apprentissage résiduel

Les réseaux résiduels introduisent des connexions de raccourci pour faciliter l'optimisation de réseaux profonds. ResNet18 fournit ici une base convolutionnelle pour la classification des crops thermiques. La contribution fondatrice explique le principe ; la performance de SolarVision AI provient exclusivement de son rapport de test local. [He et al., 2015/2016](https://arxiv.org/abs/1512.03385).

Le chargement en inférence reconstruit le réseau sans téléchargement de poids préentraînés puis applique le checkpoint local. Cela ne signifie pas que l'expérience historique a été entraînée de zéro : le script d'apprentissage et le chargement de service sont deux étapes différentes, détaillées dans le chapitre des modèles.

## 2.4 Vision Transformers et variante Tiny

ViT représente une image par une séquence de patches traitée par un Transformer. Ce principe permet une comparaison avec les biais de représentation d'un CNN. Le checkpoint du projet est `vit_tiny_patch16_224` dans timm ; il sert de comparateur expérimental et n'est pas exposé par un endpoint du produit. [Dosovitskiy et al., 2020/2021](https://arxiv.org/abs/2010.11929).

Le travail DeiT étudie l'efficacité de l'entraînement des Transformers et la distillation. Il apporte un contexte bibliographique ; aucune distillation, aucun teacher-student et aucun gain externe ne sont revendiqués pour le script SolarVision AI. [Touvron et al., 2020/2021](https://arxiv.org/abs/2012.12877).

## 2.5 Imagerie thermique photovoltaïque

PVF-10 est présenté par ses auteurs comme un jeu d'images infrarouges thermiques pour une classification fine de défauts photovoltaïques. La publication et le corpus réellement préparé localement doivent être identifiés séparément, notamment lorsque leurs comptages diffèrent. [Wang et al., 2024, DOI 10.1016/j.apenergy.2024.124187](https://doi.org/10.1016/j.apenergy.2024.124187).

Dans SolarVision AI, la classification est limitée au domaine thermique compatible avec ce protocole. L'application ne convertit pas une image RGB visible en mesure infrarouge et ne déduit pas de température radiométrique de ses trois canaux normalisés. Le protocole groupé réduit certains recouvrements entre crops partageant un identifiant de source, sans constituer une preuve universelle de séparation par centrale ou session d'acquisition.

## 2.6 MLOps, dette technique et traçabilité

Les dépendances aux données, configurations et consommateurs d'un modèle créent des risques dépassant le code d'apprentissage. Cette perspective motive l'identification des versions, des contrats et des limites d'exploitation. [Sculley et al., 2015](https://papers.nips.cc/paper_files/paper/2015/file/86df7dcfd896fcaf2674f757a2463eba-Paper.pdf).

DVC associe à Git des métadonnées permettant de versionner des artefacts volumineux. MLflow fournit le suivi et le registre de modèles. Dans ce dépôt, ces rôles sont documentés à partir des descripteurs et du registre local ; leur présence ne prouve pas une synchronisation cloud ni une connexion HTTP distante. [DVC, guide utilisateur](https://doc.dvc.org/user-guide), [MLflow, registre](https://www.mlflow.org/docs/latest/registry/).

## 2.7 Synthèse du positionnement

Le choix de quatre modèles permet une comparaison de tâches et de représentations, avec trois modèles réellement servis. L'originalité d'ingénierie réside dans une application traçable, ses garde-fous d'entrée, sa persistance et ses validations séparées. Les améliorations de YOLO Defect devront être évaluées dans un protocole futur explicite ; cette finalisation ne les simule pas.

Les références bibliographiques complètes figurent dans [l'annexe](../annexes/references.md). Les pages de documentation sont des références consultées le 23 novembre 2026 ; les versions exécutées sont identifiées indépendamment dans le manifeste de reproductibilité.
