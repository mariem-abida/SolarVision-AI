# 1. Problématique, objectifs et contributions

## 1.1 Contexte et besoin d'ingénierie

Une inspection d'installation photovoltaïque ne se résume pas à produire une classe ou une boîte englobante. Il faut relier une image à une tâche correctement définie, à un modèle identifié, à son domaine d'entrée, à un résultat interprétable et à une trace conservée. Le projet SolarVision AI réunit ces éléments dans un démonstrateur d'ingénierie Deep Learning et MLOps : détection de panneaux, détection binaire de régions de défaut et classification de crops thermiques PVF-10.

Le système assiste l'examen d'images. Les données disponibles ne permettent pas d'affirmer qu'il certifie l'état électrique d'un module, mesure sa température physique, chiffre une perte de production ou remplace une expertise terrain. Aucun gain financier, taux de disponibilité industriel ou diagnostic confirmé sur un nouveau site n'a été mesuré dans le dépôt.

## 1.2 Problématique

**Comment intégrer des modèles spécialisés d'inspection photovoltaïque dans une application traçable et reproductible, tout en préservant les données, en exposant honnêtement les limites scientifiques et en validant la livraison logicielle ?**

Cette question comporte trois niveaux complémentaires : la pertinence des résultats sur les jeux de test existants ; la cohérence fonctionnelle des interfaces et de la persistance ; la traçabilité des artefacts et de la validation du code publié.

## 1.3 Objectif général

Concevoir et documenter une plateforme permettant de sélectionner une tâche, transmettre une image compatible à un modèle réel, consulter/exporter son résultat et son historique, puis rapprocher ce fonctionnement des versions de données, des évaluations enregistrées et des contrôles de livraison.

## 1.4 Objectifs spécifiques et critères observables

| Objectif | Réalisation et preuve disponible | Limite à conserver |
|---|---|---|
| Localiser des panneaux | Endpoint YOLO11n Panel ; boîtes, classes et confiances ; évaluation historique | Les performances enregistrées ne garantissent pas un nouveau domaine d'acquisition |
| Localiser des zones défectueuses | Endpoint YOLO11n Defect, une seule classe `defect` ; mAP et sorties réelles | Pas de diagnostic à dix catégories par ce détecteur ; performances plus faibles à discuter |
| Classer des crops thermiques | ResNet18 sur PVF-10 groupé, dix classes ; probabilités et confirmation thermique | Une photographie visible n'est pas une entrée thermique équivalente |
| Comparer CNN et Transformer | ResNet18 et ViT-Tiny évalués sur 559 images du même test groupé | Un protocole et deux checkpoints n'établissent pas une supériorité générale d'une famille |
| Rendre l'application exploitable | Huit pages, deux thèmes, exports JSON/PNG, historique SQLite, monitoring | Pas de certification universelle d'accessibilité ou de robustesse en production |
| Préserver l'historique | Isolation par URL API, import explicite, conservation des anciens JSON/aperçus | L'URL reste l'identité de partition ; les alias d'un serveur sont distincts |
| Tracer les artefacts | Descripteurs DVC, registre MLflow local, CSV et snapshot public avec provenance | Configuration de remote et version de registre ne prouvent pas un service distant accessible |
| Valider le code livré | CI GitHub réelle : qualité, 170 tests API, 124 frontend, deux builds et smokes | Poids absents du runner ; les inférences réelles sont une autre campagne |

## 1.5 Contribution du projet

La contribution est une intégration vérifiée d'éléments de Deep Learning, d'application web et de MLOps. Elle inclut la correction de dix anomalies fonctionnelles, la reproduction isolée d'un mélange d'historiques, la distinction liveness/readiness, la conservation de la haute résolution et la validation d'une chaîne de CI sur un SHA précis. Elle n'est pas présentée comme une nouvelle architecture de réseau ou un nouveau record scientifique.

Les trois endpoints sont indépendants : l'interface choisit un modèle. Le produit ne réalise pas automatiquement une cascade « détecter un panneau, extraire un crop, détecter un défaut puis classifier ». Toute cascade future constitue une évolution à concevoir et à mesurer séparément.

## 1.6 Périmètre de cette finalisation

La phase 5 produit une documentation et des figures à partir des sources existantes. Aucun entraînement, nouveau benchmark, transfert DVC, effacement d'historique ou changement Kubernetes n'est exécuté. Les informations universitaires manquantes sont conservées comme « À compléter » et les décisions de publication restent soumises à l'autorisation du propriétaire.
