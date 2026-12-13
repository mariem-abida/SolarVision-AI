# 3. Méthodologie d'étude et niveaux de preuve

## 3.1 Séparer les questions d'évaluation

| Question | Preuve utilisable | Conclusion interdite à partir de cette seule preuve |
|---|---|---|
| Le modèle reconnaît-il les cibles du jeu de test ? | JSON d'évaluation, rapport par classe, matrice/courbes existantes, split et checkpoint identifiés | Performance sur tout futur site, gain financier ou causalité physique d'un défaut |
| L'application respecte-t-elle son contrat ? | Tests unitaires, contre-exemples, sorties réelles et exports recoupés | Nouvelle mesure d'accuracy du modèle |
| Le modèle réel fonctionne-t-il dans un environnement donné ? | Inférence datée avec checkpoint réel et entrée identifiée | Parité exhaustive CPU/CUDA/ONNX ou latence de production stabilisée |
| Le code publié passe-t-il les contrôles ? | SHA exact et run GitHub terminé, journaux des quatre jobs | Modèles privés disponibles dans le runner ou nouveau déploiement Kubernetes |
| Les données sont-elles conservées ? | Identités, tailles, empreintes et contrôles SQLite/exports ciblés | Audit bit à bit de chaque fichier de tous les datasets si celui-ci n'a pas été réalisé |

## 3.2 Protocole scientifique rétrospectif

Les expériences sont reconstruites depuis les scripts, configurations, résumés de splits, CSV, checkpoints identifiés par empreinte et rapports d'évaluation. Un paramètre présent dans un script courant ne suffit pas à certifier qu'il était identique dans un run ancien : une configuration historique ou une trace explicite reste la preuve prioritaire. Les champs manquants sont signalés, sans lancer de nouvel entraînement pour les combler.

Les classifieurs sont comparés sur le même test groupé PVF-10 de 559 images. Les deux détecteurs accomplissent des tâches et utilisent des corpus différents ; leurs valeurs de mAP ne forment pas une compétition contrôlée entre architectures. De même, accuracy et mAP ne doivent pas être triées ensemble comme une mesure unique de « meilleur modèle ».

Le regroupement PVF-10 est documenté avec son algorithme et ses limites. Il redistribue le corpus local dans un nouveau protocole groupé : ce test n'est pas assimilé au test original de la publication. Les tailles locales, l'écart éventuel avec la source publiée et les déséquilibres de classe sont présentés explicitement.

## 3.3 Définitions des indicateurs

Pour la classification, l'accuracy rapporte les prédictions correctes au total. Les moyennes macro donnent le même poids à chaque classe, contrairement à une moyenne dominée par les classes nombreuses. Une matrice de confusion décrit des erreurs observées ; une classe faiblement représentée rend son résultat plus incertain, sans autoriser un intervalle de confiance inventé.

Pour la détection, l'IoU compare le recouvrement des boîtes prédites et annotées. L'AP résume une courbe précision-rappel selon un protocole donné ; mAP50 et mAP50:95 correspondent à des exigences de recouvrement différentes. L'écart entre ces deux valeurs suggère une sensibilité à la localisation plus stricte, sans démontrer seul la cause des erreurs. Les valeurs Precision/Recall enregistrées dépendent du protocole d'évaluation et ne sont pas assimilées au seuil de visibilité de l'interface.

Une confiance individuelle n'est ni une fréquence de justesse mesurée ni une probabilité calibrée démontrée. Aucun score de calibration ou F1 de détection absent des sources n'est ajouté au dossier.

## 3.4 Validation d'ingénierie acquise

Les phases suivent un enchaînement traçable : audit initial de 266 contrôles ; corrections sur candidats isolés ; livraison locale Kubernetes et essais réels ; publication contrôlée et CI sur le commit exact. Les anciennes preuves, échecs et limites restent datés. Les nombres de tests de phases différentes ne sont pas additionnés comme des contrôles uniques.

La phase 3 a vérifié trois modèles réels et une analyse haute résolution, treize scénarios navigateur, quarante-huit combinaisons page/thème/largeur et seize contrôles physiques d'exports. L'historique du cluster passe de 17 à 21 par quatre prédictions autorisées, sans modifier les dix-sept anciennes lignes et aperçus. La phase 4 vérifie 170 tests backend et 124 frontend dans GitHub, sans poids privés ni nouvelle inspection réelle.

## 3.5 Temps et reproductibilité

`inference_ms` mesure le passage modèle. `request_duration_ms` commence après le parsing multipart et s'arrête avant la mise à jour finale du timing et le commit SQLite ; il n'est pas un temps HTTP complet. `client_duration_ms` mesure l'attente du navigateur et n'est pas une colonne de temps serveur à réinjecter dans les anciennes bases.

Les quelques durées enregistrées lors de démonstrations incluent des conditions de chargement et de matériel particulières. Elles ne constituent pas un benchmark stabilisé par répétitions, échauffement, distribution de latences et contrôle d'environnement. Les durées de la CI mesurent ses tests, jamais les performances scientifiques des modèles.

## 3.6 Menaces à la validité et limites

- Représentativité des corpus, regroupement heuristique, différences entre sites et modalités ; pas de validation terrain exhaustive.
- Déséquilibre des classes PVF-10 et effectifs de test variables ; pas de nouvelle estimation statistique ou de répétitions multi-seeds.
- Comparaisons limitées aux checkpoints et évaluations existants ; pas de recherche de meilleur hyperparamétrage en phase 5.
- Différences CPU/CUDA observées ; pas de preuve de parité numérique générale ou de synchronisation cloud.
- Accessibilité, lecteurs d'écran, charge et pannes extrêmes partiellement couverts ; pas de certification industrielle.
- Versions logicielles et images de livraison distinctes ; le dernier code publié n'est pas automatiquement celui des pods existants.

Ces limites constituent une partie des résultats du travail d'ingénierie. Elles doivent apparaître dans le mémoire et dans la soutenance, avec la provenance des affirmations.
