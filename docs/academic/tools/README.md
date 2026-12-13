# Reconstruire la documentation

Ces outils lisent des textes et métadonnées existants ; ils ne chargent pas de modèle et n'exécutent ni entraînement, inférence, transfert DVC ou commande Kubernetes. Ils ne modifient pas le runtime applicatif. Les versions du présent outillage ne sont pas celles des expériences scientifiques historiques.

## Environnement dédié

Créer, si nécessaire, un environnement de documentation séparé. Ne pas réinstaller les dépendances dans la venv CUDA de travail. `requirements-docs.txt` décrit les versions utilisées pour le PDF, le parsing Markdown, les figures et la vérification textuelle. Le `package.json` de ce dossier décrit les deux outils de schéma.

```powershell
# Uniquement dans un environnement documentaire choisi et isolé :
python -m pip install -r docs/academic/tools/requirements-docs.txt
# Si les outils Node ne sont pas déjà disponibles dans un runtime dédié :
npm install --prefix docs/academic/tools
```

La fabrication de cette livraison a utilisé les bibliothèques déjà installées : Matplotlib/Markdown-it de la venv existante en lecture et ReportLab/pypdf du runtime documentaire embarqué. Aucune installation ou conversion de la venv applicative n'a été réalisée. `SOLARVISION_DOC_NODE_MODULES` permet d'indiquer un répertoire de packages Node déjà disponible ; sinon la résolution Node normale s'applique.

## Ordre de reconstruction depuis la racine du dépôt

```powershell
node docs/academic/tools/render_diagrams.cjs
python -B docs/academic/tools/build_scientific_figures.py
python -B docs/academic/tools/generate_figure_catalog.py
python -B docs/academic/tools/build_annex_summary.py
python -B docs/academic/tools/build_academic_pdf.py --prepare --render
```

`--prepare` et `--render` peuvent être exécutés par deux interpréteurs documentaires distincts. Le rendu vérifie que les Markdown n'ont pas changé entre ces étapes. Le PDF est produit sous `output/pdf/solarvision-ai-dossier-academique.pdf`. La préparation suppose les sources annexées de cette phase 5 ; elle ne remplace pas une vérification scientifique des données initiales.

Les figures scientifiques lisent les JSON publics et l'annexe `scientific-evidence.json`, qui conserve les lignes CSV déjà extraites. Les schémas DOT/Mermaid sont générés depuis un même fichier de spécification. Modifier une légende ou une source nécessite de reconstruire puis revoir les rendus concernés.

## Polices et vérification

Sous Windows, Arial et Consolas sont utilisés pour le PDF. Sur un autre système, définir `SOLARVISION_DOC_FONT_DIR` vers un dossier de polices TrueType contenant la famille DejaVu Sans (normal, gras, oblique) et DejaVu Sans Mono. Ne pas redistribuer des polices propriétaires sans droit approprié.

```bash
export SOLARVISION_DOC_FONT_DIR=/usr/share/fonts/truetype/dejavu
python -B docs/academic/tools/build_academic_pdf.py --prepare --render
pdftoppm -scale-to 1400 -png output/pdf/solarvision-ai-dossier-academique.pdf /tmp/solarvision-page
```

La dernière version du PDF doit être relue visuellement : tableaux, légendes, texte des diagrammes, pages de paysage, sommaire et pagination. L'extraction textuelle seule ne garantit pas l'absence de chevauchement. Les journaux et images de QA sont conservés dans les preuves privées, pas dans le paquet public.

Les versions sont épinglées mais ce dossier ne promet pas une reconstruction PDF bit à bit : dates internes, moteurs graphiques, fontes et dépendances transitives peuvent faire varier les octets. Les manifestes de livraison identifient la version effectivement produite et ses sources.
