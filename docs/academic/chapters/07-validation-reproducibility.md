# 7. Validation et reproductibilité

## 7.1. Une validation à plusieurs niveaux

La validation distingue qualité des modèles, cohérence fonctionnelle, intégration du runtime et reproductibilité du logiciel. Ces niveaux répondent à des questions différentes. Des tests unitaires réussis ne mesurent pas l'accuracy ; une prédiction réelle correcte ne constitue pas un benchmark ; un build CI réussi ne prouve pas qu'une nouvelle image a été déployée.

Les quatre rapports ont été relus intégralement pour établir la chronologie suivante :

| Campagne | Résultat établi | Périmètre de la conclusion |
|---|---|---|
| Phase 1, 20–21 novembre | 266 contrôles : 195 PASS, 21 FAIL, 36 PARTIAL, 2 BLOCKED, 12 NOT TESTED ; dix anomalies identifiées | NOT READY historique pour le périmètre livré alors ; modèles et persistance déjà fonctionnels sur les cas exercés |
| Phase 2, 21 novembre | Dix anomalies corrigées ; 99 tests backend, 108 frontend ; 24 exécutions finales E2E sur deux environnements isolés | Candidats validés, sans livraison au cluster à cette étape |
| Phase 3, 21 novembre | Déploiement autorisé, 13/13 E2E, 48 combinaisons responsive et 16/16 vérifications physiques d'exports | READY pour le démonstrateur Kind effectivement testé |
| Phase 4, 23 novembre | Commit `ae52ff9`, quatre jobs GitHub SUCCESS : 170 tests API, 124 frontend, qualité, builds et smokes Docker | CI/CD VALIDATED pour cette exécution, sans PR ni nouveau déploiement Kubernetes |

Les 266 lignes ne sont pas 266 fonctions indépendantes : une même fonction peut être vérifiée dans l'interface et l'API. La phase 2 renouvelle les preuves au lieu d'hériter automatiquement des anciens PASS : sa matrice contient 188 PASS, 0 FAIL, 50 PARTIAL et 28 NOT TESTED. Les contrôles des phases suivantes ne rendent pas artificiellement cette matrice universellement PASS.

## 7.2. Résultats scientifiques réutilisés

Les résultats sont ceux des JSON de test déjà présents. Ils n'ont pas été recalculés pour le mémoire.

| Modèle | Accuracy | F1 macro | mAP50 | mAP50:95 |
|---|---:|---:|---:|---:|
| ResNet18 | 90,70 % | 85,02 % | — | — |
| ViT-Tiny | 86,76 % | 80,71 % | — | — |
| YOLO11n Panel | — | — | 99,47 % | 87,75 % |
| YOLO11n Defect | — | — | 58,75 % | 36,99 % |

Les deux classifieurs sont évalués sur 559 images. Le résumé PVF-10 groupé indique 4 485 images et 988 groupes en entraînement, 533/124 en validation et 559/124 en test, avec dix classes. Ces ensembles préparés sont distincts du pointeur raw PVF-10 de 254 fichiers, qui inclut surtout archive/code. Les valeurs exactes, comptes par classe, sources et empreintes figurent dans le [manifeste](../annexes/reproducibility-manifest.json).

La différence entre les deux détecteurs est substantielle : les bonnes performances du détecteur de panneaux ne s'étendent pas automatiquement à la détection des défauts. Aucun F1 de détection absent, intervalle de confiance ou score de terrain non mesuré n'est ajouté. Le domaine thermique et le déséquilibre des classes limitent également la généralisation des résultats de classification.

Les essais réels de phase 3 donnent, sur les fichiers choisis, 14 panneaux, un défaut et la classe thermique attendue 0, avec 97,78 % de confiance. Ils prouvent le fonctionnement des endpoints et la cohérence des sorties/exportations. Ils ne constituent pas une nouvelle accuracy ni une estimation statistique de la qualité sur un site inédit. Les latences enregistrées sont des observations de ces exécutions, pas un benchmark de débit.

## 7.3. Traçabilité des artefacts et des données

Les quatre checkpoints sont identifiés par chemin logique, taille et SHA256, à partir des preuves de préservation existantes et d'une vérification binaire des empreintes en lecture seule. Les empreintes du 23 novembre concordent avec les références protégées. Aucun poids n'est chargé pour calculer une prédiction ni désérialisé pendant la rédaction de phase 5. Les JSON d'évaluation conservent les valeurs `checkpoint_epoch=11` pour ResNet18 et `9` pour ViT-Tiny. L'époque interne des deux `best.pt` YOLO n'est pas établie par ces preuves ; elle reste `null` dans le manifeste. Un maximum de courbe CSV ne peut pas lui être substitué.

