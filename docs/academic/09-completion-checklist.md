# Finalisation universitaire, soutenance et diffusion

## Informations universitaires à compléter

Le titre officiel est **SolarVision AI — Inspection intelligente des panneaux photovoltaïques par Deep Learning et MLOps**. Les champs suivants restent ouverts conformément aux informations fournies :

| Élément | État | Action avant remise |
|---|---|---|
| Établissement et département | À compléter | Fournir le nom officiel et le modèle de page de garde |
| Diplôme | Cycle ingénieur en informatique (à confirmer) | Confirmer l'intitulé administratif exact |
| Auteur ou auteurs | À compléter | Renseigner les noms et l'ordre retenu |
| Encadrant académique | À compléter | Nom, titre et rattachement, selon le gabarit |
| Encadrant professionnel / organisme | À compléter si applicable | Préciser si le projet relève d'un organisme d'accueil |
| Année universitaire | 2026–2027 (à confirmer) | Confirmer la période et la date de remise |
| Durée de soutenance | À compléter | Adapter le plan, sans durée imposée inventée |
| Normes bibliographiques / langue | À compléter | Choisir le style institutionnel et vérifier la bibliographie |
| Grille d'évaluation et format de remise | À compléter | Confirmer longueur, annexes, formulaires et formats exigés |

## Documents prêts et travail restant

Les chapitres rédigés, figures et annexes constituent une base documentaire. Ils doivent être relus par les auteurs et l'encadrant avant d'être présentés comme un mémoire final approuvé. Le dossier ne contient ni attestation universitaire, ni signature, ni avis de jury inventés.

| Livrable | État préparé en phase 5 | À compléter par le projet / l'établissement |
|---|---|---|
| Texte scientifique et technique | Problématique, état de l'art ciblé, protocole, datasets, modèles, architecture, validation | Adapter au gabarit ; rédiger résumé institutionnel, remerciements et éléments personnels réels |
| Résultats | Quatre évaluations exactes, courbes historiques et analyse des limites | Validation de l'interprétation ; aucune nouvelle mesure nécessaire pour documenter l'existant |
| Bibliographie | Références primaires et BibTeX fournis | Style, citations et complétude des informations d'acquisition des sept corpus |
| Figures | Six schémas d'architecture, quatre figures scientifiques, sources modifiables | Ajuster numérotation et légendes au mémoire final |
| Annexes | Versions, splits, checkpoints/empreintes, commandes et CI | Confirmer les paramètres historiques restés inconnus si des archives indépendantes existent |
| Soutenance | Scénario des huit pages et plan de présentation | Préparer le diaporama au format demandé et répéter avec la durée officielle |
| Démonstration | Modes consultation et environnement isolé explicités | Choisir le mode ; obtenir l'accord avant toute opération créant de nouvelles inspections |
| Livraison professionnelle | Dossier sources, PDF et inventaire de fichiers | Choisir licence, destinataires et modalités de diffusion ; revue finale avant publication |

## Décisions de diffusion et de livraison

La phase 5 reste locale. Le commit de référence et sa CI sont publiés sur une branche dédiée ; `main` est inchangé. Une publication des nouveaux documents, une PR, une fusion, une release ou une modification Kubernetes exigent une nouvelle instruction explicite.

La licence du code et les conditions de redistribution des datasets/poids ne sont pas décidées automatiquement. Les corpus et artefacts privés restent hors du dossier. Les anciennes mosaïques déjà présentes dans l'historique Git restent un point de diffusion à examiner ; aucune réécriture d'historique n'est effectuée pour les masquer.

Le démonstrateur Kubernetes conserve les images de phase 3. Si une soutenance doit montrer le correctif Pillow du code publié dans ce cluster, une livraison puis une revalidation ciblée doivent être autorisées séparément. Une démonstration de consultation des résultats existants ne prouve pas que ce correctif est déjà déployé.

## Extensions facultatives et limites à déclarer

La connectivité MLflow HTTP/DVC distante, la validation terrain, une parité exhaustive CPU/CUDA/ONNX, la résistance aux pannes et la conformité d'accessibilité complète ne sont pas démontrées par la CI. Elles doivent être décrites honnêtement ; les mettre en œuvre toutes n'est pas une exigence universitaire supposée ni un prérequis ajouté à cette finalisation documentaire.

Aucun réentraînement n'est requis pour terminer les textes, figures et annexes fondés sur les preuves existantes. Une recherche scientifique nouvelle devrait définir son hypothèse, ses données, son budget et son protocole avant toute expérience future.
