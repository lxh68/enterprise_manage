"""Re-fetch public series/model menus and inspect PDF-only gaps. Never writes business prices."""
import argparse,csv,hashlib,json,re,threading,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urljoin,urlsplit,urlunsplit,parse_qs,quote
import requests
from bs4 import BeautifulSoup

HOSTS={'www.meanwell.com.cn','www.meanwell.com'}
local=threading.local()
def digest(raw):return hashlib.sha256(raw).hexdigest()
def tidy(node):return node.get_text(' ',strip=True) if node else ''
def canonical(url):
 p=urlsplit(url);return urlunsplit((p.scheme,p.netloc,'/'+p.path.lstrip('/'),p.query,''))
def save(root,name,data):
 target=root/name;target.parent.mkdir(parents=True,exist_ok=True)
 target.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def fetch(url):
 if not hasattr(local,'session'):
  local.session=requests.Session();local.session.trust_env=False
  local.session.headers['User-Agent']='KULON-Public-Catalog-Check/1.0'
 error=None
 for attempt in range(2):
  try:
   current=canonical(url)
   for redirect in range(5):
    p=urlsplit(current)
    if p.scheme!='https' or p.hostname not in HOSTS:raise ValueError('Unapproved official URL: '+current)
    response=local.session.get(current,timeout=(8,20),allow_redirects=False)
    if response.is_redirect:current=canonical(urljoin(current,response.headers['Location']));continue
    response.raise_for_status();return response.content,current
   raise ValueError('Too many redirects')
  except Exception as exc:
   error=exc
   if isinstance(exc,requests.HTTPError) and exc.response.status_code in (403,404,405):break
   time.sleep(.5)
 raise error

def parse_index(raw,base):
 soup=BeautifulSoup(raw,'html.parser');categories=[];groups=[];products={}
 for section in soup.select('div.list-product'):
  category={'id':section.get('id'),'name':tidy(section.find('h3',recursive=False))};categories.append(category)
  for block in section.find_all('div',class_='list-item',recursive=False):
   image=block.select_one('.pic img');watts=block.select('.txt1 dl.dl-horizontal dd')
   group={'id':block.get('id'),'categoryId':category['id'],'category':category['name'],'series':tidy(block.find('h4')),
     'powerRange':' / '.join(tidy(w) for w in watts),'features':[tidy(x) for x in block.select('.txt1 li')],
     'imageUrl':canonical(urljoin(base,image['src'])) if image and image.get('src') else ''}
   groups.append(group)
   for a in block.select('a[href]'):
    url=urljoin(base,a['href']);parts=urlsplit(url)
    if parts.path.lower()!='/webapp/product/search.aspx':continue
    name=parse_qs(parts.query).get('prod',[''])[0].strip()
    if not name:continue
    p=products.setdefault(name,{'product':name,'url':canonical(url),'groupIds':[],'categories':[],'series':[],'imageUrls':[]})
    for key,value in [('groupIds',group['id']),('categories',category['name']),('series',group['series']),('imageUrls',group['imageUrl'])]:
     if value and value not in p[key]:p[key].append(value)
 return {'source':base,'categories':categories,'groups':groups,'products':list(products.values())}

def parse_detail(raw,product,url):
 soup=BeautifulSoup(raw,'html.parser');documents=[];models=[]
 frame=soup.select_one('iframe.desktop-pdf')
 if not frame:frame=next((f for f in soup.select('iframe[src]') if urlsplit(f['src']).path.lower().endswith('.pdf')),None)
 spec=canonical(urljoin(url,frame['src'])) if frame else ''
 for div in soup.select('div[id^="pdf"]'):
  section=div.get('id','')
  for a in div.select('a[href]'):
   label=tidy(a);link=canonical(urljoin(url,a['href']))
   documents.append({'section':section,'label':label,'url':link})
   if section=='pdf1' and re.fullmatch(r'[A-Za-z][A-Za-z0-9._+()/\- ]{1,100}',label):
    if label not in models:models.append(label)
 return spec,models,documents

