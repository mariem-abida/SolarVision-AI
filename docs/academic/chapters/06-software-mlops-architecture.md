# 6. Architecture logicielle et MLOps

## 6.1. Périmètre et versions de référence

SolarVision AI associe une interface d'inspection, une API de prédiction et des métadonnées scientifiques traçables. Trois modèles sont servis : YOLO11n pour les panneaux, YOLO11n pour les défauts et ResNet18 pour la classification thermique PVF-10. ViT-Tiny reste un comparateur scientifique enregistré ; il ne constitue pas un quatrième endpoint. Les trois analyses sont des opérations distinctes. L'application ne réalise pas automatiquement une chaîne complète « détection de tous les panneaux, découpage puis classification de chaque panneau ».

Trois états doivent être distingués dans la description du système :

| État | Référence | Ce que la preuve établit |
|---|---|---|
| Code publié et CI | Commit `ae52ff9b5f16ef02943d22b8ddea8b0586954aad`, arbre `2ba21ed633fbff6eeaddb39913815d1237163658` | Tests, builds et smokes GitHub réussis le 23 novembre 2026 |
| Démonstrateur Kubernetes | Images `postfix-20261121`, validées le 21 novembre | Parcours réel des huit pages, trois modèles, exports et persistance |
| Candidats Docker locaux du correctif | Tags `phase4-ci-fix-20261123` | Contenu du dernier code et smokes isolés vérifiés localement ; images non déployées |

Le correctif Pillow du dernier commit n'a pas été redéployé dans Kubernetes. Les présents documents académiques sont des ajouts locaux de phase 5 ; ils ne font pas partie du commit dont la CI est citée. Le [manifeste de reproductibilité](../annexes/reproducibility-manifest.json) conserve les identités et leurs sources.

## 6.2. Interface et séparation des données

Le frontend utilise React, TanStack Start/Router et un serveur Nitro autonome. Il présente huit pages : Overview, AI Inspection, Inspection History, Model Performance, Dataset Explorer, MLOps Center, System Monitoring et Settings. Les résultats d'inspection, les benchmarks historiques et la télémétrie opérationnelle suivent des circuits différents. Une confiance de prédiction ne devient donc pas une accuracy, et une latence serveur ne devient pas un score scientifique.

La connexion API est configurable au moment de l'exécution du frontend. Le serveur fournit `/solarvision-config.js` à partir de `SOLARVISION_PUBLIC_API_BASE_URL`, avec une politique `no-store`. Les préférences explicites déjà sauvegardées par l'utilisateur sont prioritaires. Cette conception évite de reconstruire le bundle pour chaque adresse destinée au navigateur et corrige l'ancien défaut d'URL compilée indisponible. L'adresse du navigateur reste distincte du DNS interne des services Kubernetes.

Le cache navigateur v2 est partitionné par URL API normalisée. Un changement de backend ne provoque plus l'import implicite des inspections du précédent environnement. Les opérations en vol sont protégées contre les changements de destination ; l'ancien cache reste exportable et son import demande une action explicite. Deux alias d'un même serveur créent néanmoins deux partitions, car l'identité retenue est l'URL et non un identifiant permanent fourni par le serveur.

## 6.3. API, décodage et inférence

FastAPI expose les prédictions `POST /predict/panels`, `POST /predict/defects` et `POST /predict/classify`, ainsi que santé, readiness, historique, dashboard et monitoring. L'accès aux modèles partagés est sérialisé par un verrou ; les opérations coûteuses sont déportées vers le pool de threads. Cette organisation protège notamment les prédicteurs Ultralytics mutables, sans constituer une validation de capacité sous forte charge.

Une inspection suit les étapes suivantes : validation du format et de la taille, décodage, normalisation EXIF/RGB, création d'un PNG temporaire, inférence, validation sémantique, puis enregistrement du résultat et d'un aperçu. Les fichiers d'entrée originaux ne sont pas conservés par SQLite. L'aperçu est limité à 1 600 pixels sur son plus grand côté ; le frontend conserve séparément l'original décodable pour l'affichage et l'export haute résolution.

