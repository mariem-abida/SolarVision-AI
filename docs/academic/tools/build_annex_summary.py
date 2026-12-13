"""Generate readable annexes and explicit local-vs-published byte identities."""
import hashlib
import json
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
ACADEMIC=ROOT/'docs/academic'
manifest=json.loads((ACADEMIC/'annexes/reproducibility-manifest.json').read_text(encoding='utf-8'))
science=json.loads((ACADEMIC/'annexes/scientific-evidence.json').read_text(encoding='utf-8'))
version=manifest['version'];ci=manifest['ci'];env=manifest['environments']['ci_linux_cpu']
paths={row['path']for row in manifest['public_source_config_hashes']}
paths|={row['test_metrics_source']for row in science['models']}
paths|={row['descriptor']['path']for row in manifest['datasets']}
published=[]
for relative in sorted(paths):
    local=(ROOT/relative).read_bytes()
    blob=subprocess.check_output(['git','--no-optional-locks','show',version['published_commit']+':'+relative],cwd=ROOT)
    published.append({'path':relative,'local_worktree_sha256':hashlib.sha256(local).hexdigest(),
                      'local_size_bytes':len(local),'published_blob_sha256':hashlib.sha256(blob).hexdigest(),
                      'published_blob_size_bytes':len(blob),'exact_bytes_equal':local==blob,
                      'equal_after_crlf_to_lf':local.replace(b'\r\n',b'\n')==blob.replace(b'\r\n',b'\n')})
