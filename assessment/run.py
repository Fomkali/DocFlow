from pathlib import Path
import sys,time,json,random,os,re,subprocess
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path.cwd()))
import fitz,cv2,numpy as np
from backend import documents as docs
from backend.engine import extract,make_report,date_status
from backend.pages import annotate
from backend.amounts import amount_checks
base=Path(__file__).parent.resolve()
out=base/'samples'
out.mkdir(exist_ok=True)
def save(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=1),'utf8')
def emit(p,x):
 with (base/p).open('a',encoding='utf8') as f:f.write(json.dumps(x,ensure_ascii=False)+'\n')
def sample(k,i):
 kind=['employment','contract','invoice','act'][k]
 n=100+i*4+k
 num=str(3100+n)
 mode=i%3
 variant=i//3
 bad=variant in [1,4,7]
 date=['31.02.2026','31.04.2026','29.02.2025'][variant//3] if bad else f'{n%27+1:02}.{n%12+1:02}.2026'
 firm=['Север','Клён','Атлас','Лира','Маяк','Ладога','Гранит'][n%7]
 job=['архивиста','бухгалтера','водителя','инженера','оператора'][n%5]
 name=['Иванов Павел Олегович','Смирнова Анна Петровна','Лукин Андрей Ильич','Орлова Вера Дмитриевна','Зимин Олег Иванович'][i%5]
 label=['Заявление','Договор оказания услуг','Счёт на оплату','Акт выполненных работ'][k]
 fields={'date':date}
 if k: fields['number']=num
 wrong=k>0 and variant in [2,5,8,9]
 amount=None
 if not k:
  pos=None if variant in (2,5,8,9) else job
  fields.update(applicant=name,position=pos)
  lines=[f'Директору ООО «{firm}»',f'Заявитель: {name}','','Прошу принять меня на работу'+(f' на должность {pos}.' if pos else '.'),'','Место работы: г. Тверь.','Условия работы: полная занятость.']
 else:
  service=['Настройка оборудования','Монтаж освещения','Доставка материалов','Ремонт мебели'][n%4]
  lines=[f'{"Поставщик" if k==2 else "Исполнитель"}: ООО «{firm}»',f'{"Покупатель" if k==2 else "Заказчик"}: ООО «Вектор {n}»','',service+'.']
  if k==1:
   amount=[48000,35000,72000][mode]
   words=(['восемьдесят четыре','пятьдесят три','двадцать семь'] if wrong else ['сорок восемь','тридцать пять','семьдесят две'])[mode]
   lines+=['Срок выполнения работ: 10 рабочих дней.',f'Цена: {amount//1000} 000 ({words} тысяч{"и" if words.endswith(("две","четыре","три")) else ""}) рублей.']
  else:
   price=130+n
   qty=n%6+2
   amount=price*qty+(100 if wrong else 0)
   sep='по' if variant in (5,6) else '×'
   lines+=[f'{qty} шт. {sep} {price} руб. = {amount} руб.',f'Итого: {amount} рублей.', 'Работы приняты в полном объёме.' if k==3 else 'Оплата в течение пяти рабочих дней.']
  if k!=3: fields['amount']=amount
 lines+=['','Подпись _____________________']
 doc=fitz.open()
 page=doc.new_page(width=560,height=530)
 def put(y,t,size,bold=False):
  font=['arial','times','calibri'][variant%3]+('bd' if bold else '')
  length=page.insert_text((38+variant%2*16,y),t,fontname='F'+font,fontfile='C:/Windows/Fonts/'+font.replace('calibribd','calibrib')+'.ttf',fontsize=size,color=(.09,.13,.20))
 put(42,'УЧЕБНЫЙ ОБРАЗЕЦ     /     '+str(n),10)
 put(98,label+(f' № {num}' if k else ''),21,True)
 put(142,'Дата: '+date,15)
 for j,l in enumerate(lines):
  if l:put(194+32*j,l,14+variant%2)
 filename=f'{kind}-{i+1:02}.'+['pdf','png','jpg'][mode]
 path=out/filename
 if mode==0:
  doc.subset_fonts()
  doc.save(path,garbage=4,deflate=True)
 else:
  pic=page.get_pixmap(matrix=fitz.Matrix(1.65,1.65))
  img=np.frombuffer(pic.samples,np.uint8).reshape(pic.height,pic.width,3)[:,:,::-1]
  if mode==2:
   h,w=img.shape[:2]
   m=cv2.getRotationMatrix2D((w/2,h/2),(-1)**variant*(1.5+variant%4),.92)
   img=cv2.warpAffine(img,m,(w,h),borderValue=(240,240,240))
   img=cv2.GaussianBlur(img,(5,5),1.05)
   img=(img*np.linspace(.58,.99,w)[None,:,None]).astype('uint8')
  path.write_bytes(cv2.imencode(path.suffix,img,[cv2.IMWRITE_JPEG_QUALITY,58])[1].tobytes())
 return dict(file=filename,kind=kind,fields=fields,bad_date=bad,bad_amount=bool(wrong),variant=variant,mode=mode)
def bench():
 rows=[sample(k,i) for i in range(30) for k in range(4)]
 save(base/'truth.json',rows)
 print('Generated',len(rows),flush=True)
 original=docs.recognize_pages
 docs.recognize_pages=lambda images:[]
 prepared={}
 def run_model(r,d):
  start=time.monotonic()
  try:
   e=extract(d)
   emit('models.jsonl',dict(file=r['file'],seconds=round(time.monotonic()-start,2),raw=e.model_dump()))
  except Exception as exc:emit('models.jsonl',dict(file=r['file'],error=str(exc)[:240]))
 selected=[0,5,13,7,17,27]
 with ThreadPoolExecutor(1) as pool:
  for a in range(0,120,24):
   group=rows[a:a+24]
   for r in group:prepared[r['file']]=docs.prepare_document(out/r['file'])
   scanned=[prepared[r['file']] for r in group if r['mode']]
   results=original([d['images'][0] for d in scanned])
   for d,words in zip(scanned,results):
    d['layout'][0]['words']=words
    d['page_ocr'][0]=d['ocr_text']='\n'.join(w[0] for w in words)
    d['ocr_engine']=docs.PADDLE_LABEL
   for r in group:
    d=prepared[r['file']]
    save(base/(r['file']+'.json'),{k:v for k,v in d.items() if k!='images'})
    t=' '.join(w[0] for w in d['layout'][0]['words'])
    dates=re.findall(r'(?<!\d)\d{1,2}[./-]\d{1,2}[./-]\d{4}(?!\d)',t)
    emit('rules.jsonl',dict(file=r['file'],dates=dates,issues=[v for v in dates if date_status(v)[0]=='issue'],sums=[c['status'] for c in amount_checks(d['layout'])]))
    if (int(r['file'].split('-')[1].split('.')[0])-1) in selected:pool.submit(run_model,r,d)
   print('Processed',a+24,flush=True)
if __name__=='__main__':
 if 'worker' in sys.argv:bench()
 else:
  p=subprocess.Popen([sys.executable,'-u',__file__,'worker'])
  try:p.wait(timeout=1420)
  except subprocess.TimeoutExpired:subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'])


