from pathlib import Path
from collections import Counter
import sys,json,csv,re,statistics
sys.path.insert(0,str(Path.cwd()))
from backend.engine import DocumentExtraction,make_report
from backend.pages import annotate
from backend.amounts import amount_checks
base=Path(__file__).parent.resolve()
def read(name):return [json.loads(s) for s in (base/name).read_text('utf8').splitlines() if s]
truth={r['file']:r for r in json.loads((base/'truth.json').read_text('utf8'))}
models={r['file']:r for r in read('models.jsonl')+read('extra.jsonl')}
def norm(s):return re.sub(r'[^а-яa-z0-9]','',str(s or '').lower().replace('ё','е'))
results=[]
counts=Counter()
for r in read('rules.jsonl'):
 f=r['file']
 t=truth[f]
 d=json.loads((base/(f+'.json')).read_text('utf8'))
 hits=[v['status'] for v in amount_checks(d['layout'])]
 row=[f,t['kind'],t['fields']['date'],','.join(r['dates']),int(t['bad_date']),int(bool(r['issues'])),int(t['bad_amount']) if t['kind']!='employment' else '',','.join(r['sums']),','.join(hits)]
 counts['read']+=1
 counts['exact_date']+=t['fields']['date'] in r['dates']
 counts['bad_date']+=t['bad_date']
 counts['date_tp']+=bool(r['issues']) and t['bad_date']
 counts['date_fp']+=bool(r['issues']) and not t['bad_date']
 if t['kind']!='employment':
  counts['bad_sum']+=t['bad_amount']
  for key,status in [('old',r['sums']),('new',hits)]:
   counts[key+'_tp']+='issue' in status and t['bad_amount']
   counts[key+'_fp']+='issue' in status and not t['bad_amount']
   counts[key+'_read']+=bool(status)
   if 'issue' not in status and t['bad_amount'] and key=='new':print('Miss',f,d['ocr_text'][-180:])
 if f in models and 'raw' in models[f]:
  m=models[f]
  e=DocumentExtraction.model_validate(m['raw'])
  report=make_report(e,d)
  old=report['summary']['ok']
  annotate(report,d['layout'])
  counts['old_ok']+=old
  counts['downgraded']+=old-report['summary']['ok']
  counts['model']+=1
  counts['type_ok']+=e.document_type==t['kind']
  matches=0
  for key,value in t['fields'].items():
   got=m['raw']['fields'].get(key,{}).get('value')
   if key=='amount':match=bool(re.search(r'(?<!\d)'+str(value)+r'(?!\d)',re.sub(r'\s','',str(got))))
   else:match=norm(value)==norm(got)
   matches+=match
   if not match:print('Field',f,key,value,got)
   counts['matches']+=match
   counts['fields']+=1
  row.extend([e.document_type,matches,len(t['fields']),m['seconds'],old-report['summary']['ok']])
 else:row.extend(['']*5)
 results.append(row)
with (base/'results.csv').open('w',encoding='utf-8-sig',newline='') as fp:
 w=csv.writer(fp,delimiter=';')
 w.writerow('Файл;Тип;Дата в эталоне;Прочитано;Ошибка даты в эталоне;Сигнал даты;Ошибка суммы в эталоне;Сумма до;Сумма после;Тип Qwen;Совпадения;Полей в выборке;Секунды Qwen;Переведено на сверку'.split(';'))
 w.writerows(results)
print(counts)
print('Models',Counter((m['file'].split('-')[0],m['file'].split('.')[-1]) for m in models.values()),'errors',sum('error'in m for m in models.values()))
for ext in ['pdf','png','jpg']:
 rows=[r for r in results if r[0].endswith(ext)]
 print(ext,len(rows),sum(r[2]==r[3] for r in rows),sum(r[6]==1 for r in rows),sum(r[6]==1 and 'issue' in r[8] for r in rows),sum(r[10] or 0 for r in rows),sum(r[11] or 0 for r in rows))

