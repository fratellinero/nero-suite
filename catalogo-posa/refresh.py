"""Aggiornamento prudente del catalogo online di Nero Posa."""
import glob, json, os, re, subprocess, sys, tempfile, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, quote, urlsplit
from bs4 import BeautifulSoup
import lxml.html as lh

root_dir = Path(__file__).resolve().parent
warnings = set()
offline = len(sys.argv) == 2
tmp = tempfile.TemporaryDirectory()
os.chdir(sys.argv[1] if offline else tmp.name)

def soup(f):
    return BeautifulSoup(Path(f).read_bytes(), 'lxml')

def get(file, url):
    if offline:
        return Path(file).is_file()
    time.sleep(.45)
    p = subprocess.run(['curl','-fsSL','--proto','=https','--max-redirs','3',
                        '--max-time','45' if file in ('m','mmap') else '24','--max-filesize','14000000',url,'-o',file],
                       capture_output=True)
    if p.returncode or not Path(file).exists() or Path(file).stat().st_size < 1000:
        Path(file).unlink(missing_ok=True)
        warnings.add(file)
        return False
    return True

def discover(prefix, base, pattern, page_pattern=None):
    todo = [(prefix, base)]
    seen = {base}
    links = {}
    while todo and len(seen) <= 80:
        file, url = todo.pop()
        if not get(file, url):
            continue
        for a in soup(file).select('a[href]'):
            href = urljoin(base, a['href'])
            m = re.fullmatch(pattern, href) if pattern else None
            if m:
                links[{'cc':'c','tus':'tu'}.get(prefix,prefix)+'_'+m[1]] = href
            if page_pattern and href not in seen:
                page = re.fullmatch(page_pattern,href)
                if page and int(page[1]) > 1:
                    seen.add(href)
                    todo.append((prefix+page[1],href))
    if prefix=='m':
        sitemap='https://www.marazzi.it/collezioni-sitemap.xml'
        if get('mmap',sitemap):
            for slug in re.findall(r'<loc>https://www[.]marazzi[.]it/collezioni/([a-z0-9-]+)/</loc>',Path('mmap').read_text()):
                links['m_'+slug]=base+slug+'/'
            if len(links)>=140:
                warnings.discard('m')
        if len(links)<140:
            warnings.add('m')
            for shard in root_dir.glob('marazzi[0-9]*.json'):
                for rows in json.loads(shard.read_text()).values():
                    for row in rows:
                        match=re.fullmatch(pattern,row[4])
                        if match:
                            links['m_'+match[1]]=row[4]
    if pattern and not links:
        warnings.add(prefix)
    failures=0
    for f, u in sorted(links.items())[:450]:
        failures=0 if get(f,u) else failures+1
        if failures >= 4:
            warnings.add(prefix)
            break

def collect(key):
    try:
        if key=='m':
            base='https://www.marazzi.it/collezioni/'
            discover('m',base,re.escape(base)+'([a-z0-9-]+)/',re.escape(base)+'page/([0-9]+)/')
        elif key=='cc':
            discover('cc','https://www.cottodeste.it/prodotti',r'https://www\.cottodeste\.it/prodotti/collezione/([a-z0-9-]+)/?')
        elif key=='tus':
            base='https://tuscaniagres.it/collezioni/'
            discover('tus',base,re.escape(base)+'([a-z0-9-]+)/')
        elif key=='nf':
            base='https://www.fissore.com/it/1310-naxos'
            discover(key,base,None,re.escape(base)+r'\?page=([0-9]+)')
        else:
            for tag,kind in [('pf','floor'),('pw','wall')]:
                base='https://store.porcelanosa.com/uk/'+kind+'/tiles'
                discover(tag,base,None,re.escape(base)+r'\?(?:p|page)=([0-9]+)')
    except Exception:
        warnings.add(key)

with ThreadPoolExecutor(5) as pool:
    list(pool.map(collect,['m','cc','tus','nf','p']))
db = {}

def add(b, s, m, w, h, img, url, sku=''):
    s = s.strip().replace('-', ' ').title()
    m = ' '.join(m.split()).title() or 'Base'
    w, h = [float(i.replace(',', '.')) for i in [w, h]]
    if min(w, h) < 1 or max(w, h) > 600:
        return
    img = quote(img, safe=':/%_-.')
    k = (b, s, m, w, h, sku)
    db[k] = [b, s, m, w, h, img, url, sku]
