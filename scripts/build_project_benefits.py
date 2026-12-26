"""Generate public project-page benefits from this repository's committed catalogue."""
import argparse,hashlib,html,json,re,subprocess,importlib,sys,types
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DOMAIN_IDS=['weather','pollen','natural_hazards','civil_protection','security','aviation','space','biological_hazards']
SOURCE_PATHS=['custom_components/weather_router/consumer_capability_map.json','custom_components/weather_router/providers/registry.json','custom_components/weather_router/manifest.json','custom_components/weather_router/dwd_point_catalog.py','custom_components/weather_router/dwd_core/station_data.py']
def source_data():
 assert not subprocess.check_output(['git','diff','--name-only','HEAD','--',*SOURCE_PATHS],cwd=ROOT),'Commit catalogue changes before generating public claims'
 raw=[(ROOT/p).read_bytes() for p in SOURCE_PATHS];caps,registry,manifest=map(json.loads,raw[:3])
 # Import the real additive catalogue without bootstrapping Home Assistant or doing I/O.
 name='_weather_router_catalogue'; package=types.ModuleType(name); package.__path__=[str(ROOT/'custom_components/weather_router')];sys.modules[name]=package
 caps=importlib.import_module(name+'.dwd_point_catalog').merge_map(caps)
 ids=set(caps['public_capabilities']);providers=registry['providers'];domains={d for p in providers for d in p['domains']}
 assert domains==set(DOMAIN_IDS)=={x.split('.')[0] for x in ids}
 assert len(providers)==len({(p['module'],p['class']) for p in providers})
 mapped={x for p in caps['providers'].values() for group in p.values() for x in group};assert mapped==ids
 identity=json.loads((ROOT/'custom_components/weather_router/build_identity.json').read_text())
 pinned=identity.get('source_commit') if identity.get('channel')=='FINAL' else None
 if pinned: assert re.fullmatch(r'[0-9a-f]{40}',pinned)
 sources=[]
 for name,data in zip(SOURCE_PATHS,raw):
  ref=pinned or subprocess.check_output(['git','log','-1','--format=%H','--',name],cwd=ROOT).decode().strip()
  sources.append(dict(path=name,commit=ref,sha256=hashlib.sha256(data).hexdigest(),url='https://github.com/TheDaimos/weather-router-pub/blob/'+ref+'/'+name))
 return dict(version=manifest['version'],providers=len(providers),functions=len(ids),domains=len(domains),per_domain={d:sum(x.startswith(d+'.') for x in ids) for d in DOMAIN_IDS},sources=sources,counting_rule='Unique declared public capability identifiers including the additive DWD point catalogue; multiple provider candidates are not counted again. Registry entries are provider integrations, not unique organisations.',availability='Catalogue registrations, not a guarantee of active data or features in every consumer.')
def amount(n,lang,t):
 if n==1:return t['one']
 if lang=='pl' and n%10 in [2,3,4] and n%100 not in [12,13,14]:return t['few']
 return t['many']
def region(text,key,value,anchor=None):
 begin='<!-- '+key+':START -->';end='<!-- '+key+':END -->';block=begin+'\n'+value+'\n'+end
 if begin in text:return text[:text.index(begin)]+block+text[text.index(end)+len(end):]
 assert anchor and text.count(anchor)==1,key
 return text.replace(anchor,block+'\n'+anchor,1)
