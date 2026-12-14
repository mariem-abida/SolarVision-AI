"""Create a new allowlisted, self-contained academic delivery folder.

Application sources come from the already-public ae52ff9 commit. Only the four
authorized documentation updates, new academic sources and final PDF overlay
that public tree. No working dataset, checkpoint, DB, cache or backup is copied.
"""
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'deliverables/solarvision-ai-academic-2026-11-23'
SHA='ae52ff9b5f16ef02943d22b8ddea8b0586954aad'
assert not OUT.exists(), 'Preserve existing delivery; choose an explicitly reviewed new output path'
assert OUT.resolve().is_relative_to((ROOT/'deliverables').resolve())
assert subprocess.check_output(['git','--no-optional-locks','rev-parse','HEAD'],cwd=ROOT).decode().strip()==SHA
archive=subprocess.check_output(['git','archive','--format=tar',SHA],cwd=ROOT)
omitted_public_files=['reports/data_validation/pvf10_visual_review.png']
OUT.mkdir(parents=True)
public_count=0
with tarfile.open(fileobj=io.BytesIO(archive))as bundle:
    for member in bundle.getmembers():
        if member.isdir():continue
        relative=PurePosixPath(member.name)
        assert member.isfile() and not relative.is_absolute() and '..'not in relative.parts
        if relative.as_posix()in omitted_public_files:continue
        target=OUT.joinpath(*relative.parts)
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(bundle.extractfile(member).read())
        public_count+=1
assert public_count==250
overlays=['README.md','docs/ci.md','docs/publication.md','docs/validation/kubernetes-validation.md']
overlays += [p.relative_to(ROOT).as_posix()for p in (ROOT/'docs/academic').rglob('*')if p.is_file()]
overlays += ['output/pdf/solarvision-ai-dossier-academique.pdf']
allowed_suffixes={'.md','.json','.bib','.txt','.py','.cjs','.mmd','.dot','.svg','.png','.pdf'}
for relative in overlays:
    source=ROOT/relative
    assert source.suffix in allowed_suffixes and not any(x in source.parts for x in ['node_modules','__pycache__'])
    target=OUT/relative
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_bytes(source.read_bytes())
rewritten=[]
for path in OUT.rglob('*.md'):
    text=path.read_text(encoding='utf-8')
    def portable(match):
        label,target=match.group(1),match.group(2)
        if '://'in target or target.startswith(('#','mailto:')):return match.group(0)
        destination=(path.parent/target.split('#',1)[0]).resolve()
        if destination.exists():return match.group(0)
        if not destination.is_relative_to(OUT.resolve()):return match.group(0)
        relative=destination.relative_to(OUT.resolve())
        original=ROOT/relative
        if original.exists():
            rewritten.append({'document':str(path.relative_to(OUT)),'omitted_local_reference':relative.as_posix()})
            return label+' (référence locale non incluse : `'+relative.as_posix()+'`)'
        return match.group(0)
    updated=re.sub(r'\[([^\]]+)\]\(([^)]+)\)',portable,text)
    if updated!=text:path.write_text(updated,encoding='utf-8')

readme='''# SolarVision AI — Livraison académique locale

Point d'entrée du dossier de remise préparatoire, édition du 23 novembre 2026.

- [Dossier PDF](output/pdf/solarvision-ai-dossier-academique.pdf).
- [Index des sources académiques](docs/academic/README.md).
- [Figures et diagrammes éditables](docs/academic/figures/README.md).
- [Scénario de démonstration](docs/academic/08-demo-defense.md).
- [Informations universitaires à compléter](docs/academic/09-completion-checklist.md).
- [Documentation générale du projet](README.md).
- [Manifeste de cette livraison](delivery-manifest.json).

## Origine des fichiers

Le code applicatif est exporté du commit public ae52ff9b5f16ef02943d22b8ddea8b0586954aad. Les quatre documents généraux actualisés et les sources académiques de phase 5 sont des surcharges locales non committées et non poussées. Ce dossier entier ne doit donc pas être présenté comme un nouvel arbre Git déjà validé en CI. La CI valide le code de référence ; la QA documentaire valide les ajouts locaux.

L'arborescence du dépôt est conservée pour rendre les liens publics et les commandes compréhensibles. Les poids, datasets, bases SQLite, sauvegardes, historiques, dépendances installées et audits bruts privés sont absents. La planche `reports/data_validation/pvf10_visual_review.png`, déjà présente dans le commit de référence, est également exclue : elle contient des pixels du dataset, dont les droits de diffusion restent à confirmer. Cette exclusion du paquet ne modifie ni l'original local ni le commit distant. Les descripteurs DVC sont seulement des références de contenu. Les liens vers des sources privées non embarquées ont été remplacés par une mention explicite, sans copier ces sources.

## État de livraison

Le titre officiel et les champs « À compléter » ou « à confirmer » restent ceux fournis par le propriétaire. Ce dossier est une base rédigée et vérifiée pour le mémoire, la soutenance et le portfolio ; il ne remplace pas une validation de l'établissement. Les diaporamas institutionnels, signatures et informations personnelles manquantes ne sont pas inventés.

La branche de référence est codex/phase4-publication-ci, avec quatre jobs GitHub réussis sur ae52ff9. Les images Kubernetes restent postfix-20261121. Le code de référence ae52ff9 est déjà publié ; ce dossier documentaire de phase 5 n'a pas été publié. Aucune PR, fusion, commande Kubernetes ou nouvelle inférence n'est exécutée par ce paquet.
'''
(OUT/'LIVRAISON.md').write_text(readme,encoding='utf-8')
files=[]
for path in sorted(OUT.rglob('*')):
    if path.is_file():
        files.append({'path':path.relative_to(OUT).as_posix(),'bytes':path.stat().st_size,
                      'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
result={'schema_version':1,'created_at_utc':datetime.now(timezone.utc).isoformat(),
        'application_source_commit':SHA,'published_application_tree':'2ba21ed633fbff6eeaddb39913815d1237163658',
        'public_commit_export_files':public_count,'public_commit_omitted_files':omitted_public_files,
        'documentation_overlay_files':len(overlays),
        'documentation_overlays_not_committed_or_ci_run':True,
        'delivery_relative_to_project':OUT.relative_to(ROOT).as_posix(),
        'local_reference_portability_rewrites':rewritten,'files_excluding_this_manifest':files,
        'file_count_excluding_this_manifest':len(files),'private_artifact_copying':False,
        'git_commit_push_pr_merge_kubernetes_actions':False}
(OUT/'delivery-manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
private=ROOT/'reports/audits/2026-11-23-phase5-evidence'
private.mkdir(parents=True,exist_ok=True)
(private/'packaging-result.json').write_text(json.dumps({k:v for k,v in result.items()if k!='files_excluding_this_manifest'},ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'status':'DELIVERY_PREPARED','path':str(OUT),'files':len(files)+1,'portability_rewrites':len(rewritten)},ensure_ascii=True))