La limite d'upload est de 20 MiB et le plafond d'image de 25 millions de pixels est contrôlé avant le chargement des pixels. Les formats acceptés sont JPEG, PNG et TIFF. Dans le code publié, leurs codecs Pillow sont appelés directement : l'ouverture de l'upload ne dépend plus de `Image.open` remplacé globalement par une bibliothèque tierce. Ce point a été nécessaire pour traiter des octets invalides sans déclencher la recherche d'un plugin HEIF facultatif dans la CI hors ligne.

Le classifieur exige une confirmation de compatibilité PVF-10. Les entrées thermiques 16 bits/radiométriques sont refusées sans conversion conforme au domaine d'entraînement. Le pipeline ResNet18 applique un redimensionnement 224 × 224, une conversion tensorielle et la normalisation ImageNet ; il produit dix probabilités par softmax. Les détecteurs utilisent `imgsz=640` et un seuil d'inférence de 0,25. Le slider de confiance de l'interface filtre seulement les résultats déjà reçus : il ne relance pas le modèle.

## 6.4. Contrats, historique et mesures temporelles

Les modèles Pydantic et les validateurs frontend contrôlent des invariants : compte égal au nombre de détections, boîtes ordonnées et bornées, dimensions cohérentes, valeurs finies et cohérence entre classe, confiance et distribution. Les tolérances d'arrondi préservent les sorties réelles. Un résultat incohérent ne doit pas entrer dans l'historique comme une inspection réussie.

SQLite stocke l'identifiant, la date, le JSON de l'inspection et le BLOB d'aperçu. `INSERT OR IGNORE` rend l'import idempotent par identifiant et préserve les anciennes lignes. L'API renvoie un résultat de prédiction même si sa sauvegarde échoue, avec un champ d'erreur de persistance explicite. La disponibilité de l'inférence et celle du stockage ne sont donc pas confondues.

| Champ | Mesure | Limite d'interprétation |
|---|---|---|
| `inference_ms` | Appel du modèle, après acquisition du verrou | Exclut l'attente du verrou, le décodage et le réseau |
| `duration` des nouvelles lignes | Même valeur que `inference_ms` | Les anciennes valeurs restent lisibles et ne sont pas réécrites |
| `request_duration_ms` | Depuis la fonction de prédiction après parsing multipart, jusqu'au relevé après le premier INSERT | Exclut l'UPDATE final de timing, le commit, la sérialisation et le réseau ; ce n'est pas une durée HTTP complète |
| `client_duration_ms` | Attente navigateur jusqu'à réception du JSON | Information locale au navigateur/export, absente de SQLite serveur |

Les compteurs de monitoring comprennent les requêtes de santé, les lectures et le polling. Ils ne sont pas assimilés au nombre d'inspections ni à un taux de disponibilité externe. Les mesures mémoire/CPU observées dans les conteneurs décrivent l'hôte accessible au processus, pas une consommation déduite des seuls quotas du pod.

## 6.5. Métadonnées scientifiques et provenance

Le dashboard peut lire les rapports et métadonnées montés en lecture seule, ou utiliser un snapshot public contrôlé. Celui-ci contient quatre évaluations, sept descripteurs DVC, quatre versions enregistrées, cinq résumés CSV et l'état de configuration du workflow. Il ne contient ni dataset, poids, magasin MLflow ou historique d'inspections.

Le snapshot référence 26 sources et porte des empreintes SHA256 de payload et de manifeste. Le lecteur vérifie la structure, les valeurs et les empreintes ; il expose la date et une fraîcheur calculée, dont le seuil par défaut est de 30 jours. Une empreinte atteste une cohérence d'octets déclarée ; elle n'est ni une signature d'éditeur ni une preuve de qualité scientifique.

Les sources runtime présentes sont prioritaires. Une source montée mais corrompue reste invalide, sans être remplacée silencieusement par une ancienne valeur du snapshot. Les statistiques et les splits possèdent une provenance indépendante de celle du pointeur DVC. Les résumés d'une autre version ne sont pas associés arbitrairement à un descripteur modifié.

