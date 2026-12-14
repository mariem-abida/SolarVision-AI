# 4. Jeux de données et prétraitements

## 4.1. Périmètre des données et niveau de preuve

SolarVision AI distingue la détection d'objets sur une image et la classification thermique d'un module déjà recadré. Les deux détecteurs apprennent respectivement une catégorie « panel » et une catégorie « defect ». Les classifieurs ResNet18 et ViT-Tiny utilisent les dix catégories de PVF-10. Les sept descripteurs DVC du projet ne correspondent donc pas à sept jeux utilisés indifféremment pour entraîner les quatre modèles.

Ce chapitre exploite les descripteurs, les rapports de validation et le résumé du découpage déjà présents. Aucune image, archive de données ou matrice rendue en pixels n'a été ouverte pour sa rédaction ; aucun script de préparation n'a été exécuté. Les comptes historiques avaient été recoupés avec les fichiers pendant les audits. Les valeurs, empreintes SHA256 des sources et limites de cette collecte sont conservées dans [l'annexe scientifique](../annexes/scientific-evidence.json). Un zéro dans « images reconnues » décrit le contenu directement parcouru par l'ancien validateur, et non le contenu potentiel d'une archive.

Les sources principales sont le [rapport de validation des données raw](../../../reports/data_validation/raw_data_validation.json), les [descripteurs DVC](../../../data/raw/) et le [résumé du découpage PVF-10 groupé](../../../data/processed/pvf10_grouped/split_summary.json). Ces chemins désignent le workspace documenté ; les datasets et certaines sorties locales ne sont pas distribués avec le clone public.

## 4.2. Inventaire des sept ensembles suivis

| Identifiant | Fichiers / octets du descripteur | Images reconnues historiquement | Rôle établi et limites |
|---|---:|---:|---|
| panel_detection | 704 / 16 262 925 | 353 | Source de la détection de panneaux. Les images recensées mesurent 640×512. L'entraînement utilise la copie nettoyée dans data/interim |
| defect_detection | 45 688 / 1 430 688 115 | 22 842 | Source de la détection d'une seule classe « defect ». Résolutions recensées : 21 351 images 640×640, 684 en 800×800 et 807 en 700×700 |
| pvf10 | 254 / 172 723 442 | 3 | Paquet raw contenant notamment archive et code. Les trois PNG recensés ne représentent pas les milliers de recadrages thermiques utilisés par les classifieurs |
| infrared_solar_modules | 3 / 15 499 846 | 0 | Collection conservée sous forme d'archive et de fichiers associés ; aucune utilisation démontrée par les quatre scripts d'évaluation examinés |
| external_validation | 3 675 / 3 097 999 | 3 675 | Images de petites dimensions, majoritairement quelques dizaines de pixels par côté. Le nom du dossier ne constitue pas une preuve d'évaluation externe : aucun score des quatre modèles n'est attribué à cet ensemble |
| rgb_thermal | 3 / 4 253 227 949 | 0 | Trois archives ; aucune utilisation démontrée dans les quatre évaluations examinées |
| thermal_json_samples | 40 / 44 297 448 | 20 | Vingt JPG 640×512 et vingt JSON ; exemples thermiques et métadonnées, sans rôle d'entraînement établi par les scripts examinés |

Les comptes, tailles et MD5 des manifestes de répertoire ont été contrôlés historiquement. Ils ne remplacent pas un nouveau hachage individuel de toutes les données. Le rapport raw indique zéro image corrompue parmi les images directement reconnues lors de sa production ; il ne certifie ni les archives non ouvertes ni l'ensemble préparé de 5 577 images.

Les versions complètes des sept pointeurs et les SHA256 des fichiers .dvc figurent dans l'annexe. Par exemple, panel_detection est associé au manifeste 012e268f0e04807d9d4db7e684491046.dir et defect_detection à 44b5d733bfda5f8ca78d212dabacbd14.dir. Un identifiant DVC garantit ici une référence de version déclarée ; aucune connexion Google Drive ou synchronisation distante nouvelle n'est déduite de sa présence.

## 4.3. Provenance et domaine de PVF-10

La publication primaire de Wang et collaborateurs présente PVF-10 comme un ensemble thermique aérien de dix classes, constitué de 5 579 recadrages provenant de huit centrales. Elle est identifiable par le DOI 10.1016/j.apenergy.2024.124187. [Article PVF-10, Applied Energy, 2024](https://www.sciencedirect.com/science/article/pii/S0306261924015708).

Le résumé local totalise **5 577 images**. L'écart de deux images avec le nombre publié est conservé comme une différence non expliquée : aucune preuve examinée ne permet de l'attribuer à une exclusion précise. Les deux images sans annotation retirées par le script de nettoyage YOLO appartiennent au jeu panel_detection ; elles ne justifient pas cet écart PVF-10. Le protocole local n'est pas présenté comme une reproduction exacte de celui de l'article.

Le [dépôt des auteurs](https://github.com/wangbobby1026/PVF-Dataset) identifie l'article et expose des conditions de recherche non commerciale. La version de licence applicable à la copie acquise et les droits de redistribution des autres jeux restent à documenter par le propriétaire ; le fait qu'un pointeur ou un dépôt soit public ne suffit pas à les établir. Les images et poids ne sont pas ajoutés au dossier documentaire. [Licence du dépôt amont consultée le 23 novembre 2026](https://github.com/wangbobby1026/PVF-Dataset/blob/master/LICENSE.md).

Les noms locaux sont fixés par [pvf10_classes.yaml](../../../configs/pvf10_classes.yaml), avec l'identifiant 9 pour healthy panel et les identifiants 0 à 8 pour les autres catégories. La modalité attendue est celle des recadrages thermiques compatibles avec ce jeu. Convertir une photographie visible en trois canaux ou appliquer une palette ne constitue pas une acquisition thermique ni une calibration radiométrique.

## 4.4. Préparation initiale puis découpage par groupes

Le [script de préparation initiale](../../../src/data/prepare_pvf10.py) normalise les noms de classes, recopie les recadrages dans des répertoires numériques et prélève une validation dans le train initial par classe, avec une graine de 42. Le validateur de ce premier découpage contient les nombres attendus train 4 467, validation 557 et test 553. Ces nombres décrivent le protocole antérieur, pas celui des deux évaluations finales.

Le [script de regroupement](../../../src/data/prepare_pvf10_grouped.py) rassemble ensuite les images de ces trois partitions avant de les répartir à nouveau. Pour un nom DJI compatible, le groupe correspond au préfixe reconnu par :

~~~text
^(DJI_\d{14}_\d+_T)_\d+
~~~

La partie finale identifiant le recadrage est ainsi exclue du groupe. En l'absence de correspondance, la clé est « unknown_ » suivie du nom sans extension ; elle ne fournit aucune identité vérifiée de centrale ou de module physique.

Deux GroupShuffleSplit sont appliqués avec random_state=42 : 10 % des groupes sont réservés au test, puis 11,1 % des groupes restants à la validation. La méthode n'est pas stratifiée par classe. Ces proportions concernent les groupes, pas directement le nombre d'images ; les effectifs effectivement enregistrés font foi. [Documentation primaire de GroupShuffleSplit](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupShuffleSplit.html).

| Partition finale | Images | Part des 5 577 images | Groupes déclarés |
|---|---:|---:|---:|
| Entraînement | 4 485 | 80,42 % | 988 |
| Validation | 533 | 9,56 % | 124 |
| Test | 559 | 10,02 % | 124 |
| Total | 5 577 | 100 % | Somme de 1 236 |

Le test local groupé n'est donc plus le test d'origine simplement conservé. Les résultats locaux sont comparables entre ResNet18 et ViT-Tiny sur ce même découpage documenté ; ils ne doivent pas être comparés comme un classement à protocole identique aux scores de l'article PVF-10.

### Distribution des classes

| ID / libellé local | Train | Validation | Test |
|---|---:|---:|---:|
| 0 — bottom dirt | 314 | 43 | 20 |
| 1 — break | 108 | 15 | 8 |
| 2 — debris cover | 327 | 38 | 45 |
| 3 — junction box heat | 661 | 59 | 80 |
| 4 — hot cell | 745 | 91 | 110 |
| 5 — shadow | 228 | 27 | 48 |
| 6 — short circuit panel | 357 | 35 | 35 |
| 7 — string short circuit | 49 | 9 | 13 |
| 8 — substring open circuit | 470 | 71 | 54 |
| 9 — healthy panel | 1 226 | 145 | 146 |

Le rapport entre la classe la plus fournie et la moins fournie vaut environ 25,02 dans le train et 18,25 dans le test, par simple calcul sur ces comptes. Le support test de huit images pour break limite particulièrement la stabilité d'une interprétation par classe. Les pertes pondérées et le F1 macro du chapitre suivant répondent à ce déséquilibre ; ils n'en effacent pas les limites statistiques.

## 4.5. Fuite de données : précautions établies et limites

Un [rapport historique de similarité](../../../reports/data_validation/pvf10_similar_images.csv) concerne le premier découpage data/processed/pvf10. Son code compare des hachages perceptuels avec une distance maximale de quatre. L'agrégation de ses lignes, sans lire les images, donne :

- 1 208 paires signalées, concernant 855 chemins d'images distincts ;
- 606 paires train/validation, 521 train/test et 81 validation/test ;
- 740 paires de même classe et 468 de classes différentes ;
- 6 distances nulles, 110 distances de deux et 1 092 distances de quatre.

Une distance perceptuelle nulle ne prouve pas une identité des octets ; une paire signalée ne prouve pas à elle seule une mauvaise étiquette. Ce rapport motive une précaution de séparation, mais ne décrit pas le découpage groupé final.

Le [validateur groupé](../../../src/data/validate_pvf10_grouped.py) prévoit le contrôle des groupes DJI partagés, des SHA256 d'images entre partitions, des classes manquantes et de la corruption. Sa présence dans le code n'est pas assimilée à une nouvelle exécution réussie. Pendant cette rédaction, ni ces contrôles d'images ni une recherche perceptuelle après regroupement n'ont été relancés.

Le regroupement atténue le risque de répartir les recadrages reconnus d'une même image source entre partitions. Il ne démontre pas une séparation par centrale, par journée d'acquisition, par module physique ou entre images source voisines dont les identifiants diffèrent. Les numéros de site ne sont pas associés aux groupes dans les métadonnées examinées. L'absence exhaustive de fuite et une généralisation à une centrale non vue ne sont donc pas revendiquées.

## 4.6. Préparation des tâches YOLO

Les fichiers [yolo_panel.yaml](../../../configs/yolo_panel.yaml) et [yolo_defect.yaml](../../../configs/yolo_defect.yaml) pointent vers les copies interim et déclarent chacun une seule classe. Les noms de partitions sont train/val/test pour panel_detection et train/valid/test pour defect_detection. Leurs cardinalités numériques finales par partition ne sont pas consignées dans les métadonnées examinées : les 353 et 22 842 images raw ne doivent pas être transformées arbitrairement en effectifs train ou test.

Le [nettoyage YOLO](../../../src/data/clean_yolo.py) est décrit dans le source : copie raw vers interim, retrait de deux lignes d'annotation de défauts précisément identifiées et exclusion de deux images de panneaux sans annotation. Cela documente une préparation ciblée ; ce n'est pas une preuve de qualité exhaustive des annotations. Le script peut remplacer un répertoire interim existant : il n'est pas exécuté pour rédiger ce chapitre.

Les scripts de validation vérifient la structure des annotations YOLO à cinq champs et les correspondances image/label. Le dépôt ne fournit pas ici de protocole aveugle de réannotation, d'accord interannotateur ou de séparation par site pour ces deux tâches. Ces inconnues sont conservées dans l'interprétation des scores.

## 4.7. Prétraitements effectivement décrits par le code

| Usage | Transformations observées | Limites |
|---|---|---|
| Train ResNet18 et ViT-Tiny | Redimensionnement direct 224×224 ; flips horizontal et vertical indépendants, probabilité 0,5 chacun ; conversion en tenseur ; moyenne [0,485 ; 0,456 ; 0,406] et écart-type [0,229 ; 0,224 ; 0,225] | Ces constantes et la demande pretrained=True ne documentent pas à elles seules la révision exacte des poids amont ; le redimensionnement ne préserve pas nécessairement le rapport d'aspect |
| Validation/test des classifieurs | Même taille et normalisation, sans flips aléatoires ; ImageFolder et vérification de l'ordre des classes à l'évaluation | Pas de normalisation radiométrique calibrée décrite |
| Inférence ResNet18 | Conversion RGB du recadrage, 224×224, tenseur et même normalisation ; softmax sur dix classes | Confirmation thermique requise ; une image RGB visible n'est pas rendue compatible par ce traitement |
| Train YOLO | imgsz=640 et augmentations déclarées dans args.yaml : flips horizontaux, HSV, translation/échelle et mosaic, entre autres paramètres détaillés dans l'annexe | Paramètres enregistrés par Ultralytics, sans nouvelle inspection des images augmentées ; les options communes à d'autres tâches ne sont pas toutes présumées actives |
| Inférence YOLO | model.predict avec imgsz=640 et conf=0,25 ; les coordonnées retournées sont celles de l'image d'entrée | Le redimensionnement/padding interne dépend de la bibliothèque ; aucune opération locale de segmentation ou de calibration n'est ajoutée |

Les transformations des classifieurs sont lisibles dans [train_resnet18.py](../../../src/classification/train_resnet18.py), [train_vit.py](../../../src/classification/train_vit.py), les scripts evaluate_* et le [pipeline d'inférence](../../../src/inference/pipeline.py). L'API normalise également l'orientation EXIF, décode les formats JPEG/PNG/TIFF, limite la taille à 20 MiB et à 25 millions de pixels, et refuse les entrées thermiques 16 bits non converties selon la convention d'entraînement. Le code ne fournit pas de formule de conversion de température brute vers cette convention.

Enfin, les trois modes de service sont indépendants. L'API ne chaîne pas automatiquement les boîtes du détecteur de panneaux vers un recadrage puis une classification ResNet18. Le classifieur reçoit le fichier compatible soumis par l'utilisateur. Cette frontière évite de décrire une chaîne automatisée que le code actuel ne réalise pas.

## 4.8. Traçabilité et éléments à compléter

L'annexe conserve les sept versions DVC, les SHA256 de leurs descripteurs, les effectifs groupés et les empreintes des sources textuelles. La correspondance des quatre checkpoints avec leurs évaluations est détaillée au chapitre 5. Les données et modèles sont restés inchangés pendant cette collecte.

Restent à compléter avant toute revendication plus large : provenance/licence applicable des sept copies locales, explication de l'écart PVF-10 de deux images, effectifs YOLO nettoyés par partition, identités de sites et preuve d'une validation externe, ainsi que le résultat archivé d'un contrôle complet après regroupement si l'absence de fuite est affirmée. Ces informations manquantes n'annulent pas les mesures historiques ; elles délimitent ce qu'elles permettent de conclure.