def pdf_models(raw,product):
 import pymupdf
 doc=pymupdf.open(stream=raw,filetype='pdf')
 text='\n'.join(p.get_text() for p in doc);doc.close()
 # Only literal full model strings, never synthesize voltage/option combinations.
 prefix=re.match(r'[A-Za-z]+',product)
 if not prefix:return [],text
 prefix=prefix.group().upper()
 pattern=r'(?<![A-Za-z0-9])'+re.escape(prefix)+r'(?:\s*-\s*|(?=[0-9]))[A-Za-z0-9][A-Za-z0-9._+\-]*'
 models=[]
 for m in re.finditer(pattern,text,re.I):
  value=re.sub(r'\s+','',m.group()).rstrip('.,-').upper()
  if not re.search(r'\d',value):continue
  if re.search(r'(?:^|-)(?:SPEC(?:-CN)?|SERIES|REPORT|CERTIFICATE|3D)(?:-|$)',value):continue
  if (m.start() and text[m.start()-1]=='/') or (m.end()<len(text) and text[m.end()]=='/'):continue
  if value not in models:models.append(value)
 return models,text

def inventory(catalog):
 """Separate complete model evidence from PDF candidates and non-model menu labels."""
 models={};reviews=[];invalid=[]
 for p in catalog['products']:
  labels=p.get('explicitModels',[])
  if p.get('localSpecification') and p.get('modelSource')!='report-menu':
   candidates=p.get('modelCandidates',labels);p['modelCandidates']=candidates
   labels=[]
   if p['product'] in {'UDP-200','UDP-300','UDP-400'}:
    expected={p['product']+'-'+v for v in ('4.2','4.6','5')}
    if expected<=set(candidates):labels=sorted(expected);p['modelSource']='specification-confirmed'
   if not labels:p['modelSource']='specification-candidate'
  else:
   bad=[v for v in labels if re.search(r'\.pdf$|-rpt$|_NFC_(?:Android|iOS)$',v,re.I)]
   invalid.extend({'product':p['product'],'label':v,'url':p.get('fetchedUrl',p['url'])} for v in bad)
   labels=[v for v in labels if v not in bad]
  p['explicitModels']=labels
  for label in labels:
   name=label.upper();entry=models.setdefault(name,{'model':name,'products':[],'categories':[],'reportUrls':[],'evidence':[]})
   if p['product'] not in entry['products']:entry['products'].append(p['product'])
   entry['categories']=list(dict.fromkeys(entry['categories']+p['categories']))
   entry['reportUrls']+=[d['url'] for d in p.get('documents',[]) if d['section']=='pdf1' and d['label'].upper()==name]
   entry['evidence'].append({'method':p.get('modelSource'),'url':p.get('specificationUrl') if p.get('modelSource')=='specification-confirmed' else p.get('fetchedUrl',p['url'])})
  if not labels:reviews.append({'product':p['product'],'url':p.get('fetchedUrl',p['url']),'specificationUrl':p.get('specificationUrl',''),'modelCandidates':p.get('modelCandidates',[]),'reason':'Complete models require specification-table review'})
 return list(models.values()),reviews,invalid

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
 root=args.output.resolve();root.mkdir(parents=True,exist_ok=False);manifest=[];failures=[];started=datetime.now(timezone.utc).isoformat()
 candidates=['https://www.meanwell.com.cn/productSeries.aspx','https://www.meanwell.com/productSeries.aspx']
 for source in candidates:
  try:
   raw,actual=fetch(source);catalog=parse_index(raw,actual)
   if len(catalog['products'])<500:raise ValueError('Incomplete series index')
   break
  except Exception as e:failures.append({'stage':'index','url':source,'error':str(e)})
 else:raise RuntimeError('No complete official index fetched')
 (root/'source').mkdir();(root/'source/productSeries.html').write_bytes(raw)
 manifest.append({'kind':'index','requested':source,'url':actual,'sha256':digest(raw),'bytes':len(raw)})
 print('INDEX '+json.dumps({k:len(catalog[k]) for k in ('categories','groups','products')}),flush=True)
 # Probe product host once; use the official global mirror if the CN host rejects product pages.
 host=urlsplit(actual).netloc
 try:fetch(catalog['products'][0]['url'])
 except Exception as e:
  if host=='www.meanwell.com.cn':host='www.meanwell.com';print('PRODUCT_HOST official global mirror',flush=True)
  else:raise
 def detail(p):
  name=p['product'];parts=urlsplit(p['url']);url=urlunsplit(('https',host,parts.path,parts.query,''))
  try:
   data,final=fetch(url)
   if b'iframe' not in data or b'%PDF' in data[:100]:raise ValueError('Unexpected detail page')
   key=re.sub(r'[^A-Za-z0-9_.-]','_',name)+'-'+digest(name.encode())[:8]
   spec,models,documents=parse_detail(data,name,final)
   folder=root/'pages';folder.mkdir(exist_ok=True);(folder/(key+'.html')).write_bytes(data)
   p.update(fetchedUrl=final,localPage='pages/'+key+'.html',specificationUrl=spec,explicitModels=models,documents=documents,modelSource='report-menu',sha256=digest(data))
   return p,{'kind':'page','product':name,'url':final,'sha256':digest(data),'bytes':len(data)}
  except Exception as e:return p,{'kind':'page','product':name,'url':url,'error':str(e)}
 with ThreadPoolExecutor(max_workers=4) as pool:
  futures=[pool.submit(detail,p) for p in catalog['products']]
  for i,f in enumerate(as_completed(futures),1):
   p,entry=f.result();manifest.append(entry)
   if 'error' in entry:failures.append(entry)
   if i%40==0 or i==len(futures):
    progress={'stage':'product-pages','done':i,'total':len(futures),'failures':len(failures)};save(root,'progress.json',progress);print(json.dumps(progress),flush=True)
 save(root,'catalog.json',catalog)
 gaps=[p for p in catalog['products'] if not p.get('explicitModels') and p.get('specificationUrl')]
 print('PDF_ONLY_GAPS '+str(len(gaps)),flush=True)
 def specification(p):
  try:
   data,url=fetch(p['specificationUrl'])
   if not data.startswith(b'%PDF-'):raise ValueError('Unexpected PDF content')
   found,text=pdf_models(data,p['product']);key=Path(p['localPage']).stem
   folder=root/'specifications';folder.mkdir(exist_ok=True);(folder/(key+'.pdf')).write_bytes(data)
   (folder/(key+'.txt')).write_text(text,encoding='utf-8')
   p.update(explicitModels=found,modelSource='specification-candidate' if found else 'needs-specification-review',localSpecification='specifications/'+key+'.pdf')
   return {'kind':'gap-specification','product':p['product'],'url':url,'sha256':digest(data),'bytes':len(data),'models':found}
  except Exception as e:return {'kind':'gap-specification','product':p['product'],'url':p['specificationUrl'],'error':str(e)}
 with ThreadPoolExecutor(max_workers=4) as pool:
  for i,e in enumerate(pool.map(specification,gaps),1):
   manifest.append(e)
   if 'error' in e:failures.append(e)
   if i%10==0 or i==len(gaps):print('GAP_PDFS '+str(i)+'/'+str(len(gaps)),flush=True)
 models,review,invalid=inventory(catalog)
 summary={'startedAt':started,'finishedAt':datetime.now(timezone.utc).isoformat(),'source':actual,'categories':len(catalog['categories']),'groups':len(catalog['groups']),'productPages':len(catalog['products']),'successfulPages':sum('fetchedUrl'in p for p in catalog['products']),'explicitModels':len(models),'pdfOnlyGaps':len(gaps),'unresolvedPages':len(review),'failures':len(failures)}
 summary.update(invalidMenuLabels=len(invalid),parser_sha256=digest(Path(__file__).read_bytes()))
 save(root,'catalog.json',catalog);save(root,'models.json',models);save(root,'review.json',review);save(root,'invalid-menu-labels.json',invalid);save(root,'failures.json',failures);save(root,'manifest.json',{'summary':summary,'files':manifest});save(root,'progress.json',{'stage':'complete',**summary})
 print('COMPLETE '+json.dumps(summary),flush=True)
if __name__=='__main__':main()
