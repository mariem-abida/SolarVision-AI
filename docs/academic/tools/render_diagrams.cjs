/* Render repository-authored diagram specs; does not contact any service. */
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const packageRoot = process.env.SOLARVISION_DOC_NODE_MODULES;
const dependency = name => packageRoot ? require(path.join(packageRoot, name)) : require(name);
const { instance } = dependency('@viz-js/viz');
const sharp = dependency('sharp');
const academic = path.resolve(__dirname, '..');
const specPath = path.join(academic, 'diagrams', 'diagram-specifications.json');
const specs = JSON.parse(fs.readFileSync(specPath, 'utf8'));
const figureDir = path.join(academic, 'figures');
fs.mkdirSync(figureDir, {recursive: true});
const styles = {
  data: ['#edf5f7', '#7babb1'], process: ['#f1f4fa', '#869ab9'],
  model: ['#e8f1ef', '#579285'], evidence: ['#f7f3e8', '#b69c57'], comparison: ['#f5f1ec', '#af916f']
};
const quote = value => JSON.stringify(value);
const sha = data => crypto.createHash('sha256').update(data).digest('hex');
(async () => {
  const viz = await instance();
  const outputs = [];
  for (const diagram of specs.diagrams) {
    let dot = 'digraph G {\n  graph [rankdir=TB, bgcolor="white", pad="0.18", nodesep="0.28", ranksep="0.52", fontname="Arial"];\n';
    dot += '  node [shape=box, style="rounded,filled", fontname="Arial", fontsize=13, fontcolor="#10273d", margin="0.16,0.12", penwidth=1];\n';
    dot += '  edge [fontname="Arial", fontsize=10, color="#647b8a", fontcolor="#455b69", arrowsize=0.65, penwidth=1];\n';
    let mermaid = 'flowchart TB\n';
    for (const node of diagram.nodes) {
      const [fill, border] = styles[node.kind];
      dot += `  ${node.id} [label=${quote(node.label)}, fillcolor=${quote(fill)}, color=${quote(border)}];\n`;
      mermaid += `  ${node.id}["${node.label.replaceAll('\n', '<br/>').replaceAll('"', '&quot;')}"]\n`;
    }
    for (const [from, to, label = '', style = 'solid'] of diagram.edges) {
      dot += `  ${from} -> ${to} [label=${quote(label)}, style=${quote(style)}];\n`;
      mermaid += `  ${from} ${style === 'dashed' ? '-.->' : '-->'}${label ? `|"${label}"|` : ''} ${to}\n`;
    }
    dot += '}\n';
    const svg = viz.renderString(dot, {format: 'svg', engine: 'dot'});
    const svgPath = path.join(figureDir, diagram.id + '.svg');
    const pngPath = path.join(figureDir, diagram.id + '.png');
    fs.writeFileSync(svgPath, svg);
    await sharp(Buffer.from(svg), {density: 180}).flatten({background: '#ffffff'}).resize({width: 1800}).png().toFile(pngPath);
    fs.writeFileSync(path.join(academic, 'diagrams', diagram.id + '.dot'), dot);
    fs.writeFileSync(path.join(academic, 'diagrams', diagram.id + '.mmd'), mermaid);
    outputs.push({id: diagram.id, title: diagram.title, caption: diagram.caption,
      sources: diagram.sources, svg_sha256: sha(fs.readFileSync(svgPath)), png_sha256: sha(fs.readFileSync(pngPath)),
      png_dimensions: await sharp(pngPath).metadata().then(({width, height}) => ({width, height}))});
  }
  fs.writeFileSync(path.join(figureDir, 'diagram-render-manifest.json'), JSON.stringify({
    source: 'diagrams/diagram-specifications.json', source_sha256: sha(fs.readFileSync(specPath)),
    graphviz_version: viz.graphvizVersion, renderer: '@viz-js/viz', figures: outputs,
    no_network_or_repository_runtime_operations: true
  }, null, 2) + '\n');
  console.log(JSON.stringify({status: 'PASS', rendered: outputs.length, renderer: viz.graphvizVersion}));
})().catch(error => { console.error(error.message); process.exitCode = 1; });
