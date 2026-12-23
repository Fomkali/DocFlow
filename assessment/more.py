from run import *
docs.recognize_pages=lambda images:[]
rows=json.loads((base/'truth.json').read_text('utf8'))
for i in (3,10,11,18,22,26):
 for r in rows[i*4:i*4+4]:
  saved=base/(r['file']+'.json')
  if not saved.exists():continue
  d=docs.prepare_document(out/r['file'])
  d.update(json.loads(saved.read_text('utf8')))
  start=time.monotonic()
  try:
   e=extract(d)
   emit('extra.jsonl',dict(file=r['file'],seconds=round(time.monotonic()-start,2),raw=e.model_dump()))
  except Exception as exc:emit('extra.jsonl',dict(file=r['file'],error=str(exc)[:240]))
  print(r['file'],flush=True)
