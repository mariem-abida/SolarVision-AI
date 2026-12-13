# 08 — Démonstration et soutenance

**SolarVision AI — Inspection intelligente des panneaux photovoltaïques par Deep Learning et MLOps**

[Dossier académique](README.md) · [Validation Kubernetes](../validation/kubernetes-validation.md) · [CI reproductible](../ci.md) · [Politique de publication](../publication.md)

La durée accordée, les attentes du jury et les informations d'établissement/auteurs/encadrant sont **à compléter**. Les repères ci-dessous servent à préparer une répétition ; ils ne fixent pas une durée universitaire. Ce document décrit un scénario et ne lance aucun service, entraînement, transfert ou déploiement.

## Versions à annoncer dès le début

| Élément présenté                  | Référence exacte                                                                                                                                                                                                                                                                                                        |
| --------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Code publié et CI                 | [`ae52ff9b5f16ef02943d22b8ddea8b0586954aad`](https://github.com/mariem-abida/SolarVision-AI/commit/ae52ff9b5f16ef02943d22b8ddea8b0586954aad), [run `45162795286`](https://github.com/mariem-abida/SolarVision-AI/actions/runs/45162795286), quatre jobs SUCCESS le 23 novembre 2026 ; 170 tests backend et 124 frontend |
| Démonstrateur Kubernetes existant | Images `solarvision-api:postfix-20261121` et `solarvision-frontend:postfix-20261121`, validées le 21 novembre avec trois vrais modèles                                                                                                                                                                                  |
| Évaluations scientifiques         | Quatre rapports historiques, dont ViT-Tiny comme comparateur ; trois endpoints d'inférence : panneaux, défauts, ResNet18 thermique                                                                                                                                                                                      |

Le correctif Pillow du nouveau commit n'a pas été redéployé dans ce cluster. Une CI réussie avec des images sans poids et `/ready=503` attendu ne remplace pas la preuve d'inférence réelle avec `/ready=200`. Les deux campagnes se complètent avec leurs versions et leurs périmètres.

## Choisir le mode avec l'utilisateur avant la répétition

| Mode                               | Destination                                                                                                                   | Actions et conditions                                                                                                                                                                                                                                                                                                                  |
| ---------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **A — Consultation de l'existant** | Frontend validé sur `http://127.0.0.1:8082`, API navigateur `http://127.0.0.1:18000`, si les accès existants sont disponibles | Consulter les pages et les 21 inspections de référence ; lire les détails, filtrer et télécharger des exports autorisés. Aucun Run Analysis, Retry, import ou effacement. Les GET et le polling peuvent faire évoluer la télémétrie en mémoire, sans créer d'inspection.                                                               |
| **B — Inférence live isolée**      | Frontend/API dédiés, par exemple 8181/18800, après choix explicite                                                            | Base SQLite neuve sous un répertoire TEMP dédié, poids déjà disponibles montés en lecture seule, images d'entrée autorisées, profil navigateur dédié. Aucune copie du stockage ou des 21 inspections du cluster. Définir le budget de trois prédictions, et éventuellement une quatrième pour la haute résolution, avant de commencer. |

La disponibilité des relais et le nombre courant d'inspections doivent être constatés au moment de la répétition. **21 est le résultat historique validé**, pas une cible à rétablir en supprimant des données si une activité ultérieure a changé le total. Si le cluster n'est pas joignable, utiliser le secours documentaire ou préparer séparément le mode B autorisé. Cette procédure ne demande aucune application de manifeste ni mise à jour des pods.

### Préparation du mode A

1. Ouvrir un profil navigateur dédié, sans cache d'inspections antérieur ; conserver les profils et préférences de l'utilisateur. La valeur runtime prévue est 18000.
2. Dans Settings, lire l'URL et utiliser **Test connection**, qui teste la saisie. Vérifier API disponible et trois modèles chargés avant de promettre une analyse.
3. Lire le total de History et noter la date/version de référence. Un profil neuf évite d'apporter d'anciens records locaux à la synchronisation d'un même backend.
4. Conserver le jeu existant : ne pas choisir **Import legacy records**, **Clear browser cache** ou une confirmation d'effacement. Une alerte de cache ne justifie pas une suppression.
5. Préparer un dossier de téléchargement privé pour les exports autorisés ; leur création locale ne modifie pas les inspections serveur. Leur contenu n'est pas automatiquement publiable.

### Préparation du mode B, après accord explicite

L'opérateur choisit un environnement séparé avant tout démarrage. Les paramètres à faire vérifier sont :

| Paramètre                | Condition à vérifier                                                                                                                          |
| ------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------- |
| `SOLARVISION_HISTORY_DB` | Chemin absolu vers une nouvelle base sous TEMP ; fichier inexistant avant préparation ; aucune destination SQLite habituelle de l'utilisateur |
| Poids                    | Checkpoints autorisés déjà présents, montés en lecture seule ; aucun téléchargement, remplacement ou entraînement                             |
| URL publique du frontend | `SOLARVISION_PUBLIC_API_BASE_URL` vers l'API isolée vue par le navigateur, par exemple `http://127.0.0.1:18800`                               |
| Origine frontend         | Origine isolée correspondante, par exemple `http://127.0.0.1:8181`, explicitement autorisée par `SOLARVISION_CORS_ORIGINS`                    |
| Historique initial       | Base isolée vide, vérifiée avant les POST ; aucun import legacy ou reprise du cache utilisateur                                               |
| Santé                    | `/health` accessible, trois modèles chargés et `/ready=200` ; un environnement sans poids reste indisponible pour le live                     |
| Budget                   | Nombre d'analyses, limite d'attente et bascule vers le secours décidés avec l'utilisateur ; ports libres, sans arrêter un processus inconnu   |

Les [E2E locaux](../../frontend/E2E.md) documentent les profils et garde-fous isolés. Leur lancement complet ajoute des inspections et n'est pas une étape automatique de cette présentation. Une montée lente des modèles n'appelle pas plusieurs clics ou relances cachées.

## Parcours pas à pas des huit pages

Utiliser les routes ci-dessous sur l'origine du mode choisi. **Index correspond à `/`**, pas à `/index`.

| Étape / route                            | Actions à présenter                                                                                                                                             | Résultat attendu et commentaire                                                                                                                                                                                                          |
| ---------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **1. Overview — `/`**                    | Lire la connexion, les trois disponibilités de modèles, le total et une inspection récente. Ouvrir un détail autorisé puis revenir.                             | Les KPI proviennent de l'historique ; un nombre de requêtes n'est pas un nombre d'inspections. Le total 21 appartient à la campagne Kubernetes enregistrée.                                                                              |
| **2. Settings — `/settings`**            | Montrer URL runtime/sauvegardée et Test connection. Dans le profil dédié seulement, montrer thème et préférence d'analyse si utile.                             | Une préférence sauvegardée reste prioritaire sur la valeur runtime. La préférence thermique n'enlève pas l'obligation de confirmer une entrée compatible. Aucun import/effacement.                                                       |
| **3. Model Performance — `/models`**     | Présenter les quatre cartes, le type de métrique et la provenance/date.                                                                                         | ResNet18 : accuracy 90,70 %, F1 macro 85,02 % ; ViT-Tiny : 86,76 % / 80,71 % ; Panel : mAP50 99,47 % ; Defect : 58,75 %. Ce sont des tests historiques, pas une mesure terrain.                                                          |
| **4. Dataset Explorer — `/datasets`**    | Lire les sept descripteurs, les comptes et les splits PVF-10 préparés.                                                                                          | Distinguer les fichiers raw des 4485/533/559 images train/validation/test préparées. Un pointeur DVC ou un remote configuré ne prouve pas une synchronisation. Aucun explorateur interactif de pixels n'est promis.                      |
| **5. MLOps Center — `/mlops`**           | Montrer provenance, quatre versions de registre et cinq résumés CSV. Lire les états disponibles/indisponibles.                                                  | Registre/snapshot enregistrés, fichiers présents et modèles chargés sont des informations distinctes. La carte MLflow ne certifie pas un tracking HTTP opérationnel. La configuration CI affichée ne remplace pas le lien du run GitHub. |
| **6. AI Inspection — `/inspection`**     | En A, expliquer les contrôles sans lancer d'analyse. En B, exécuter les trois modèles selon la séquence ci-dessous et le budget choisi.                         | Résultats fournis par l'API réelle en B ; aucun résultat de substitution si le service ou les poids manquent.                                                                                                                            |
| **7. Inspection History — `/history`**   | Chercher un ID/fichier autorisé, utiliser les filtres Panels/Defects/Thermal, ouvrir un détail, basculer son aperçu et télécharger un JSON ou un export filtré. | IDs et résultats restent cohérents. En A, aucune ligne ajoutée ; en B, seules les analyses réussies de la base TEMP apparaissent. Le rechargement relit la persistance.                                                                  |
| **8. System Monitoring — `/monitoring`** | Utiliser Refresh une fois et laisser apparaître un polling de 15 s si le temps le permet.                                                                       | Lire CPU/RAM et GPU disponible ou absent ; distinguer latence serveur, temps modèle et temps navigateur. Le succès HTTP n'est pas l'accuracy du modèle, ni une mesure d'uptime externe.                                                  |

## Trois modèles et haute résolution : séquence live du mode B

1. **Panneaux.** Choisir une image autorisée compatible, examiner son aperçu, puis lancer Solar Panel Detection une fois. Lire compte, classes, confidences et coordonnées. Basculer **Original → Annotated → Original** : un seul visuel actif. Déplacer le seuil d'affichage ; il filtre les boîtes localement sans nouvelle inférence. Télécharger le rapport JSON et, si pertinent, le PNG annoté.
2. **Défauts.** Utiliser une autre image autorisée et lancer Defect Detection une fois. Si une détection est masquée au seuil visuel initial, expliquer le filtre et le résultat JSON ; ne pas relancer pour forcer un nombre de boîtes.
3. **Classification thermique.** Utiliser seulement un crop thermique PVF-10 compatible. Expliquer le prétraitement et confirmer la compatibilité avant l'analyse ResNet18. Une photo RGB ordinaire n'est pas rendue thermique par son extension ou sa conversion RGB. Les données radiométriques/16 bits demandent une convention scientifique adaptée ; ne pas contourner leur rejet. Montrer classe, probabilités et confiance, distinctes d'une accuracy globale.
4. **Haute résolution, si une quatrième analyse a été choisie.** Utiliser un JPEG/PNG autorisé au-delà de 1600 px, éventuellement une image technique synthétique pour vérifier uniquement les dimensions. Comparer original, canvas et PNG exporté à l'upload. Une image synthétique n'apporte aucune vérité de détection scientifique.

Références observées le 21 novembre sur les entrées et checkpoints de cette campagne : **14 panneaux**, **1 défaut**, classe attendue/prédite **0 / Bottom Dirt** à **97,78 %** ; original/export **3000 × 2400**, aperçu serveur **1600 × 1280**. Ces chiffres décrivent des cas enregistrés. Une autre image, un matériel ou un traitement différents peuvent donner d'autres sorties ; conserver le résultat effectivement reçu et sa provenance, sans le modifier pour retrouver ces nombres.

En mode A, le détail History montre l'aperçu conservé et son overlay. Cet aperçu limité à 1600 px ne recrée pas le blob original haute résolution d'une ancienne session. La [synthèse publique](../validation/kubernetes-validation.md) décrit la preuve 3000 × 2400 ; le basculement complet et l'export de l'original peuvent être montrés dans une nouvelle session B autorisée. Un TIFF non décodable par le navigateur utilise un fallback serveur explicitement nommé.

Pour les nouvelles inspections, `duration=inference_ms`. `request_duration_ms` couvre le traitement serveur après parsing multipart jusqu'au point de mesure avant mise à jour finale/commit ; `client_duration_ms` mesure l'attente navigateur jusqu'au JSON reçu. Ces champs n'ont pas le même périmètre et ne doivent pas devenir un benchmark CPU/GPU sur un seul exemple.

## Incidents de présentation et secours

| Symptôme                              | Vérification et conduite à tenir                                                                                                                                                                                                                                                                     |
| ------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Backend offline / mauvaise URL        | Lire la destination dans Settings et la tester. Une URL telle que `solarvision-api:8000` désigne un DNS interne, pas nécessairement la machine vue par le navigateur. Vérifier l'origine autorisée et la cohérence HTTP/HTTPS. Dans un profil dédié, choisir seulement l'URL approuvée pour le mode. |
| Préférence ancienne ou cache malformé | Conserver les données ; utiliser un nouveau profil dédié. Une éventuelle récupération/export du cache reste privée et choisie explicitement. Ne pas importer des inspections vers une autre API pour réparer une démonstration.                                                                      |
| `/ready=503`                          | Lire les disponibilités par modèle. Sans poids, ce résultat est attendu pour les images de smoke CI ; le mode live exige trois modèles réellement chargés. Basculer vers la consultation documentaire si la condition n'est pas remplie.                                                             |
| Métriques MLOps absentes ou anciennes | Lire la provenance et la date, puis expliquer runtime/snapshot/unavailable. Ne pas inventer une connexion MLflow, une synchronisation DVC ou un entraînement actif.                                                                                                                                  |
| Inférence lente ou erreur             | Respecter la limite d'attente choisie ; conserver l'erreur et éviter les doubles clics/Retry en mode A. En B, toute tentative supplémentaire doit rester dans le budget approuvé.                                                                                                                    |
| Service ou projection indisponible    | Montrer le schéma du README, les tableaux de résultats et le run CI. Les deux captures publiques ci-dessous couvrent les métadonnées ; aucune image de dataset ou ligne d'historique privé n'est ajoutée à ce document.                                                                              |

- [Capture publique Model Performance](../assets/model-performance.png).
- [Capture publique MLOps mobile](../assets/mlops-mobile.png).
- [Résultats et limites du démonstrateur](../validation/kubernetes-validation.md).
- [Run CI du code publié](https://github.com/mariem-abida/SolarVision-AI/actions/runs/45162795286).

Les exports privés et les captures de datasets restent soumis à la politique de partage ; préparer le secours public avec les seules ressources revues. Ne pas publier l'historique de 21 inspections, des bases SQLite ou des preuves brutes pour illustrer une fonctionnalité.

## Trame orale à adapter

| Séquence                   | Message                                                                      | Repère indicatif de répétition |
| -------------------------- | ---------------------------------------------------------------------------- | ------------------------------ |
| Problème et périmètre      | Inspection photovoltaïque, trois tâches de service et contraintes thermiques | 30–60 s                        |
| Méthode et résultats       | Données/splits, quatre comparateurs, métriques et limites                    | 1–2 min                        |
| Architecture et qualité    | Navigateur/API/SQLite, provenance, code publié/CI/Kubernetes distincts       | 1–2 min                        |
| Parcours et démonstration  | Choisir A ou B ; conserver les huit pages et réduire le live si nécessaire   | 3–5 min                        |
| Contribution et discussion | Apports personnels, limites non testées et perspectives justifiées           | 30–60 s                        |

Répartir ces segments selon la durée réellement fournie par l'établissement ; ils ne s'additionnent pas en une durée de jury imposée. Une présentation plus courte peut s'appuyer sur la consultation et les captures, puis garder le live pour une répétition séparée autorisée.

Les contrôles ciblés ont amélioré navigation, focus et dispositions ; aucune conformité WCAG complète n'est annoncée. DVC distant, MLflow HTTP, généralisation terrain et couverture exhaustive des pannes restent des limites à présenter. La contribution et les résultats doivent être expliqués avec ces réserves, sans nouveau réentraînement pour cette préparation.
