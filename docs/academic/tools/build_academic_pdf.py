"""Compile the documented Markdown dossier, with a separate prepare/render stage.

prepare needs markdown-it-py; render needs reportlab/pypdf/Pillow. This split
lets the workstation use existing isolated runtimes without changing the app.
Normal reproduction may install all documentation dependencies in one new venv.
"""
import argparse
import hashlib
import html
import json
import re
import textwrap
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ACADEMIC = ROOT / 'docs/academic'
PRIVATE = ROOT / 'reports/audits/2026-11-23-phase5-evidence/pdf-build'
OUTPUT = ROOT / 'output/pdf/solarvision-ai-dossier-academique.pdf'
SOURCES = [
    'chapters/01-problem-objectives.md', 'chapters/02-state-of-art.md', 'chapters/03-study-protocol.md',
    'chapters/04-datasets-preprocessing.md', 'chapters/05-models-experiments-results.md',
    'chapters/06-software-mlops-architecture.md', 'chapters/07-validation-reproducibility.md',
    '08-demo-defense.md', '09-completion-checklist.md', 'annexes/reproducibility-summary.md',
    'annexes/commands.md', 'annexes/references.md'
]

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def prepare():
    from markdown_it import MarkdownIt
    parser = MarkdownIt('commonmark').enable('table')
    sources = []
    for name in SOURCES:
        path = ACADEMIC / name
        text = path.read_text(encoding='utf-8')
        sources.append({'path': name, 'sha256': digest(path),
                        'tokens': [token.as_dict() for token in parser.parse(text)]})
    figures = []
    for name in ['diagram-render-manifest.json', 'scientific-figure-manifest.json']:
        figures += json.loads((ACADEMIC / 'figures' / name).read_text(encoding='utf-8'))['figures']
    data = {'metadata': json.loads((ACADEMIC / 'annexes/university-metadata.json').read_text(encoding='utf-8')),
            'sources': sources, 'figures': figures, 'reference_commit': 'ae52ff9b5f16ef02943d22b8ddea8b0586954aad'}
    PRIVATE.mkdir(parents=True, exist_ok=True)
    (PRIVATE / 'document-tokens.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': 'PREPARED', 'sources': len(sources), 'figures': len(figures)}))