Les sept descripteurs DVC fournissent un MD5 de manifeste de répertoire, une taille et un nombre de fichiers. Les comptes, tailles et manifests cache avaient été recoupés en lecture seule en phase 1 ; tous les fichiers individuels n'ont pas été rehashés. Un descripteur ne transporte pas le dataset, ne documente pas à lui seul ses droits d'utilisation et ne prouve pas la disponibilité d'un stockage distant. La phase 5 reprend uniquement ces métadonnées, sans accès DVC distant.

Le registre enregistré contient quatre modèles en version 1 READY, trois expériences et six runs pertinents. Ces nombres décrivent un état de métadonnées locales repris dans le snapshot public. Ils ne prouvent ni une connexion à un serveur de tracking MLflow HTTP, ni que les quatre modèles sont chargés pour l'inférence. Les cinq CSV YOLO conservent 50, 3, 50, 3 et 3 époques selon leur source ; leurs dernières lignes sont des métriques historiques d'entraînement/validation, distinctes des résultats de test.

La préservation de l'historique a également été contrôlée. En phase 3, les 17 anciennes inspections et leurs aperçus restent identiques octet pour octet ; quatre prédictions autorisées font passer l'historique à 21 lignes. Les sauvegardes et comparaisons sont des preuves privées référencées, sans être reproduites dans le dossier académique public.

## 7.4. Non-régression et intégration réelle

Les tests API isolés utilisent des modèles simulés et des SQLite temporaires. Ils vérifient formats, contrats, readiness, persistance et cas d'erreur sans utiliser les poids privés. Les tests frontend vérifient composants, données et changements d'environnement ; les suites sur modèles réels sont séparées et soumises à une activation explicite.

La campagne de déploiement a complété ces tests par treize scénarios navigateur sur les images livrées : trois analyses réelles, Original/Annotated, export PNG/JSON, image 3 000 × 2 400, historique, configuration runtime et scénarios isolés d'erreur. Les comparaisons physiques contrôlent les identifiants et champs partagés entre téléchargements, API et SQLite. L'aperçu serveur réduit n'est plus confondu avec l'image originale haute résolution.

Les huit pages ont été examinées dans deux thèmes et trois largeurs, soit 48 combinaisons, avec noms de navigation et absence de débordement du document. Cette preuve ciblée ne vaut pas certification WCAG exhaustive. De même, les états chargé/partiel/absent de readiness ont été vérifiés dans un processus séparé sans retirer volontairement un modèle du pod de service ; le retrait effectif de trafic sous panne n'a pas été provoqué.

Les trois ONNX existants ont passé un checker et un smoke CPU sur des images réelles, avec sorties finies : `[1,5,8400]` pour les deux détecteurs et `[1,10]` pour ResNet18. Il n'existe pas de nouvelle mesure exhaustive de parité PyTorch/ONNX ou CPU/CUDA dans ces campagnes. Les variations observées entre matériels, dont 14 ou 15 détections de panneaux, sont conservées plutôt que forcées à une valeur identique.

## 7.5. La CI propre a révélé une dépendance implicite

La première publication de phase 4, `2ee0351`, a produit un échec réel : 151 tests API réussissaient, mais l'image invalide déclenchait un import `pi_heif` absent après remplacement global de `Image.open` par Ultralytics. L'installation automatique étant désactivée hors ligne, l'exception échappait au rejet HTTP 400 prévu. L'ancien résultat est conservé ; il n'est pas réétiqueté comme réussi.

Le correctif se limite au décodage des uploads par les codecs JPEG/PNG/TIFF acceptés, sans ajouter de dépendance HEIF ni masquer une erreur d'import étrangère. Dix-huit cas de régression couvrent les octets vides/tronqués, formats valides, BigTIFF, EXIF, thermique 8/16 bits, plafond de pixels et ordre d'import. La CI sur `ae52ff9` confirme **170 tests API réussis en 9,21 s**, sans skip, avec un avertissement attendu sur la fixture TIFF tronquée. Le frontend confirme **124 tests et 15 fichiers**, types/build réussis, zéro erreur ESLint et huit avertissements préexistants.

