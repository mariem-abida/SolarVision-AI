"""Build the figure index from the exact render manifests; no data mutation."""
import json
from pathlib import Path

ACADEMIC = Path(__file__).resolve().parents[1]
figures = []
for name in ['diagram-render-manifest.json', 'scientific-figure-manifest.json']:
    figures.extend(json.loads((ACADEMIC / 'figures' / name).read_text(encoding='utf-8'))['figures'])
assert len(figures) == 10
lines = ['# Figures, diagrammes et conditions de lecture', '',
         'Les six premiers schémas sont des représentations conceptuelles reconstruites à partir du code. Les quatre autres figures représentent uniquement des valeurs déjà enregistrées. Aucune image de dataset ou d’inspection utilisateur n’est intégrée.', '',
         'SVG : insertion vectorielle. PNG : insertion bureautique. DOT et Mermaid : sources éditables des schémas ; `diagram-specifications.json` est leur source commune. Les manifestes de rendu contiennent les empreintes et les valeurs tracées.', '']
for i, figure in enumerate(figures, 1):
    stem = figure['id']
    lines += [f"## Figure {i} — {figure['title']}", '', figure['caption'], '',
              f'![Figure {i} : {figure["title"]}]({stem}.png)', '',
              f'[SVG]({stem}.svg) · [PNG]({stem}.png)']
    if i <= 6:
        lines += [f' · [Source Mermaid](../diagrams/{stem}.mmd) · [Source DOT](../diagrams/{stem}.dot)']
    lines += ['', 'Sources du dépôt : ' + '; '.join(f'[{path}](../../../{path})' for path in figure['sources']) + '.', '']
lines += ['## Reconstruction', '',
          'Les outils de documentation sont séparés du runtime applicatif. Utiliser un environnement dédié ; ne pas réinstaller les dépendances CUDA existantes. Voir [le guide des outils](../tools/README.md).', '',
          'Les courbes de validation ne sont pas des courbes de test. Les valeurs par classe issues des rapports TXT conservent leur arrondi d’origine. Les graphiques de détection décrivent deux tâches distinctes et ne prouvent pas une comparaison contrôlée de modèles.', '']
(ACADEMIC / 'figures/README.md').write_text('\n'.join(lines), encoding='utf-8')
print(json.dumps({'status':'PASS', 'figures':len(figures)}))
