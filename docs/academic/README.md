# SolarVision AI — Dossier académique et professionnel

**Inspection intelligente des panneaux photovoltaïques par Deep Learning et MLOps**

Édition documentaire : 23 novembre 2026. Ce dossier est une base rédigée pour le mémoire et la soutenance. Les documents de phase 5 sont des modifications locales : ils ne sont pas inclus dans le commit publié ci-dessous et n'ont pas été poussés.

| Information universitaire | Valeur |
|---|---|
| Établissement | À compléter |
| Diplôme | Cycle ingénieur en informatique (à confirmer) |
| Auteurs | À compléter |
| Encadrant académique | À compléter |
| Année universitaire | 2026–2027 (à confirmer) |
| Durée de soutenance | À compléter |
| Encadrement professionnel / organisme d'accueil | À compléter si applicable |
| Gabarit et règles bibliographiques | À compléter |

## Version de référence

| Élément | Référence et portée |
|---|---|
| Code publié | [`ae52ff9b5f16ef02943d22b8ddea8b0586954aad`](https://github.com/mariem-abida/SolarVision-AI/commit/ae52ff9b5f16ef02943d22b8ddea8b0586954aad), branche `codex/phase4-publication-ci` |
| Arbre Git | `2ba21ed633fbff6eeaddb39913815d1237163658` |
| CI vérifiée | [Run 45162795286](https://github.com/mariem-abida/SolarVision-AI/actions/runs/45162795286), tentative 1, quatre jobs SUCCESS ; 170 tests backend, 124 frontend, builds et smokes Docker |
| Kubernetes validé | Images `solarvision-api:postfix-20261121` et `solarvision-frontend:postfix-20261121`, cluster `kind-solarvision`, namespace `solarvision` |
| Dernier correctif Pillow dans Kubernetes | Non redéployé ; la validation du code publié et celle des images de phase 3 sont distinctes |
| Modèles opérationnels | YOLO11n Panel, YOLO11n Defect, ResNet18 thermique |
| Comparaison scientifique | ViT-Tiny ; pas de quatrième endpoint d'inférence |

Les quatre jobs CI valident les contrats avec des doubles et des images sans poids privés. Les vraies inférences et la conservation SQLite ont été vérifiées séparément en phase 3. Un succès de CI ne mesure pas une nouvelle accuracy et ne déploie pas l'application.

## Parcours de lecture et de rédaction

1. [Problématique, objectifs et contributions](chapters/01-problem-objectives.md).
2. [État de l'art et positionnement](chapters/02-state-of-art.md).
3. [Méthodologie et niveaux de preuve](chapters/03-study-protocol.md).
4. [Datasets et prétraitements](chapters/04-datasets-preprocessing.md).
5. [Modèles, expériences et résultats](chapters/05-models-experiments-results.md).
6. [Architecture logicielle et MLOps](chapters/06-software-mlops-architecture.md).
7. [Validation et reproductibilité](chapters/07-validation-reproducibility.md).
8. [Démonstration et préparation de soutenance](08-demo-defense.md).
9. [Diagrammes et figures](figures/README.md).
10. [Sources bibliographiques vérifiées](annexes/references.md), [BibTeX](annexes/bibliography.bib).
11. [Annexe de commandes](annexes/commands.md), [manifeste scientifique](annexes/scientific-evidence.json), [manifeste de reproductibilité](annexes/reproducibility-manifest.json).
12. [Plan de rédaction et informations à compléter](09-completion-checklist.md).

## Livraison

Les sources Markdown et les diagrammes modifiables constituent la version éditable. Les figures SVG servent à la publication et les PNG à l'insertion dans les documents. Le [dossier PDF](../../output/pdf/solarvision-ai-dossier-academique.pdf) fournit une compilation lisible ; son index de livraison indique les fichiers et leurs empreintes. Les chemins de ce dossier source sont relatifs au dépôt et conservent l'accès aux artefacts numériques publics existants.

Le dossier ne contient ni image de dataset, ni inspection utilisateur, ni base SQLite, ni checkpoint, ni secret OAuth. Les empreintes de modèles et descripteurs identifient les artefacts locaux autorisés sans les redistribuer. Les preuves brutes privées d'audit ne sont pas copiées dans le paquet académique.

## Convention de preuve

- **Mesuré / enregistré** : valeur issue d'un artefact existant identifié et haché.
- **Vérifié fonctionnellement** : contrôle d'un parcours, contrat ou déploiement daté ; ce n'est pas une mesure de qualité scientifique.
- **Interprétation / hypothèse** : explication discutée, dont la causalité n'a pas été démontrée par une expérience supplémentaire.
- **À compléter / non vérifié** : information absente ou accès externe non exercé ; elle ne devient pas un résultat positif.

La licence de diffusion du code et les conditions de partage des données/poids restent à confirmer par leurs ayants droit. Les captures publiques déjà revues montrent uniquement des métadonnées.
