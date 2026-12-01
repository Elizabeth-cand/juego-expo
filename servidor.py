import json, time, secrets, socket, threading, webbrowser, random
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
ROOT=Path(__file__).resolve().parent
QUESTIONS=json.loads((ROOT/'preguntas.json').read_text(encoding='utf-8'))
ROOMS={}; LOCK=threading.RLock(); ROUND=60; ANSWER=50; TOTAL=ROUND*len(QUESTIONS)
NAMES=['Legión del Hormigón','Guardianes del Acero','Héroes de los Puentes','Exploradores del Terreno','Maestros del Plano']

def token(): return secrets.token_urlsafe(24)
def fail(msg): raise ValueError(msg)
def state(r, key):
    now=time.monotonic(); start=r['start']; elapsed=max(0,now-start) if start is not None else 0
    ended=start is not None and elapsed>=TOTAL
    idx=min(len(QUESTIONS)-1,int(elapsed//ROUND)); rem=0 if ended else (ROUND-elapsed%ROUND if start is not None else ROUND)
    phase='lobby' if start is None else 'finished' if ended else 'answer' if elapsed%ROUND<ANSWER else 'review'
    q=QUESTIONS[idx]; players=r['players']; me=next((p for p in players if p['key']==key),None); team=me['team'] if me else None
    visible=len(QUESTIONS) if ended else idx+(phase=='review')
    scores=[]
    for t in range((len(players)+1)//2):
        correct=[(j,a) for (j,k),a in r['answers'].items() if k==t and j<visible and a['choice']==QUESTIONS[j]['a']]
        scores.append(dict(id=t,name=NAMES[t],members=[p['name'] for p in players if p['team']==t],score=sum(QUESTIONS[j]['p'] for j,a in correct),speed=round(sum(a['ms'] for j,a in correct)),hits=len(correct)))
    ranked=sorted(scores,key=lambda x:(-x['score'],x['speed'],x['id']))
    winners=[]
    if ended and ranked: winners=[x['id'] for x in ranked if (x['score'],x['speed'])==(ranked[0]['score'],ranked[0]['speed'])]
    a=r['answers'].get((idx,team)); show=phase in ('review','finished')
    question={k:q[k] for k in ('nivel','tema','p','q','o')}; question['img']=q.get('img')
    if show: question.update(a=q['a'],e=q['e'],fuente=q['fuente'])
    # Spectators see the question but not options during answering; no solution before review.
    if team is None and phase=='answer': question['o']=[]
    return dict(code=r['code'],role='host' if key==r['host'] else 'player' if me else 'watch',team=team,phase=phase,round=idx+1,total=len(QUESTIONS),seconds=max(0,int(TOTAL-elapsed+0.999)) if start is not None else TOTAL,roundSeconds=max(0,int(rem+0.999)),answerSeconds=max(0,int(rem-10+0.999)) if phase=='answer' else 0,teams=ranked,question=question if start is not None else None,submitted=a['choice'] if a else None,players=len(players),winners=winners)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw): super().__init__(*a,directory=str(ROOT),**kw)
    def log_message(self,*a): pass
    def reply(self,obj,status=200):
        b=json.dumps(obj,ensure_ascii=False).encode(); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u=urlparse(self.path)
        if u.path=='/api/state':
            args=parse_qs(u.query); code=args.get('code',[''])[0].upper(); key=args.get('key',[''])[0]
            with LOCK:
                r=ROOMS.get(code)
                if not r: return self.reply({'error':'Sala no encontrada.'},404)
                return self.reply(state(r,key))
        if u.path=='/' or u.path=='/index.html' or u.path in ['/assets/madera.png','/assets/hormigon.png','/assets/warrior0.svg','/assets/warrior1.svg','/assets/warrior2.svg','/assets/warrior3.svg','/assets/warrior4.svg']:
            return super().do_GET()
        self.send_error(404)
    def do_POST(self):
        try:
            if int(self.headers.get('Content-Length','0'))>4096: fail('Solicitud demasiado grande.')
            d=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0')))); action=urlparse(self.path).path
            with LOCK:
                if action=='/api/create':
                    code=''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(5))
                    while code in ROOMS: code=''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(5))
                    host=token(); ROOMS[code]=dict(code=code,host=host,players=[],start=None,answers={}); return self.reply(dict(code=code,key=host))
                r=ROOMS.get(str(d.get('code','')).upper()); key=d.get('key','');
                if r is None: fail('Sala no encontrada.')
                if action=='/api/join':
                    if r['start'] is not None: fail('La carrera ya comenzó.')
                    if len(r['players'])>=10: fail('La sala está llena (10 jugadores).')
                    name=str(d.get('name','')).strip()[:32]
                    if not name: fail('Escribe tu nombre o apodo.')
                    k=token(); r['players'].append(dict(name=name,key=k,team=len(r['players'])//2)); return self.reply(dict(code=r['code'],key=k))
                if action=='/api/start':
                    if key!=r['host']: fail('Solo el anfitrión puede iniciar.')
                    if r['start'] is not None: fail('La carrera ya comenzó.')
                    if len(r['players'])<2 or len(r['players'])%2: fail('Se necesitan entre 2 y 10 jugadores en parejas completas.')
                    r['start']=time.monotonic(); return self.reply({'ok':True})
                if action=='/api/answer':
                    p=next((p for p in r['players'] if p['key']==key),None)
                    if p is None: fail('Solo los jugadores pueden responder.')
                    s=state(r,key); idx=s['round']-1
                    if s['phase']!='answer' or d.get('round')!=idx+1: fail('El tiempo de esta pregunta terminó.')
                    choice=d.get('choice'); k=(idx,p['team'])
                    if type(choice) is not int or choice not in range(4): fail('Opción inválida.')
                    if k in r['answers']: fail('Tu pareja ya respondió.')
                    r['answers'][k]=dict(choice=choice,ms=int((time.monotonic()-r['start']-ROUND*idx)*1000)); return self.reply({'ok':True})
                fail('Acción desconocida.')
        except (ValueError,TypeError,KeyError,AttributeError) as e: self.reply({'error':str(e)},400)

def main():
    ip='127.0.0.1'
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s: s.connect(('192.0.2.1',80)); ip=s.getsockname()[0]
    except OSError: pass
    server=ThreadingHTTPServer(('0.0.0.0',8765),Handler)
    print('\nRETO ESTRUCTURAL • ARCADE\nDocente: http://localhost:8765\nEstudiantes (misma red): http://'+ip+':8765\nNo cierres esta ventana durante el juego.\n',flush=True)
    webbrowser.open('http://localhost:8765'); server.serve_forever()
if __name__=='__main__': main()