dims = '(\\d+(?:[.,]\\d+)?)\\s*[xX×]\\s*(\\d+(?:[.,]\\d+)?)'
for f in sorted(glob.glob('m_*')):
    try:
        if os.stat(f).st_size < 1000:
            continue
        root = lh.parse(f, lh.HTMLParser(encoding='UTF-8'))
        for a in root.xpath('//div[@class="col-8"]'):
            txt = ' '.join(a.text_content().split())
            match = re.search('(.+?) Formato: ' + dims + '\\s*cm Codice: (\\w+)', txt)
            if not match:
                continue
            name, w, h, sku = match.groups()
            imgs = a.getparent().xpath('.//img[contains(@src,"/collezioni/")]/@src')
            if not imgs:
                continue
            img = imgs[0]
            slug = img.split('/')[-2].lower()
            if not slug.endswith('-' + sku.lower()):
                continue
            series = slug[:-1 - len(sku)]
            if not re.fullmatch('[a-z0-9-]+', series) or not os.path.exists('m_' + series):
                continue
            if name.lower().startswith(series.replace('-', ' ')):
                name = name[len(series):].strip()
            add('Marazzi', series, name, w, h, img, 'https://www.marazzi.it/collezioni/' + series + '/', sku)
    except Exception as exc:
        warnings.add(f)
for f in sorted(glob.glob('c_*')):
    try:
        s = soup(f)
        for a in s.select('#colori .color-tab[data-id]'):
            card = s.select_one('#colori .content-lv-2[data-id="' + a['data-id'] + '"]')
            if not card or not a.img:
                continue
            for size in card.select('.wrap-formati .info-formato .title-prod'):
                match = re.search(dims, size.get_text())
                if match:
                    add('Cotto d’Este', f[2:], a.img.get('alt') or a.get('data-gtm-label'), *match.groups(), urljoin('https://www.cottodeste.it', a.img['src']), 'https://www.cottodeste.it/prodotti/collezione/' + f[2:] + '?c=' + a['data-id'])
    except Exception as exc:
        warnings.add(f)
for f in sorted(glob.glob('p[fw]*')):
    try:
        for a in soup(f).select('img[alt][src*=catalog]'):
            match = re.search('^(.+?)\\s+' + dims, a['alt'])
            if match:
                name, w, h = match.groups()
                series, _, model = name.partition(' ')
                add('Porcelanosa', series, model, w, h, a['src'], 'https://store.porcelanosa.com/uk/' + ('floor' if f.startswith('pf') else 'wall') + '/tiles', a['src'].split('/')[-1].split('_')[0])
    except Exception as exc:
        warnings.add(f)
for f in sorted(glob.glob('nf*')):
    try:
        for a in soup(f).select('article img[alt]'):
            match = re.search('^(.+?)\\s+' + dims, a['alt'].upper().replace('NAXOS ', ''))
            if match:
                name, w, h = match.groups()
                series, _, model = name.partition(' ')
                add('Naxos', series, model, w, h, a['src'], a.find_parent('a')['href'])
    except Exception as exc:
        warnings.add(f)
norm = lambda s: ' '.join(s.lower().split()).strip(' .')
new = {}
for f in sorted(glob.glob('tu_*')):
    try:
        s = soup(f)
        if not s.title:
            continue
        name = s.title.get_text(strip=True).split(' - Tuscania')[0]
        images = {}
        for e in s.body.find_all(string=re.compile('^\\s*sviluppo grafico', re.I)):
            a = next((x for x in e.parents if x.img), None)
            if not a or len(a.select('img')) > 1:
                continue
            label = norm(a.get_text(' ', strip=True)).split('sviluppo grafico')[0].strip()
            src = a.img.get('data-src') or a.img.get('src', '')
            if src.startswith('https://tuscaniagres.it/wp-content/uploads/'):
                images[label] = quote(src, safe=':/%@_-')
        cnt = len(new)
        for g in s.select('.grid-item'):
            cells = [i.get_text(' ', strip=True) for i in g.select('.elementor-widget-container')]
            if len(cells) < 2:
                continue
            m = re.search('(\\d+(?:[.,]\\d+)?)\\s*[xX×]\\s*(\\d+(?:[.,]\\d+)?)\\s*cm(.*)', cells[0], re.I)
            if not m:
                continue
            w, h = [float(v.replace(',', '.')) for v in m.groups()[:2]]
            finish = m[3].strip().upper()
            if 'FP2' in finish and 'FP2' not in name.upper():
                continue
            for c in cells[1].split(','):
                key = norm(c)
                if not key:
                    continue
                if key not in images and f in ['tu_ceppo-di-gre', 'tu_ceppo-di-gre-fp2', 'tu_la-leccese', 'tu_le-resine', 'tu_opus-romano', 'tu_san-nicola']:
                    k = re.sub('^gré ', '', key)
                    matches = set((v for a, v in images.items() if a == k or a.endswith(' ' + k)))
                    if len(matches) == 1:
                        images[key] = matches.pop()
                if key not in images:
                    continue
                model = key.title() + (' · ' + finish if finish else '')
                new[name, model, w, h] = ['Tuscania Ceramiche', name, model, w, h, images[key], 'https://tuscaniagres.it/collezioni/' + f[3:] + '/', '']
        if len(new) == cnt:
            warnings.add(f)
    except Exception as exc:
        warnings.add(f)
# Keep the existing shard names stable for older clients and cached indexes.
def load(name):
    assert re.fullmatch('[a-z]+[0-9]*', name)
    return json.loads((root_dir/(name+'.json')).read_text(encoding='utf-8'))

