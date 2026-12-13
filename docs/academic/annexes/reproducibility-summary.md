# Annexe de traçabilité et de reproductibilité

Cette annexe présente les valeurs utiles à la lecture. Les manifestes JSON associés conservent les empreintes complètes, paramètres et sources. Aucun binaire de modèle, base ou corpus n’est incorporé.

## A. Version et preuves de livraison

| Élément | Référence |
|---|---|
| Branche publiée | `codex/phase4-publication-ci` |
| Commit | `ae52ff9b5f16ef02943d22b8ddea8b0586954aad` |
| Arbre | `2ba21ed633fbff6eeaddb39913815d1237163658` |
| CI | [Run 45162795286](https://github.com/mariem-abida/SolarVision-AI/actions/runs/45162795286), tentative 1, quatre jobs SUCCESS |
| Kubernetes | Images postfix-20261121 validées en phase 3 ; code Pillow publié non redéployé |
| Phase 5 | Sources et PDF locaux non committés, sans nouvelle CI de ces documents |

## B. Environnement de contrôle et environnement historique

| Composant CI | Version enregistrée |
|---|---|
| Runner | ubuntu-24.04 |
| Python | 3.11.18 |
| Node | 22.23.5 |
| Bun | 1.4.4 |
| torch | 2.15.0+cpu |
| torchvision | 0.29.2+cpu |
| ultralytics | 8.4.216 |
| timm | 1.0.31 |
| pillow | 13.0.0 |
| fastapi | 0.165.0 |

Les 66 contraintes CPU et les outils de test sont détaillés dans le manifeste. Ce profil n’est ni la venv CUDA de travail ni une reconstitution intégrale de l’environnement d’entraînement historique. Les versions exactes de tous les logiciels et poids préentraînés lors des anciens runs ne sont pas entièrement établies.

## C. Checkpoints identifiés, non redistribués

| Modèle | Taille (octets) | Époque démontrée | SHA256 |
|---|---:|---|---|
| resnet18 | 44807819 | 11 | `60589bcc89401e497b1edfff02a85225a30ac969e3b285c0a1e4b3398fcd03cd` |
| vit_tiny | 22165315 | 9 | `ec4686efa0c3f5399923b0952c1b9377b3a597976a1f90dfeffc69451b01a80a` |
| yolo11n_panel | 5461530 | Non établie | `6271a06dc9bea634a9f0d2b66cc9e089206a5bb51047032f0ad6a28a58e92ea1` |
| yolo11n_defect | 5472218 | Non établie | `f9cbac6b64c1aa19636eafe60126f7867ce4391f9a5d61c48eb81066d13a81c0` |

Les époques 11/9 sont reprises des évaluations historiques des classifieurs. Le maximum d’une colonne de validation n’identifie pas à lui seul l’époque du fichier YOLO best.pt. Les quatre fichiers de poids restent privés.

## D. Descripteurs de datasets

| Dataset | Descripteur | Fichiers suivis | Taille suivie (octets) | MD5 de manifeste |
|---|---|---:|---:|---|
| defect_detection | `data/raw/defect_detection.dvc` | 45688 | 1430688115 | `44b5d733bfda5f8ca78d212dabacbd14.dir` |
| external_validation | `data/raw/external_validation.dvc` | 3675 | 3097999 | `963e4f3d51205c0e7d619005f8d5b54e.dir` |
| infrared_solar_modules | `data/raw/infrared_solar_modules.dvc` | 3 | 15499846 | `0f3e45daedb67adb15943d127335f68a.dir` |
| panel_detection | `data/raw/panel_detection.dvc` | 704 | 16262925 | `012e268f0e04807d9d4db7e684491046.dir` |
| pvf10 | `data/raw/pvf10.dvc` | 254 | 172723442 | `3a14ee0920d7f86565deb0178cf5023e.dir` |
| rgb_thermal | `data/raw/rgb_thermal.dvc` | 3 | 4253227949 | `c189eb97f942f911b06d0bbc97a75bcd.dir` |
| thermal_json_samples | `data/raw/thermal_json_samples.dvc` | 40 | 44297448 | `d18d0a365efdc8a37c61caeba6fd95b3.dir` |

Le nombre de fichiers suivi par DVC peut inclure annotations, archives et métadonnées ; il n’est pas un nombre d’images automatiquement converti. Les sept corpus ne participent pas tous aux quatre expériences. Les descripteurs ne prouvent ni disponibilité ni synchronisation d’un remote.

## E. Split groupé PVF-10

| Partition | Images | Groupes |
|---|---:|---:|
| train | 4485 | 988 |
| val | 533 | 124 |
| test | 559 | 124 |

Total local : 5 577 images et 1 236 groupes. Les groupes du protocole local ne sont pas automatiquement les huit centrales de la publication. Le corpus source publié annonce 5 579 images ; la cause de l’écart de deux images n’est pas démontrée par ces métadonnées.

## F. Évaluations et historiques conservés

| Modèle | Indicateurs du test existant |
|---|---|
| YOLO Panel | mAP50 99,47 % ; mAP50:95 87,75 % |
| YOLO Defect | mAP50 58,75 % ; mAP50:95 36,99 % |
| ResNet18 | Accuracy 90,70 % ; F1 macro 85,02 % ; 559 images |
| ViT-Tiny | Accuracy 86,76 % ; F1 macro 80,71 % ; 559 images |

| CSV historique | Lignes numériques | Dernière époque enregistrée |
|---|---:|---:|
| `runs/detect/runs/solarvision/panel_detection_full/results.csv` | 50 | 50 |
| `runs/detect/runs/solarvision/panel_detection_pilot/results.csv` | 3 | 3 |
| `runs/solarvision/defect_detection_full-2/results.csv` | 50 | 50 |
| `runs/solarvision/defect_detection_full/results.csv` | 3 | 3 |
| `runs/solarvision/defect_detection_pilot/results.csv` | 3 | 3 |

Les cinq CSV décrivent des apprentissages/validations historiques. Leurs métriques de validation ne remplacent pas celles des JSON de test. Le registre local conserve quatre versions enregistrées ; le statut du registre ne prouve pas un modèle chargé dans un pod.

## G. Octets locaux et octets Git

Les empreintes des manifestes d’extraction portent sur les octets locaux. Git peut normaliser le code de CRLF vers LF. Le fichier [git-blob-provenance.json](git-blob-provenance.json) fournit les deux identités, leurs tailles et la comparaison normalisée pour les configurations et évaluations publiques. Les valeurs scientifiques et les sources protégées n’ont pas été réécrites pour fabriquer une correspondance.

| Fichier | Octets locaux = blob publié | Égalité après normalisation CRLF/LF |
|---|---|---|
| `Dockerfile` | Non | Oui |
| `frontend/Dockerfile` | Oui | Oui |

## H. Portée de la reproduction

Les contrôles depuis un clone propre n’exigent pas de dataset ou checkpoint privé. L’inférence réelle exige des poids autorisés déjà disponibles, des entrées compatibles et un stockage d’historique isolé. Aucune commande d’apprentissage, de transfert DVC ou de mutation Kubernetes n’a été exécutée pour construire ce dossier.

Les preuves brutes d’audit restent privées. Les journaux CI publics sont identifiés par leurs liens, tailles et empreintes dans le manifeste ; ils ne sont pas recopiés avec d’éventuelles informations de diagnostic dans le paquet de remise.