def render():
    from PIL import Image as PILImage
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, PageBreak,
                                   NextPageTemplate, Table, TableStyle, Image, XPreformatted, HRFlowable)
    from reportlab.platypus.tableofcontents import TableOfContents
    from pypdf import PdfReader
    data = json.loads((PRIVATE / 'document-tokens.json').read_text(encoding='utf-8'))
    for source in data['sources']:
        assert digest(ACADEMIC / source['path']) == source['sha256'], 'Source changed after PDF preparation'

    fonts = Path('C:/Windows/Fonts')
    font_candidates = [
        ('Body', ['arial.ttf', 'DejaVuSans.ttf']), ('BodyBold', ['arialbd.ttf', 'DejaVuSans-Bold.ttf']),
        ('BodyItalic', ['ariali.ttf', 'DejaVuSans-Oblique.ttf']), ('Mono', ['consola.ttf', 'DejaVuSansMono.ttf'])
    ]
    for name, candidates in font_candidates:
        found = next((fonts / candidate for candidate in candidates if (fonts / candidate).is_file()), None)
        if found is None:
            import os
            custom = os.environ.get('SOLARVISION_DOC_FONT_DIR')
            if custom:
                found = next((Path(custom) / candidate for candidate in candidates if (Path(custom) / candidate).is_file()), None)
        if found is None:
            raise RuntimeError('Provide TrueType fonts with SOLARVISION_DOC_FONT_DIR: ' + name)
        pdfmetrics.registerFont(TTFont(name, str(found)))
    pdfmetrics.registerFontFamily('Body', normal='Body', bold='BodyBold', italic='BodyItalic', boldItalic='BodyBold')
    ink, teal = colors.HexColor('#15354a'), colors.HexColor('#147b85')
    light, line = colors.HexColor('#f0f5f7'), colors.HexColor('#d7e2e8')
    styles = {
        'body': ParagraphStyle('body', fontName='Body', fontSize=10, leading=14.2, textColor=ink, spaceAfter=5, splitLongWords=True,allowWidows=0,allowOrphans=0),
        'h1': ParagraphStyle('h1', fontName='BodyBold', fontSize=19, leading=24, textColor=teal, spaceBefore=4, spaceAfter=14, keepWithNext=True),
        'h2': ParagraphStyle('h2', fontName='BodyBold', fontSize=12.2, leading=16, textColor=ink, spaceBefore=10, spaceAfter=6, keepWithNext=True),
        'h3': ParagraphStyle('h3', fontName='BodyBold', fontSize=10.7, leading=14, textColor=ink, spaceBefore=9, spaceAfter=5, keepWithNext=True),
        'small': ParagraphStyle('small', fontName='Body', fontSize=8.4, leading=11.2, textColor=ink, spaceAfter=7, splitLongWords=True),
        'caption': ParagraphStyle('caption', fontName='Body', fontSize=9, leading=12, textColor=ink, spaceAfter=8),
        'table': ParagraphStyle('table', fontName='Body', fontSize=8.4, leading=11.2, textColor=ink, splitLongWords=True, wordWrap='CJK'),
        'th': ParagraphStyle('th', fontName='BodyBold', fontSize=8.4, leading=11.2, textColor=colors.white, splitLongWords=True, wordWrap='CJK'),
        'code': ParagraphStyle('code', fontName='Mono', fontSize=7.7, leading=10.2, textColor=ink, backColor=light, borderPadding=7, spaceAfter=9),
    }
    width, height = A4
    margin = 48
    content_width = width - margin*2
    anchors = {(ACADEMIC / s['path']).resolve(): 'source_' + hashlib.sha1(s['path'].encode()).hexdigest()[:12] for s in data['sources']}
    for figure in data['figures']:
        for suffix in ['.png','.svg']:
            anchors[(ACADEMIC/'figures'/(figure['id']+suffix)).resolve()] = 'figure_' + figure['id']
        for suffix in ['.mmd','.dot']:
            anchors[(ACADEMIC/'diagrams'/(figure['id']+suffix)).resolve()] = 'figure_' + figure['id']

    class Heading(Paragraph):
        pass
    class Dossier(BaseDocTemplate):
        def afterFlowable(self, flowable):
            if isinstance(flowable, Heading):
                key = flowable.anchor
                self.canv.bookmarkPage(key)
                level = flowable.level
                self.canv.addOutlineEntry(flowable.getPlainText(), key, level=level, closed=False)
                if level == 0:
                    self.notify('TOCEntry', (level, flowable.getPlainText(), self.page, key))
    def page_decor(canvas, doc):
        w, h = canvas._pagesize
        canvas.saveState()
        canvas.setStrokeColor(line); canvas.setLineWidth(.6)
        canvas.line(margin, h-33, w-margin, h-33)
        canvas.setFont('Body', 8); canvas.setFillColor(ink)
        canvas.drawString(margin, h-24, 'SOLARVISION AI  |  DOSSIER ACADÉMIQUE ET PROFESSIONNEL')
        canvas.drawRightString(w-margin, h-24, 'Phase 5 - édition du 23 novembre 2026')
        canvas.line(margin, 34, w-margin, 34)
        canvas.drawString(margin, 22, 'Code publié ae52ff9  |  CI validée  |  Kubernetes : postfix-20261121')
        canvas.drawRightString(w-margin, 22, str(doc.page))
        canvas.restoreState()
    portrait_frame = Frame(margin, 46, width-2*margin, height-94, id='portrait-frame', leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)
    lw, lh = landscape(A4)
    landscape_frame = Frame(margin, 46, lw-2*margin, lh-94, id='landscape-frame', leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    doc = Dossier(str(OUTPUT), pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=48,bottomMargin=46,
                  title=data['metadata']['official_project_title'], author='À compléter',
                  subject='Dossier préparatoire fondé sur les preuves existantes ; aucune nouvelle évaluation')
    doc.addPageTemplates([PageTemplate(id='portrait',frames=[portrait_frame],onPage=page_decor,pagesize=A4),
                          PageTemplate(id='landscape',frames=[landscape_frame],onPage=page_decor,pagesize=landscape(A4))])
    heading_count = 0
    def heading(text, level=0, anchor=None):
        nonlocal heading_count
        heading_count += 1
        item = Heading(html.escape(text), styles['h1' if level == 0 else 'h2'])
        item.anchor = anchor or 'heading_' + str(heading_count)
        item.level = min(level, 1)
        return item
    def inline(children, source_path):
        output = []
        opened = []
        for token in children or []:
            kind, content = token['type'], token.get('content','')
            if kind == 'text': output.append(html.escape(content))
            elif kind == 'code_inline': output.append('<font name="Mono">'+html.escape(content)+'</font>')
            elif kind == 'strong_open': output.append('<b>')
            elif kind == 'strong_close': output.append('</b>')
            elif kind == 'em_open': output.append('<i>')
            elif kind == 'em_close': output.append('</i>')
            elif kind == 'softbreak': output.append(' ')
            elif kind == 'hardbreak': output.append('<br/>')
            elif kind == 'link_open':
                attrs = token.get('attrs') or {}
                if isinstance(attrs,list): attrs = dict(attrs)
                target = attrs.get('href','')
                href = target if target.startswith(('https://','http://')) else None
                if not href and not target.startswith('#'):
                    destination = (source_path.parent / target.split('#',1)[0]).resolve()
                    if destination in anchors: href = '#' + anchors[destination]
                if href:
                    output.append('<link href="'+html.escape(href,quote=True)+'" color="#147b85">'); opened.append('</link>')
                else:
                    output.append('<font color="#147b85">'); opened.append('</font>')
            elif kind == 'link_close': output.append(opened.pop() if opened else '')
            elif kind == 'image': output.append(html.escape(content))
            elif kind == 'html_inline': output.append(html.escape(content))
            elif kind == 's_open': output.append('<strike>')
            elif kind == 's_close': output.append('</strike>')
        return ''.join(output)

    def markdown_flows(source):
        tokens = source['tokens']; path = ACADEMIC / source['path']; flows = []; i = 0
        lists = []; pending = None; first_heading = True
        while i < len(tokens):
            token = tokens[i]; kind = token['type']
            if kind == 'heading_open':
                nxt = tokens[i+1]
                level = int(token['tag'][1:])-1
                if level <= 1:
                    flows.append(heading(nxt['content'], level, anchors[path.resolve()] if first_heading else None))
                else: flows.append(Paragraph(inline(nxt.get('children'),path),styles['h3']))
                first_heading=False; i += 3; continue
            if kind in ['bullet_list_open','ordered_list_open']:
                attrs=token.get('attrs') or {}; attrs=dict(attrs) if isinstance(attrs,list) else attrs
                lists.append({'ordered':kind=='ordered_list_open','next':int(attrs.get('start',1))})
            elif kind in ['bullet_list_close','ordered_list_close']:
                lists.pop()
            elif kind == 'list_item_open':
                current=lists[-1]; pending=(str(current['next'])+'.') if current['ordered'] else '•';current['next']+=1
            elif kind == 'paragraph_open':
                nxt=tokens[i+1]; markup=inline(nxt.get('children'),path)
                if pending:
                    list_style=ParagraphStyle('li',parent=styles['body'],leftIndent=14*len(lists),firstLineIndent=-10,spaceAfter=5)
                    flows.append(Paragraph(html.escape(pending)+' '+markup,list_style));pending=None
                else: flows.append(Paragraph(markup or ' ',styles['body']))
                i+=3;continue
            elif kind in ['fence','code_block']:
                if token.get('info','').strip() == 'mermaid':
                    flows.append(Paragraph('Schéma source Mermaid ; voir son rendu dans l’atlas des figures.',styles['small']))
                else:
                    wrapped=[]
                    for raw in token.get('content','').splitlines():
                        wrapped += textwrap.wrap(raw, width=94, replace_whitespace=False, drop_whitespace=False) or ['']
                    flows.append(XPreformatted(html.escape('\n'.join(wrapped)),styles['code']))
            elif kind == 'table_open':
                rows=[];row=[];cell='';j=i+1
                while tokens[j]['type']!='table_close':
                    t=tokens[j]
                    if t['type']=='tr_open':row=[]
                    elif t['type'] in ['th_open','td_open']:cell=''
                    elif t['type']=='inline':cell=inline(t.get('children'),path)
                    elif t['type'] in ['th_close','td_close']:row.append(cell)
                    elif t['type']=='tr_close':rows.append(row)
                    j+=1
                count=max(len(row)for row in rows)
                weights=[]
                for column in range(count):
                    lengths=[len(re.sub('<[^>]+>','',row[column])) for row in rows if column<len(row)]
                    weights.append(max(6,min(30,(sum(lengths)/max(1,len(lengths)))**.62)))
                widths=[content_width*weight/sum(weights) for weight in weights]
                cells=[[Paragraph(value,styles['th' if ri==0 else 'table'])for value in row]for ri,row in enumerate(rows)]
                table=Table(cells,colWidths=widths,repeatRows=1,hAlign='LEFT',spaceBefore=4,spaceAfter=11)
                table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),teal),('VALIGN',(0,0),(-1,-1),'TOP'),
                    ('LINEBELOW',(0,0),(-1,0),.6,teal),('LINEBELOW',(0,1),(-1,-1),.35,line),
                    ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f6f8fa')]),
                    ('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),
                    ('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]))
                flows.append(table);i=j+1;continue
            elif kind=='hr': flows.append(HRFlowable(width='100%',thickness=.5,color=line,spaceBefore=6,spaceAfter=10))
            i+=1
        return flows

    story=[]
    story += [Spacer(1,55), Paragraph('SolarVision AI',ParagraphStyle('cover',fontName='BodyBold',fontSize=35,leading=40,textColor=ink,spaceAfter=16)),
              Paragraph('Inspection intelligente des panneaux photovoltaïques<br/>par Deep Learning et MLOps',ParagraphStyle('subtitle',fontName='Body',fontSize=18,leading=25,textColor=teal)),
              Spacer(1,20),Paragraph('DOSSIER ACADÉMIQUE ET PROFESSIONNEL',styles['h2']),
              Paragraph('Sources rédigées, preuves, figures et scénario de soutenance<br/>Phase 5 - édition du 23 novembre 2026',styles['body']),Spacer(1,25)]
    metadata=data['metadata']
    info=[('Établissement',metadata['institution']),('Diplôme',metadata['degree']),('Auteurs',metadata['authors']),
          ('Encadrant académique',metadata['academic_supervisor']),('Année universitaire',metadata['academic_year']),
          ('Durée de soutenance',metadata['defense_duration'])]
    table=Table([[Paragraph(html.escape(k),styles['table']),Paragraph(html.escape(v),styles['table'])]for k,v in info],colWidths=[155,content_width-155])
    table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BOTTOMPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,0),(-1,-1),8),('LINEBELOW',(0,0),(-1,-1),.4,line)]))
    story += [table,Spacer(1,25),Paragraph('Version préparatoire à adapter au gabarit universitaire. Les noms et validations institutionnelles manquants ne sont pas inventés. Aucun entraînement, publication ou déploiement n’est effectué pour produire ce document.',styles['small']),PageBreak()]
    story += [Paragraph('Repères de version et portée',styles['h1']),
              Paragraph('<b>Code publié :</b> ae52ff9b5f16ef02943d22b8ddea8b0586954aad<br/><b>CI :</b> run 45162795286, tentative 1, quatre jobs SUCCESS.<br/><b>Déploiement :</b> images Kubernetes postfix-20261121 de phase 3.<br/><b>Documents de phase 5 :</b> travaux locaux non committés et non poussés.',styles['body']),
              Paragraph('Les mesures scientifiques sont celles des artefacts existants. La CI utilise des doubles et des images sans poids ; elle ne produit pas de nouvelle accuracy. Les vrais modèles et le stockage ont été vérifiés dans des campagnes locales distinctes.',styles['body']),
              Paragraph('Ce dossier contient sept chapitres scientifiques et techniques, le scénario de soutenance, les informations à compléter, dix figures et les annexes de commandes, traçabilité et références. Les données, checkpoints, bases et audits bruts privés ne sont pas incorporés.',styles['body']),PageBreak()]
    story.append(Paragraph('Sommaire',styles['h1']))
    toc=TableOfContents()
    toc.levelStyles=[ParagraphStyle('toc0',fontName='BodyBold',fontSize=9.8,leading=13.8,textColor=ink,spaceBefore=5,leftIndent=0,firstLineIndent=0),
                     ParagraphStyle('toc1',fontName='Body',fontSize=9,leading=12,textColor=ink,leftIndent=14,firstLineIndent=0)]
    story.append(toc)
    for source in data['sources'][:9]:
        story.append(PageBreak());story.extend(markdown_flows(source))
    for number, figure in enumerate(data['figures'],1):
        image_path=ACADEMIC/'figures'/(figure['id']+'.png')
        with PILImage.open(image_path)as im: iw,ih=im.size
        wide=iw/ih>1.3
        figure_heading=heading(f'Figure {number}. {figure["title"]}',0,'figure_'+figure['id'])
        figure_heading.style=ParagraphStyle('figure-heading',parent=styles['h1'],fontSize=16,leading=20,spaceAfter=10)
        story += [NextPageTemplate('landscape' if wide else 'portrait'),PageBreak(),figure_heading]
        pw,ph=landscape(A4)if wide else A4
        caption=Paragraph(html.escape(figure['caption']),styles['caption'])
        source_caption=Paragraph('Sources : '+html.escape('; '.join(figure['sources'])),styles['small'])
        maxw=pw-margin*2
        reserved=figure_heading.wrap(maxw,ph)[1]+10+10+caption.wrap(maxw,ph)[1]+8+source_caption.wrap(maxw,ph)[1]+7+12
        maxh=ph-94-reserved
        scale=min(maxw/iw,maxh/ih)
        story += [Image(str(image_path),width=iw*scale,height=ih*scale,hAlign='LEFT'),Spacer(1,10),
                  caption,source_caption]
    story += [NextPageTemplate('portrait'),PageBreak()]
    for index,source in enumerate(data['sources'][9:]):
        if index:story.append(PageBreak())
        story.extend(markdown_flows(source))
    doc.multiBuild(story)
    reader=PdfReader(OUTPUT)
    text='\n'.join(page.extract_text() or ''for page in reader.pages)
    for required in ['SolarVision AI','À compléter','170','124','99,47','36,99','559']:
        assert required in text, 'Missing PDF text: '+required
    result={'status':'PDF_BUILT', 'output':str(OUTPUT.relative_to(ROOT)), 'pages':len(reader.pages),
            'sha256':digest(OUTPUT),'bytes':OUTPUT.stat().st_size,
            'created_at_utc':datetime.now(timezone.utc).isoformat(),
            'sources':[{k:s[k]for k in ['path','sha256']}for s in data['sources']],
            'figures':len(data['figures']), 'image_pages':[i+1 for i,p in enumerate(reader.pages)if float(p.mediabox.width)>float(p.mediabox.height)],
            'text_checks_passed':True,'visual_review':'PENDING'}
    (PRIVATE/'pdf-build-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    (PRIVATE/'extracted-text.txt').write_text(text,encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items()if k!='sources'},ensure_ascii=False,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare',action='store_true')
    parser.add_argument('--render',action='store_true')
    args=parser.parse_args()
    if not(args.prepare or args.render):parser.error('Choose --prepare and/or --render')
    if args.prepare:prepare()
    if args.render:render()