def build(check=False):
 d=source_data();copy=json.loads((ROOT/'assets/project-page/benefits-copy.json').read_text(encoding='utf-8'));de=copy['de'];esc=html.escape
 assert set(copy)=={'de','en','fr','es','it','nl','pl'} and all(len(t['rows'])==len(DOMAIN_IDS) for t in copy.values())
 stats='<dl class="benefit-stats" aria-label="WeatherRouter im Überblick">'+''.join('<div class="card"><dt>'+esc(de[k])+'</dt><dd data-benefit-count="'+k+'">'+str(d[k])+'</dd></div>' for k in ['functions','domains','providers'])+'</dl>'
 cards='\n'.join('<article class="card benefit-topic" data-benefit-domain="'+domain+'"><div class="num">'+str(d['per_domain'][domain])+' '+esc(amount(d['per_domain'][domain],'de',de))+'</div><h3>'+esc(de['rows'][i][0])+'</h3><p>'+esc(de['rows'][i][1])+'</p></article>' for i,domain in enumerate(DOMAIN_IDS))
 version=de['version']+' '+d['version']+'.'
 section='<section id="vorteile" aria-labelledby="benefits-title"><div class="shell"><div class="section-head"><div class="eyebrow">'+esc(de['eyebrow'])+'</div><h2 id="benefits-title">'+esc(de['heading'])+'</h2><p>'+esc(de['intro'])+'</p><p class="benefit-example">'+esc(de['example'])+'</p></div><div class="benefit-grid">'+cards+'</div><p class="benefit-availability">'+esc(de['availability'])+'</p><p class="benefit-provenance"><span>'+esc(version)+'</span> <a href="'+d['sources'][0]['url']+'">'+de['catalog']+'</a> · <a href="'+d['sources'][1]['url']+'">'+de['registry']+'</a> · <a href="'+d['sources'][3]['url']+'">DWD</a></p></div></section>'
 translations={}
 for lang,t in copy.items():
  if lang=='de':continue
  tr={de[k]:t[k] for k in ['eyebrow','heading','intro','example','providers','domains','functions','availability','catalog','registry','nav']};tr[version]=t['version']+' '+d['version']+'.';tr['WeatherRouter im Überblick']={'en':'WeatherRouter at a glance','fr':'WeatherRouter en bref','es':'WeatherRouter de un vistazo','it':'WeatherRouter in breve','nl':'WeatherRouter in het kort','pl':'WeatherRouter w skrócie'}[lang]
  for i,domain in enumerate(DOMAIN_IDS):
   n=d['per_domain'][domain];tr[str(n)+' '+amount(n,'de',de)]=str(n)+' '+amount(n,lang,t)
   for source,target in zip(de['rows'][i],t['rows'][i]):tr[source]=target
  translations[lang]=tr
 translation_js='/* Generated project-page copy. Christian Köhler, original creator. */\n'+'globalThis.WeatherRouterBenefitTranslations='+json.dumps(translations,ensure_ascii=False,indent=2)+';\n'
 translation_version=hashlib.sha256(translation_js.encode()).hexdigest()[:12]
 page=(ROOT/'index.html').read_text(encoding='utf-8')
 page=region(page,'PROJECT-BENEFITS-STATS',stats,'      <figure class="hero-card"')
 page=region(page,'PROJECT-BENEFITS',section,'    <section id="idee">')
 if '<a href="#vorteile">' not in page:page=page.replace('<a href="#idee">Idee</a>','<a href="#vorteile">Vorteile</a>\n        <a href="#idee">Idee</a>',1)
 if 'benefits-i18n.js' not in page:page=page.replace('  <script src="assets/project-page/i18n.js', '  <script src="assets/project-page/benefits-i18n.js?v=benefits-20261226" defer></script>\n  <script src="assets/project-page/i18n.js',1)
 page=page.replace('i18n.js?v=20261005-7','i18n.js?v=benefits-20261226')
 page=re.sub(r'benefits-i18n\.js\?v=[^\"]+', 'benefits-i18n.js?v='+translation_version,page)
 readme=(ROOT/'README.md').read_text(encoding='utf-8')
 for pattern in [r'\b\d+(?= registrierte Provider)',r'\b\d+(?= registrierten Provider)',r'\b\d+(?= registered providers)']:
  readme=re.sub(pattern,str(d['providers']),readme)

 # Correct the original provider/domain category mix-up; retain the rest of the README.
 readme=readme.replace('Acht Fachbereiche, darunter DWD, OPERA und NASA.','Quellen wie DWD, OPERA und NASA; mehrere Datenfunktionen je Anbindung.').replace('Eight domains, including DWD, OPERA and NASA.','Sources include DWD, OPERA and NASA, with multiple capabilities per integration.')
 for lang,anchor in [('de','<p align="center">'),('en','### Install with HACS')]:
  t=copy[lang];title='Konkrete Funktionen und Vorteile' if lang=='de' else 'Concrete capabilities and benefits'
  metric=f"**{d['functions']} {t['functions']} · {d['domains']} {t['domains']} · {d['providers']} {t['providers']}**"
  table='| '+t['domains']+' | '+t['functions']+' | '+('Ihr Nutzen' if lang=='de' else 'Your benefit')+' |\n| --- | ---: | --- |\n'+'\n'.join('| '+t['rows'][i][0]+' | '+str(d['per_domain'][dom])+' | '+t['rows'][i][1]+' |' for i,dom in enumerate(DOMAIN_IDS))
  block='### '+title+'\n\n'+metric+'\n\n'+t['example']+'\n\n'+table+'\n\n'+t['availability']+'\n\n'+t['version']+' '+d['version']+'. ['+t['catalog']+']('+d['sources'][0]['url']+') · ['+t['registry']+']('+d['sources'][1]['url']+') · [DWD]('+d['sources'][3]['url']+').\n'
  readme=region(readme,'PROJECT-BENEFITS-'+lang.upper(),block,anchor)
 outputs={ROOT/'index.html':page,ROOT/'README.md':readme,ROOT/'assets/project-page/benefits-catalog.json':json.dumps(d,ensure_ascii=False,indent=2)+'\n',ROOT/'assets/project-page/benefits-i18n.js':translation_js}
 for path,text in outputs.items():
  if check:assert path.read_text(encoding='utf-8')==text,'Regenerate '+str(path)
  else:path.write_text(text,encoding='utf-8',newline='\n')
 print('Verified' if check else 'Generated',d['providers'],'provider integrations,',d['domains'],'domains,',d['functions'],'unique data capabilities; seven languages')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');build(p.parse_args().check)