Le quatrième job GitHub construit réellement les images et exécute leurs smokes isolés. Sans poids, il vérifie health 200, ready 503, snapshot valide et les comptes 4/7/4/5 ; le frontend et sa configuration publique répondent 200. Le statut READY attendu avec de vrais modèles et le 503 attendu d'une image CI sans modèles sont donc deux critères compatibles, appliqués à des environnements différents.

## 7.6. Reproductibilité contrôlée et limites des environnements

Le point d'entrée reproductible est le commit `ae52ff9b5f16ef02943d22b8ddea8b0586954aad`. Le workflow fixe Python 3.11.18, Node 22.23.5 et Bun 1.4.4 ; il utilise un lockfile frontend, 66 contraintes de packages CPU et des actions épinglées par SHA. Le profil Torch 2.15.0+cpu / torchvision 0.29.2+cpu est vérifié explicitement. Les commandes de contrôle sans données sont fournies dans l'[annexe de commandes](../annexes/commands.md).

Cette reproductibilité logicielle ne reconstitue pas intégralement l'environnement d'entraînement historique. La station Windows observée pendant la documentation possède Python 3.11.9 et des distributions Torch 2.11.0+cu128 / torchvision 0.26.0+cu128 ; ses autres versions sont enregistrées séparément. Elle n'est ni le runner CI ni une preuve des versions utilisées lors des premiers entraînements. Le profil CPU ne doit pas être installé dans cette venv CUDA existante : les vérifications proposées utilisent une venv neuve ou un conteneur dédié.

La provenance du snapshot est vérifiée sur les octets. Les règles `.gitattributes` préservent les 17 sources publiques historiquement en CRLF qui entrent dans ses empreintes, tandis que le code utilise LF. Ce choix évite qu'un checkout Linux invalide une empreinte enregistrée sous Windows. Le payload scientifique reste `7388a3524fcb6edf4bb25b7526775cb8ffd00a424964731e9bdfca973258b2b3` ; l'enveloppe possède son propre digest et une date explicite.

L'intégrité et la fraîcheur sont deux dimensions distinctes. Un snapshot peut conserver des empreintes valides tout en devenant ancien ; le lecteur expose cet état. Il faut revoir les sources avant toute nouvelle génération, sans transformer leur absence en valeurs de démonstration. Les paquets OS provenant d'`apt`, les timestamps et les métadonnées de build empêchent de promettre une identité binaire universelle des images ; les IDs locaux et ceux du runner sont donc enregistrés séparément.

## 7.7. Portée du verdict

Le succès CI vérifie le code publié et les images éphémères de son runner. Le READY de phase 3 décrit un déploiement local daté. Le dernier correctif n'est pas livré dans ce cluster et aucun déploiement automatique n'est activé. Aucune opération Kubernetes, inférence, installation, synchronisation ou évaluation de modèle n'est exécutée pour produire les documents de phase 5.

Les limites restantes comprennent les intégrations distantes DVC/MLflow, la validation externe de terrain, la parité numérique exhaustive, la charge, les historiques très volumineux, la panne disque et l'accessibilité complète. Elles bornent les affirmations possibles ; elles ne sont pas remplacées par des résultats supposés. La contribution démontrée est un système d'inspection local traçable, dont les contrats et la livraison logicielle ont été éprouvés, et non une garantie universelle de performance ou de disponibilité.

### Sources du chapitre

- [Audit initial intégral](../../../reports/audits/2026-11-20-full-functional-audit.md), [candidats corrigés](../../../reports/audits/2026-11-21-postfix-functional-audit.md), [validation livrée](../../../reports/audits/2026-11-21-final-deployment-validation.md), [CI finale](../../../reports/audits/2026-11-23-pillow-publication-ci-validation.md).
- [Évaluation ResNet18](../../../reports/classification/resnet18/test_metrics.json), [ViT-Tiny](../../../reports/classification/vit_tiny/test_metrics.json), [Panel](../../../reports/detection/panel/test_metrics.json), [Defect](../../../reports/detection/defect/test_metrics.json) et [split groupé](../../../data/processed/pvf10_grouped/split_summary.json).
- [Run GitHub exact](https://github.com/mariem-abida/SolarVision-AI/actions/runs/45162795286), [synthèse figée](../../../reports/audits/2026-11-23-pillow-publication-evidence/ci/final-validation-summary.json) et [manifeste expurgé](../annexes/reproducibility-manifest.json). Les preuves d'audit privées sont référencées, pas embarquées dans le dossier public.