(ACADEMIC/'annexes/git-blob-provenance.json').write_text(json.dumps({
    'reference_commit':version['published_commit'],
    'scope':'Hashes in extraction manifests identify local file bytes. This annex also identifies actual published Git blob bytes; CRLF/LF conversion can change hashes without changing parsed values.',
    'files':published},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
lines=['# Annexe de traçabilité et de reproductibilité','',
       'Cette annexe présente les valeurs utiles à la lecture. Les manifestes JSON associés conservent les empreintes complètes, paramètres et sources. Aucun binaire de modèle, base ou corpus n’est incorporé.','',
       '## A. Version et preuves de livraison','',
       '| Élément | Référence |','|---|---|',
       f"| Branche publiée | `{version['branch']}` |",f"| Commit | `{version['published_commit']}` |",
       f"| Arbre | `{version['published_tree']}` |",f"| CI | [Run {ci['run_id']}]({ci['url']}), tentative {ci['attempt']}, quatre jobs SUCCESS |",
       '| Kubernetes | Images postfix-20261121 validées en phase 3 ; code Pillow publié non redéployé |',
       '| Phase 5 | Sources et PDF locaux non committés, sans nouvelle CI de ces documents |','',
       '## B. Environnement de contrôle et environnement historique','',
       '| Composant CI | Version enregistrée |','|---|---|']
for label,key in [('Runner','runner'),('Python','python'),('Node','node'),('Bun','bun')]:lines.append(f'| {label} | {env[key]} |')
for package in ['torch','torchvision','ultralytics','timm','pillow','fastapi']:
    lines.append(f"| {package} | {env['exact_package_constraints'][package]} |")
lines += ['', 'Les 66 contraintes CPU et les outils de test sont détaillés dans le manifeste. Ce profil n’est ni la venv CUDA de travail ni une reconstitution intégrale de l’environnement d’entraînement historique. Les versions exactes de tous les logiciels et poids préentraînés lors des anciens runs ne sont pas entièrement établies.','',
          '## C. Checkpoints identifiés, non redistribués','',
          '| Modèle | Taille (octets) | Époque démontrée | SHA256 |','|---|---:|---|---|']
for row in manifest['models']:
    epoch=row.get('recorded_checkpoint_epoch')
    lines.append(f"| {row['model']} | {row['size_bytes']} | {epoch if epoch is not None else 'Non établie'} | `{row['sha256']}` |")
lines += ['', 'Les époques 11/9 sont reprises des évaluations historiques des classifieurs. Le maximum d’une colonne de validation n’identifie pas à lui seul l’époque du fichier YOLO best.pt. Les quatre fichiers de poids restent privés.','',
          '## D. Descripteurs de datasets','',
          '| Dataset | Descripteur | Fichiers suivis | Taille suivie (octets) | MD5 de manifeste |','|---|---|---:|---:|---|']
for row in manifest['datasets']:
    lines.append(f"| {row['dataset']} | `{row['descriptor']['path']}` | {row['tracked_file_count']} | {row['tracked_size_bytes']} | `{row['directory_manifest_md5']}` |")
lines += ['', 'Le nombre de fichiers suivi par DVC peut inclure annotations, archives et métadonnées ; il n’est pas un nombre d’images automatiquement converti. Les sept corpus ne participent pas tous aux quatre expériences. Les descripteurs ne prouvent ni disponibilité ni synchronisation d’un remote.','',
          '## E. Split groupé PVF-10','',
          '| Partition | Images | Groupes |','|---|---:|---:|']
for key,row in manifest['pvf10_grouped_split']['recorded_summary'].items():
    lines.append(f"| {key} | {row['images']} | {row['groups']} |")
lines += ['', 'Total local : 5 577 images et 1 236 groupes. Les groupes du protocole local ne sont pas automatiquement les huit centrales de la publication. Le corpus source publié annonce 5 579 images ; la cause de l’écart de deux images n’est pas démontrée par ces métadonnées.','',
          '## F. Évaluations et historiques conservés','',
          '| Modèle | Indicateurs du test existant |','|---|---|',
          '| YOLO Panel | mAP50 99,47 % ; mAP50:95 87,75 % |',
          '| YOLO Defect | mAP50 58,75 % ; mAP50:95 36,99 % |',
          '| ResNet18 | Accuracy 90,70 % ; F1 macro 85,02 % ; 559 images |',
          '| ViT-Tiny | Accuracy 86,76 % ; F1 macro 80,71 % ; 559 images |','',
          '| CSV historique | Lignes numériques | Dernière époque enregistrée |','|---|---:|---:|']
for row in manifest['historical_training_csvs']:
    lines.append(f"| `{row['path']}` | {row['record_count']} | {row['maximum_recorded_epoch']} |")
lines += ['', 'Les cinq CSV décrivent des apprentissages/validations historiques. Leurs métriques de validation ne remplacent pas celles des JSON de test. Le registre local conserve quatre versions enregistrées ; le statut du registre ne prouve pas un modèle chargé dans un pod.','',
          '## G. Octets locaux et octets Git','',
          'Les empreintes des manifestes d’extraction portent sur les octets locaux. Git peut normaliser le code de CRLF vers LF. Le fichier [git-blob-provenance.json](git-blob-provenance.json) fournit les deux identités, leurs tailles et la comparaison normalisée pour les configurations et évaluations publiques. Les valeurs scientifiques et les sources protégées n’ont pas été réécrites pour fabriquer une correspondance.','',
          '| Fichier | Octets locaux = blob publié | Égalité après normalisation CRLF/LF |','|---|---|---|']
for row in published:
    if row['path'] in ['constraints-cpu.txt','.github/workflows/ci.yml','Dockerfile','frontend/Dockerfile']:
        lines.append(f"| `{row['path']}` | {'Oui'if row['exact_bytes_equal']else'Non'} | {'Oui'if row['equal_after_crlf_to_lf']else'Non'} |")
lines += ['', '## H. Portée de la reproduction','',
          'Les contrôles depuis un clone propre n’exigent pas de dataset ou checkpoint privé. L’inférence réelle exige des poids autorisés déjà disponibles, des entrées compatibles et un stockage d’historique isolé. Aucune commande d’apprentissage, de transfert DVC ou de mutation Kubernetes n’a été exécutée pour construire ce dossier.','',
          'Les preuves brutes d’audit restent privées. Les journaux CI publics sont identifiés par leurs liens, tailles et empreintes dans le manifeste ; ils ne sont pas recopiés avec d’éventuelles informations de diagnostic dans le paquet de remise.','']
(ACADEMIC/'annexes/reproducibility-summary.md').write_text('\n'.join(lines),encoding='utf-8')
print(json.dumps({'status':'PASS','local_vs_git_files':len(published),'models':len(manifest['models']),'datasets':len(manifest['datasets'])}))
