"""Plot existing metadata only. Never load models, images or datasets."""
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ACADEMIC = ROOT / 'docs/academic'
OUT = ACADEMIC / 'figures'
QA = ROOT / 'reports/audits/2026-11-23-phase5-evidence'
os.environ.setdefault('MPLCONFIGDIR', str(QA / 'matplotlib'))
import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
import numpy as np

OUT.mkdir(parents=True, exist_ok=True)
evidence_path = ACADEMIC / 'annexes/scientific-evidence.json'
evidence = json.loads(evidence_path.read_text(encoding='utf-8'))
models = {row['id']: row for row in evidence['models']}
for row in models.values():
    assert json.loads((ROOT / row['test_metrics_source']).read_text()) == row['test_metrics']

plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10, 'axes.titlesize': 14,
                     'axes.labelsize': 10, 'axes.spines.top': False, 'axes.spines.right': False,
                     'svg.fonttype': 'none', 'figure.facecolor': 'white', 'axes.axisbelow': True})
palette = ['#147b85', '#4f5e9d']
manifest = []
def save(fig, stem, title, sources, values, caption):
    fig.savefig(OUT / (stem + '.svg'), bbox_inches='tight', facecolor='white')
    fig.savefig(OUT / (stem + '.png'), dpi=230, bbox_inches='tight', facecolor='white')
    manifest.append({'id': stem, 'title': title, 'caption': caption, 'sources': sources, 'plotted_values': values,
                     'svg_sha256': hashlib.sha256((OUT / (stem + '.svg')).read_bytes()).hexdigest(),
                     'png_sha256': hashlib.sha256((OUT / (stem + '.png')).read_bytes()).hexdigest()})
    plt.close(fig)
def setup(ax, title, ylabel='Score (%)'):
    ax.set_title(title, loc='left', pad=14, weight='bold', color='#15354a')
    ax.set_ylabel(ylabel)
    ax.set_ylim(0, 100)
    ax.set_yticks(range(0, 101, 20))
    ax.grid(axis='y', color='#e2e8ec', linewidth=.7)

fig, ax = plt.subplots(figsize=(7.8, 4.3), layout='constrained')
x = np.arange(2); width = .29
labels = ['YOLO11n Panel', 'YOLO11n Defect']
values = {metric: [models[id]['test_metrics'][metric] for id in ['panel', 'defect']] for metric in ['map50', 'map50_95']}
for i, (metric, label) in enumerate([('map50','mAP50'), ('map50_95','mAP50:95')]):
    bars = ax.bar(x+(i-.5)*width, np.array(values[metric])*100, width, color=palette[i], label=label)
    ax.bar_label(bars, labels=[f'{v*100:.2f}'.replace('.',',') for v in values[metric]], padding=4, fontsize=10)
setup(ax, 'Détection : évaluations de test enregistrées')
ax.set_xticks(x, labels); ax.legend(frameon=False, loc='upper right')
save(fig, '07-detection-benchmarks', 'Détection : évaluations de test enregistrées',
     [models[i]['test_metrics_source'] for i in ['panel','defect']], values,
     'Deux tâches et corpus distincts : comparaison descriptive, pas compétition contrôlée entre architectures. Les barres reprennent les JSON existants, sans réévaluation.')

fig, ax = plt.subplots(figsize=(7.8, 4.3), layout='constrained')
values = {metric: [models[id]['test_metrics'][metric] for id in ['resnet18','vit_tiny']] for metric in ['accuracy','macro_f1']}
for i, (metric, label) in enumerate([('accuracy','Accuracy'), ('macro_f1','F1 macro')]):
    bars = ax.bar(x+(i-.5)*width, np.array(values[metric])*100, width, color=palette[i], label=label)
    ax.bar_label(bars, labels=[f'{v*100:.2f}'.replace('.',',') for v in values[metric]], padding=4, fontsize=10)
setup(ax, 'Classification : test groupé PVF-10 (559 images)')
ax.set_xticks(x, ['ResNet18','ViT-Tiny']); ax.legend(frameon=False, loc='upper right')
save(fig, '08-classification-benchmarks', 'Classification : test groupé PVF-10',
     [models[i]['test_metrics_source'] for i in ['resnet18','vit_tiny']], values,
     'Même test groupé de 559 images. Résultats des checkpoints existants ; aucune répétition multi-seeds ni estimation de significativité nouvelle.')

run = next(row for row in evidence['detection_training_runs'] if 'defect_detection_full-2/' in row['csv'])
history = run['numeric_history']
epochs = [row['epoch'] for row in history]
assert len(history) == 50 and epochs[0] == 1 and epochs[-1] == 50
fig, ax = plt.subplots(figsize=(7.8, 4.3), layout='constrained')
curve_values = {}
for color, key, label in [(palette[0],'metrics/mAP50(B)','Validation mAP50'), (palette[1],'metrics/mAP50-95(B)','Validation mAP50:95')]:
    curve_values[key] = [row[key] for row in history]
    ax.plot(epochs, np.array(curve_values[key])*100, color=color, linewidth=2, label=label)
setup(ax, 'YOLO Defect full-2 : validation historique')
ax.set_xlabel('Époque enregistrée'); ax.set_xlim(1,50); ax.legend(frameon=False, loc='lower right')
save(fig, '09-defect-validation-history', 'YOLO Defect : historique de validation', [run['csv']],
     {'epochs': epochs, **curve_values},
     '50 lignes numériques du CSV historique. Ce sont des scores de validation, pas la courbe du jeu de test. L’époque interne exacte de best.pt n’est pas déduite du maximum d’une métrique.')

rows = models['resnet18']['per_class']
other = models['vit_tiny']['per_class']
assert len(rows) == len(other) == 10 and sum(row['support'] for row in rows) == 559
y = np.arange(10)
fig, ax = plt.subplots(figsize=(8.1, 5.7), layout='constrained')
for offset, entries, color, label in [(-.17,rows,palette[0],'ResNet18'),(.17,other,palette[1],'ViT-Tiny')]:
    ax.barh(y+offset, [row['f1_reported']*100 for row in entries], .30, color=color, label=label)
ax.set_title('F1 par classe : rapports de test existants', loc='left', pad=40, weight='bold', color='#15354a')
ax.set_yticks(y, [f"{r['class_id']} · {r['class_name']} (n={r['support']})" for r in rows], fontsize=9)
ax.invert_yaxis(); ax.set_xlim(0,100); ax.set_xlabel('F1 (%) ; valeurs du rapport arrondies à deux décimales')
ax.grid(axis='x', color='#e2e8ec', linewidth=.7)
ax.legend(frameon=False, loc='lower center', bbox_to_anchor=(.5,1.01), ncol=2)
save(fig, '10-classification-class-f1', 'F1 par classe : rapports de test existants',
     [models[i]['classification_report_source'] for i in ['resnet18','vit_tiny']],
     {'resnet18': rows, 'vit_tiny': other},
     'Scores TXT déjà arrondis, supports du test groupé. La classe break ne compte que huit exemples ; aucun intervalle de confiance n’a été fabriqué.')

(OUT / 'scientific-figure-manifest.json').write_text(json.dumps({
    'source': 'annexes/scientific-evidence.json', 'source_sha256': hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
    'renderer': 'matplotlib', 'matplotlib_version': matplotlib.__version__,
    'new_training': False, 'new_evaluation': False, 'figures': manifest
}, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
print(json.dumps({'status': 'PASS', 'figures': len(manifest), 'new_evaluation': False}))
