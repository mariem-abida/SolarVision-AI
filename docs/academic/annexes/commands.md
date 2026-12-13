# Annexe — Commandes de vérification reproductibles

Ces commandes documentent une reproduction future dans un environnement neuf. Elles ne sont pas exécutées pendant la phase 5. La référence est `ae52ff9b5f16ef02943d22b8ddea8b0586954aad`, dont le [run CI](https://github.com/mariem-abida/SolarVision-AI/actions/runs/45162795286) a réellement réussi. Le [manifeste](reproducibility-manifest.json) sépare cette version, les images locales et la livraison Kubernetes antérieure.

## A. Préparer un clone de contrôle Linux CPU

Utiliser Python **3.11.18**, Node **22.23.5** et Bun **1.4.4** déjà installés dans un environnement dédié. Les commandes ci-dessous sont en shell POSIX. Elles installent des dépendances publiques ; elles ne récupèrent aucun dataset ni checkpoint.

```bash
git clone https://github.com/mariem-abida/SolarVision-AI.git SolarVision-repro
cd SolarVision-repro
git checkout --detach ae52ff9b5f16ef02943d22b8ddea8b0586954aad
git rev-parse HEAD
git rev-parse 'HEAD^{tree}'

python3.11 -m venv .venv-ci-repro
. .venv-ci-repro/bin/activate
python --version
node --version
bun --version

python -m pip install pip==26.3 setuptools==79.0.1 wheel==0.46.3
python -m pip install --constraint constraints-cpu.txt \
  --extra-index-url https://download.pytorch.org/whl/cpu \
  -r requirements.txt -r requirements-ci.txt
python -m pip check
python -c "import torch,torchvision; assert torch.__version__=='2.15.0+cpu'; assert torchvision.__version__=='0.29.2+cpu'; assert not torch.cuda.is_available()"
```

L'arbre attendu est `2ba21ed633fbff6eeaddb39913815d1237163658`. Cette procédure ne s'applique pas à la venv CUDA Windows déjà utilisée par le projet. Les 66 contraintes fixent les versions du profil Linux ; elles ne constituent pas un verrouillage cryptographique de tous les wheels et paquets OS.

## B. Contrôles publics et tests sans poids

Les tests doivent utiliser de nouveaux chemins temporaires. Aucun fichier SQLite de service n'est fourni ou monté.

```bash
auditTmp="$(mktemp -d)"
export PYTHONDONTWRITEBYTECODE=1
export YOLO_OFFLINE=true
export HF_HUB_OFFLINE=1
export YOLO_CONFIG_DIR="$auditTmp/ultralytics"
export SOLARVISION_HISTORY_DB="$auditTmp/inspections.sqlite3"

python scripts/build_dashboard_snapshot.py --check
python scripts/check_public_snapshot.py --require-clean-source
python scripts/check_publication_safety.py --tracked
python -m ruff check src tests scripts --select E4,E7,E9,F63,F7,F82
python -m pytest tests -q -p no:cacheprovider --basetemp "$auditTmp/pytest"

cd frontend
bun install --frozen-lockfile
bun run typecheck
bun run lint
bun run test:unit
NITRO_PRESET=node_server bun run build
cd ..
```

Le résultat du run de référence est 170 tests API et 124 frontend réussis. Une nouvelle exécution doit conserver ses propres sorties et versions plutôt que reprendre ces résultats par anticipation. Le warning TIFF de la fixture invalide et les huit warnings ESLint du run de référence sont documentés. Le build frontend peut régénérer des fichiers de routage ; il est prévu dans ce clone jetable.

`--check` ne régénère pas le snapshot et affiche séparément intégrité/fraîcheur. `--require-clean-source` vise le clone public sans magasins ou poids privés. Le scanner `--tracked` contrôle les blobs du HEAD, pas des documents locaux non publiés ni tout l'historique Git. Les preuves privées citées dans le mémoire peuvent être absentes du clone public.

## C. Reproduire les builds et smokes isolés

Dans le clone dédié, choisir des tags locaux neufs pour éviter de remplacer des images déjà utilisées. Les tags d'exemple ci-dessous ne sont pas les tags Kubernetes de phase 3.

```bash
docker compose config --quiet
docker build --pull=false -t solarvision-api:academic-repro-ae52ff9 .
docker build --pull=false -t solarvision-frontend:academic-repro-ae52ff9 frontend
python scripts/ci_smoke_images.py \
  --api-image solarvision-api:academic-repro-ae52ff9 \
  --frontend-image solarvision-frontend:academic-repro-ae52ff9
```

Le script crée uniquement ses propres conteneurs puis les nettoie : réseau désactivé, aucun port publié, aucun montage hôte, racine en lecture seule et tmpfs temporaires. Les résultats attendus sans poids sont health 200, ready 503, snapshot valide avec 4/7/4/5 métadonnées et frontend/configuration 200. Ils ne valident pas une inférence réelle. Les builds peuvent consulter des registres et index publics si le cache manque ; aucune commande de transfert DVC ou de publication d'image n'est nécessaire.

## D. Plan d'inférence privée, explicitement optionnel et non exécuté

Une démonstration avec modèles est une campagne distincte. Son préflight doit identifier les checkpoints autorisés déjà disponibles par les quatre SHA256 du manifeste, vérifier les images d'essai et sélectionner de nouvelles bases SQLite temporaires. Les montages de poids sont en lecture seule ; aucune base, inspection ou sauvegarde existante n'est remplacée.

Le plan utilise exclusivement des API isolées `18800`/`18802`, les fixtures `18801`/`18803` et un frontend `8181`/`8182`, conformément à [frontend/E2E.md](../../../frontend/E2E.md). La garde réelle exige `SOLARVISION_E2E_ALLOW_MODEL_WRITES=1` avant les suites sur modèles, car celles-ci créent des inspections dans leurs bases jetables. Les chemins d'artefacts doivent être neufs. Les accès de démonstration existants ne sont pas des destinations de ces essais.

Ce plan ne contient ni entraînement, récupération de poids, synchronisation DVC ou opération Kubernetes. Il ne doit pas être interprété comme une autorisation de modifier le démonstrateur validé. Les preuves existantes de phase 3 restent utilisables pour la présentation sans relancer ces opérations.