def dump(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))+'\n'

def key(r):
    return (r[0],r[1],r[2],r[5])

hosts = {
 'Tuscania Ceramiche': ('tuscaniagres.it','tuscaniagres.it','tuscania'),
 'Cotto d’Este': ('www.cottodeste.it','www.cottodeste.it','cotto'),
 'Marazzi': ('www.marazzi.it','www.marazzi.it','marazzi'),
 'Naxos': ('www.fissore.com','www.fissore.com','naxos'),
 'Porcelanosa': ('media-prod.porcelanosa.com','store.porcelanosa.com','porcelanosa')
}
def valid(b,r):
    return (len(r)==6 and 1<=r[1]<=600 and 1<=r[2]<=600 and 0<len(r[0])<160
            and all(u.startswith('https://'+host+'/') and not re.search(r'[\s\\]',u)
                    for u,host in zip(r[3:5],hosts[b][:2])))
def image_ok(url):
    if offline:
        return True
    p=subprocess.run(['curl','-fsSL','--proto','=https','--max-time','20',
                      '--max-filesize','16000000',url],capture_output=True)
    data=p.stdout
    return (not p.returncode and len(data)>500 and
            (data.startswith((b'\xff\xd8',b'\x89PNG')) or data[8:12]==b'WEBP'
             or (data[4:8]==b'ftyp' and b'avif' in data[8:56])))

index=load('index')
assert set(index)==set(hosts)
chunks={f:load(f) for group in index.values() for f,count in group.values()}
found={b:{} for b in hosts}
for b,series,*row in list(db.values())+list(new.values()):
    if valid(b,row) and 0<len(series)<120 and not series.startswith(('=','@','+','-')):
        found[b].setdefault(series,{})[key(row)]=row
known={r[3] for group in chunks.values() for series in group.values() for r in series}
summary=['# Nero Posa · verifica fornitori','']
notes=[]
errors=[]
for b,group in index.items():
    incoming=found[b]
    previous=sum(n for f,n in group.values())
    total=sum(map(len,incoming.values()))
    missing=sorted(set(group)-set(incoming))
    if total < previous*.70 or total > previous*2 or len(missing)>len(group)*.30:
        errors.append(b+' · rilevamento incompleto, mantenuto il catalogo precedente')
        continue
    for series in missing:
        notes.append(b+' · '+series)
    count=changes=0
    additions=[]
    for series,rows in incoming.items():
        f,n=group.get(series,(None,0))
        old=chunks[f][series] if f else []
        assert len(old)==n
        existing={key(r):r for r in old}
        for k,r in rows.items():
            if existing.get(k)!=r:
                additions.append((series,r))
    urls=sorted({r[3] for _,r in additions}-known)
    with ThreadPoolExecutor(3) as pool:
        ok=dict(zip(urls,pool.map(image_ok,urls)))
    for series,r in additions:
        if not ok.get(r[3],True):
            errors.append(b+' · campione non verificato per '+series)
            continue
        if series not in group:
            prefix=hosts[b][2]
            i=1
            while prefix+str(i) in chunks and len(dump(chunks[prefix+str(i)]))>30000:
                i+=1
            f=prefix+str(i)
            chunks.setdefault(f,{})[series]=[]
            group[series]=[f,0]
            summary.append('Nuova serie · '+b+' · '+series)
        f,n=group[series]
        rows=chunks[f][series]
        pos=next((i for i,v in enumerate(rows) if key(v)==key(r)),None)
        if pos is None:
            rows.append(r)
            group[series][1]+=1
            count+=1
        else:
            rows[pos]=r
            changes+=1
    summary.append(f'- {b} · {total} varianti rilevate, {count} aggiunte, {changes} aggiornate')
    index[b]=dict(sorted(group.items()))
for b,group in index.items():
    for series,(f,n) in group.items():
        rows=chunks[f][series]
        assert n==len(rows)>0 and all(valid(b,r) for r in rows)
        assert len(set(map(key,rows)))==n and len(dump(chunks[f]).encode())<480000
for name,data in {**chunks,'index':index}.items():
    (root_dir/(name+'.json')).write_text(dump(data),encoding='utf-8')
if notes:
    summary+=['','## Serie assenti dalle fonti, da verificare prima di considerarle fuori produzione']+['- '+v for v in notes]
if warnings:
    errors.append('Pagine non lette o senza dati · '+', '.join(sorted(warnings)[:30]))
if errors:
    summary+=['','## Controlli necessari']+['- '+v for v in sorted(set(errors))[:60]]
report='\n'.join(summary)+'\n'
print(report)
if os.getenv('GITHUB_STEP_SUMMARY'):
    with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf-8') as fp:
        fp.write(report)
(root_dir/'stato.md').write_text(report,encoding='utf-8')
if not any(found.values()):
    sys.exit('Nessuna fonte disponibile')