Cette séparation évite plusieurs faux raccourcis : un remote DVC configuré n'établit pas son accessibilité ou sa synchronisation ; un modèle MLflow version 1 READY enregistré n'établit pas son chargement dans le processus ; un CSV de 50 époques ne signale pas un entraînement actif ; un workflow présent dans le snapshot ne constitue pas une interrogation de GitHub. Le succès CI cité dans le mémoire provient des réponses et journaux GitHub figés, indépendamment du dashboard.

## 6.6. Conteneurs et déploiement local

L'image API utilise un contexte Docker en liste autorisée : source, dépendances contraintes et snapshot public. Les modèles, datasets et bases sont exclus. Le frontend est construit en plusieurs étapes avec Bun puis Node, et son runtime s'exécute sous l'utilisateur `node`. Les bases Python, Node et Bun sont épinglées par digest. Le profil Linux CPU contient 66 versions contraintes ; il est distinct de la venv CUDA de la station Windows. Les dépendances OS installées par `apt` ne sont pas verrouillées individuellement, ce qui limite une reconstruction bit à bit.

Les manifestes Kind définissent deux Deployments et deux Services ClusterIP. L'API possède une réplique, une stratégie `Recreate`, des montages de checkpoints en lecture seule et un PVC d'historique de 1 GiB en `ReadWriteOnce`. La vivacité/startup utilisent `/health` ; la readiness utilise `/ready`, qui renvoie 503 si un des trois modèles requis manque. L'interface peut ainsi conserver ses pages de diagnostic pendant l'indisponibilité des modèles.

Les preuves du 21 novembre établissent les générations API 4 et frontend 2, les deux répliques prêtes et la conservation du PVC. Une lecture sauvegardée du 23 novembre à 10:59 UTC confirme encore les tags `postfix-20261121`, avec un redémarrage observé par pod. Ces constats sont datés : aucune commande Kubernetes n'est exécutée en phase 5 et aucune disponibilité actuelle n'est déduite de ces seuls documents.

Les IDs Docker, manifests de plateforme et digests de configuration CRI ne sont pas interchangeables. L'équivalence des images livrées en phase 3 a été établie par les couches RootFS et la configuration runtime. De même, les IDs des candidats locaux du 23 novembre diffèrent de ceux des images éphémères construites sur le runner GitHub ; aucune égalité ni publication de ces images n'est prétendue.

## 6.7. CI et frontières du démonstrateur

Le workflow exécute trois jobs indépendants — qualité Python, tests API et qualité/build frontend — puis un job Docker dépendant de leur succès. Les jobs disposent d'un accès de lecture au dépôt, les actions sont épinglées par SHA et le checkout ne conserve pas de credential. Les smokes lancent des conteneurs temporaires sans réseau, port publié ou montage hôte ; sans poids, health 200 et ready 503 sont le comportement attendu.

Le verdict « CI/CD VALIDATED » désigne les tests, builds et smokes de cette chaîne. Il ne signifie pas qu'un déploiement continu est activé. Le démonstrateur local a des preuves d'intégration réelles ; l'exposition publique authentifiée, la haute disponibilité, la charge et les intégrations distantes restent hors du périmètre validé. Le chapitre suivant précise le niveau de preuve atteint.

### Sources du chapitre

- [Code API](../../../src/api/main.py), [pipeline](../../../src/inference/pipeline.py), [contrats](../../../src/api/contracts.py) et [historique SQLite](../../../src/api/history.py).
- [Lecteurs de métadonnées](../../../src/api/dashboard.py), [snapshot](../../../src/api/dashboard_snapshot.py) et [générateur](../../../scripts/build_dashboard_snapshot.py).
- [Docker API](../../../Dockerfile), [Docker frontend](../../../frontend/Dockerfile), [Compose](../../../compose.yaml), [manifestes API](../../../kubernetes/solarvision-api.yaml) et [frontend](../../../kubernetes/solarvision-frontend.yaml).
- [Workflow](../../../.github/workflows/ci.yml), [rapport de déploiement daté](../../../reports/audits/2026-11-21-final-deployment-validation.md) et [rapport CI final](../../../reports/audits/2026-11-23-pillow-publication-ci-validation.md). Les rapports d'audit sont des références locales ; leur contenu privé n'est pas inclus dans le dossier public.
