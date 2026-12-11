import os, sqlite3, secrets, hashlib, hmac, time, json, csv, io, re, asyncio
from contextlib import contextmanager
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
import qrcode
from PIL import Image, ImageDraw, ImageFont
from openpyxl import Workbook

ROOT=Path(__file__).parent
DB=os.getenv('DATABASE_PATH',str(ROOT/'data'/'speakerpulse.db'))
ORIGIN=os.getenv('PUBLIC_ORIGIN','').rstrip('/')
PASSWORD=os.getenv('ADMIN_PASSWORD','')
PROD=os.getenv('PRODUCTION','0')=='1'
if PROD and (not ORIGIN.startswith('https://') or len(PASSWORD)<12):
    raise RuntimeError('Production requires HTTPS PUBLIC_ORIGIN and ADMIN_PASSWORD of at least 12 characters.')
DEFAULT=dict(language='en',theme='light',mode='map',duration=5,max_bubbles=7,repeat=True,aggregate=False,emojis=True,animation=True,submissions=True,questions=True,upvotes=False,order='fifo',nicknames=False,moderate=False,filter_words='',text_size=100,speed=100,catchup=False)
AR=['ممتاز','شرح واضح','وضح أكثر','أعد آخر نقطة','معلومة مهمة','هل ممكن مثال؟','الشرح سريع','الشرح بطيء','استفدت كثيرًا','أتفق','لا أتفق','فكرة رائعة']
EN=['Excellent','Very clear','Great point','Need clarification','Need an example','Too fast','Too slow','Repeat please','Very helpful','I agree','I disagree','Interesting']
EMOJI='👏 👍 ❤️ 😍 💡 🤔 😮 😕 🔥 🎉 🙌 ⭐'.split()
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
Path(DB).parent.mkdir(parents=True,exist_ok=True)
@contextmanager
def db(write=False):
    c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA busy_timeout=10000')
    try:
        if write:c.execute('BEGIN IMMEDIATE')
        yield c
        c.commit()
    except: c.rollback(); raise
    finally:c.close()
with db() as c:
    c.execute('PRAGMA journal_mode=WAL')
    c.executescript('''
    CREATE TABLE IF NOT EXISTS administrators(id TEXT PRIMARY KEY, name TEXT NOT NULL);
    INSERT OR IGNORE INTO administrators VALUES('admin','Administrator');
    CREATE TABLE IF NOT EXISTS auth(token TEXT PRIMARY KEY,expires REAL,admin_id TEXT REFERENCES administrators(id));
    CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,code TEXT UNIQUE,title TEXT,speaker TEXT,event TEXT,state TEXT,settings TEXT,created REAL,revision INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS participants(session_id TEXT REFERENCES sessions(id),id TEXT,last_seen REAL,nickname TEXT DEFAULT '',PRIMARY KEY(session_id,id));
    CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY AUTOINCREMENT,session_id TEXT REFERENCES sessions(id),participant TEXT,nonce TEXT,kind TEXT,body TEXT,created REAL,visibility TEXT,shown INTEGER DEFAULT 0,last_shown REAL DEFAULT 0,UNIQUE(session_id,participant,nonce));
    CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY AUTOINCREMENT,session_id TEXT REFERENCES sessions(id),participant TEXT,nonce TEXT,body TEXT,created REAL,status TEXT DEFAULT 'waiting',visibility TEXT,UNIQUE(session_id,participant,nonce));
    CREATE TABLE IF NOT EXISTS votes(question_id INTEGER REFERENCES questions(id),participant TEXT,PRIMARY KEY(question_id,participant));
    CREATE TABLE IF NOT EXISTS slots(session_id TEXT REFERENCES sessions(id),slot INTEGER,comment_id INTEGER REFERENCES comments(id),started REAL,expires REAL,PRIMARY KEY(session_id,slot));
    CREATE TABLE IF NOT EXISTS display_history(id INTEGER PRIMARY KEY AUTOINCREMENT,session_id TEXT,comment_id INTEGER,started REAL);
    CREATE TABLE IF NOT EXISTS rate_limits(key TEXT PRIMARY KEY,window REAL,count INTEGER);
    CREATE INDEX IF NOT EXISTS comments_queue ON comments(session_id,visibility,shown,last_shown,id);
    CREATE INDEX IF NOT EXISTS comments_time ON comments(session_id,created);
    CREATE INDEX IF NOT EXISTS question_queue ON questions(session_id,visibility,status,id);
    CREATE INDEX IF NOT EXISTS participants_seen ON participants(session_id,last_seen);
    ''')

def now():return time.time()
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def fail(status,msg):raise HTTPException(status,msg)
def row(x):return dict(x) if x else None
def session(c,key,code=False):
    s=c.execute('SELECT * FROM sessions WHERE '+('code' if code else 'id')+'=?',(key.upper() if code else key,)).fetchone()
    if not s:fail(404,'Session not found. Check the session code or link.')
    d=dict(s);d['settings']={**DEFAULT,**json.loads(d['settings'])};return d
def touch(c,sid):c.execute('UPDATE sessions SET revision=revision+1 WHERE id=?',(sid,))
def auth(r,c=None):
    t=r.cookies.get('sp_admin','');
    if not t:return False
    if c is not None:return bool(c.execute('SELECT 1 FROM auth WHERE token=? AND expires>?',(digest(t),now())).fetchone())
    with db() as con:return auth(r,con)
def require(r,c=None):
    if not auth(r,c):fail(401,'Administrator sign-in required.')
def cookie(response,name,value,age):response.set_cookie(name,value,max_age=age,httponly=True,secure=PROD or ORIGIN.startswith('https://'),samesite='strict',path='/')
def participant(r):
    t=r.cookies.get('sp_participant','');return digest(t) if re.fullmatch(r'[A-Za-z0-9_-]{30,100}',t) else None
def rate(c,key,limit,period):
    t=now();x=c.execute('SELECT * FROM rate_limits WHERE key=?',(key,)).fetchone();n=(x['count']+1 if x and t-x['window']<period else 1);w=x['window'] if x and t-x['window']<period else t
    if n>limit:fail(429,'Too many requests. Please wait briefly and try again.')
    c.execute('INSERT INTO rate_limits VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET window=excluded.window,count=excluded.count',(key,w,n))
def clean(v,n=500,required=True):
    if not isinstance(v,str):fail(400,'Text is required.')
    v=v.strip()
    if len(v)>n or (required and not v):fail(400,f'Enter text of 1–{n} characters.')
    return v
async def body(r):
    try:
        x=await r.json()
        if not isinstance(x,dict):raise ValueError()
        return x
    except:fail(400,'Invalid request data.')
def public(s):return {k:s[k] for k in ['id','code','title','speaker','event','state','settings','revision']}
def count(c,sql,args):return c.execute(sql,args).fetchone()[0]
def stats(c,sid):
    return dict(comments=count(c,"SELECT count(*) FROM comments WHERE session_id=? AND kind='comment'",(sid,)),reactions=count(c,"SELECT count(*) FROM comments WHERE session_id=? AND kind!='comment'",(sid,)),participants=count(c,'SELECT count(*) FROM participants WHERE session_id=?',(sid,)),connected=count(c,'SELECT count(*) FROM participants WHERE session_id=? AND last_seen>?',(sid,now()-35)),pending=count(c,"SELECT count(*) FROM questions WHERE session_id=? AND visibility='visible' AND status='waiting'",(sid,)),answered=count(c,"SELECT count(*) FROM questions WHERE session_id=? AND status='answered'",(sid,)),unseen=count(c,"SELECT count(*) FROM comments WHERE session_id=? AND visibility='visible' AND shown=0",(sid,)))
def question_rows(c,sid,where='',args=(),order='q.id',limit=100,offset=0):
    return [dict(x) for x in c.execute(f'SELECT q.*, (SELECT count(*) FROM votes v WHERE v.question_id=q.id) votes FROM questions q WHERE q.session_id=? {where} ORDER BY {order} LIMIT ? OFFSET ?', (sid,*args,limit,offset))]
def no_private(q):return {k:v for k,v in q.items() if k not in ('participant','nonce','session_id')}
@app.middleware('http')
async def safety(r,call_next):
    if r.method in ('POST','PUT','PATCH','DELETE'):
        expected=ORIGIN or str(r.base_url).rstrip('/')
        if r.headers.get('origin')!=expected:return JSONResponse({'detail':'Request origin is not authorized.'},403)
        if int(r.headers.get('content-length','0') or '0')>16384:return JSONResponse({'detail':'Request is too large.'},413)
    try:res=await call_next(r)
    except sqlite3.Error:res=JSONResponse({'detail':'Database temporarily unavailable. Please retry.'},503)
    res.headers['X-Content-Type-Options']='nosniff';res.headers['Referrer-Policy']='same-origin';res.headers['X-Frame-Options']='DENY';res.headers['Cache-Control']='no-store';res.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
    if PROD:res.headers['Strict-Transport-Security']='max-age=31536000'
    return res
@app.get('/health')
def health():
    with db() as c:c.execute('SELECT 1')
    return {'ok':True,'admin_configured':len(PASSWORD)>=12,'public_origin_configured':bool(ORIGIN)}
@app.post('/api/login')
async def login(r:Request):
    x=await body(r);ip=r.client.host if r.client else 'unknown'
    if len(PASSWORD)<12:fail(503,'Administrator password is not configured. Set ADMIN_PASSWORD on the server (at least 12 characters).')
    # Persist failed attempts independently of authentication transaction.
    with db(True) as c:rate(c,'login:'+ip,10,300)
    if not hmac.compare_digest(digest(str(x.get('password',''))),digest(PASSWORD)):fail(401,'Incorrect administrator password.')
    token=secrets.token_urlsafe(32)
    with db(True) as c:
        c.execute('DELETE FROM auth WHERE expires<?',(now(),));c.execute('INSERT INTO auth VALUES(?,?,?)',(digest(token),now()+43200,'admin'))
    res=JSONResponse({'ok':True});cookie(res,'sp_admin',token,43200);return res
@app.post('/api/logout')
def logout(r:Request):
    with db(True) as c:c.execute('DELETE FROM auth WHERE token=?',(digest(r.cookies.get('sp_admin','')),))
    res=JSONResponse({'ok':True});res.delete_cookie('sp_admin');return res
@app.get('/api/sessions')
def sessions(r:Request):
    require(r)
    with db() as c:return [public(session(c,x['id'])) for x in c.execute('SELECT id FROM sessions ORDER BY created DESC')]
@app.post('/api/sessions')
async def create(r:Request):
    require(r);x=await body(r);title=clean(x.get('title',''),150);speaker=clean(x.get('speaker',''),100,False);event=clean(x.get('event',''),100,False);sid=secrets.token_urlsafe(12);code=''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(7));settings={**DEFAULT,'language':'ar' if x.get('language')=='ar' else 'en'}
    with db(True) as c:
        c.execute('INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?,0)',(sid,code,title,speaker,event,'live',json.dumps(settings),now()))
        return public(session(c,sid))
@app.get('/api/admin/{sid}')
def admin(r:Request,sid:str,offset:int=0):
    require(r);offset=max(0,offset)
    with db() as c:
        s=session(c,sid);return {'session':public(s),'stats':stats(c,sid),'comments':[dict(x) for x in c.execute('SELECT * FROM comments WHERE session_id=? ORDER BY id DESC LIMIT 50 OFFSET ?',(sid,offset))],'questions':question_rows(c,sid,order='q.id DESC',limit=50,offset=offset),'top':[dict(x) for x in c.execute("SELECT body,count(*) n FROM comments WHERE session_id=? AND kind!='comment' GROUP BY body ORDER BY n DESC LIMIT 12",(sid,))]}
@app.post('/api/admin/{sid}/settings')
async def settings(r:Request,sid:str):
    require(r);x=await body(r)
    with db(True) as c:
        s=session(c,sid);v=s['settings']
        for k,val in x.items():
            if k not in DEFAULT:continue
            d=DEFAULT[k]
            if isinstance(d,bool) and isinstance(val,bool):v[k]=val
            elif k in ('duration','max_bubbles','text_size','speed') and type(val) in (int,float):
                lo,hi={'duration':(4,7),'max_bubbles':(1,12),'text_size':(75,150),'speed':(50,150)}[k];v[k]=int(max(lo,min(hi,val)))
            elif k in ('language','theme','mode','order') and val in {'language':['ar','en'],'theme':['light','dark'],'mode':['map','floating'],'order':['fifo','votes']}[k]:v[k]=val
            elif k=='filter_words' and isinstance(val,str):v[k]=val[:500]
        c.execute('UPDATE sessions SET settings=? WHERE id=?',(json.dumps(v),sid));touch(c,sid);return v
@app.post('/api/admin/{sid}/state')
async def state(r:Request,sid:str):
    require(r);x=await body(r);v=x.get('state')
    if v not in ('live','paused','ended'):fail(400,'Invalid state.')
    with db(True) as c:
        s=session(c,sid)
        if s['state']=='ended' and v!='ended':fail(409,'Completed sessions cannot accept new submissions.')
        c.execute('UPDATE sessions SET state=? WHERE id=?',(v,sid));touch(c,sid)
    return {'ok':True}
@app.post('/api/admin/{sid}/moderate')
async def moderate(r:Request,sid:str):
    require(r);x=await body(r);table={'comment':'comments','question':'questions'}.get(x.get('kind'));v=x.get('visibility');i=x.get('id')
    if not table or v not in ('visible','hidden','pending') or type(i)!=int:fail(400,'Invalid moderation action.')
    with db(True) as c:
        session(c,sid);c.execute(f'UPDATE {table} SET visibility=? WHERE session_id=? AND id=?',(v,sid,i));touch(c,sid)
    return {'ok':True}
@app.post('/api/admin/{sid}/answer')
async def answer(r:Request,sid:str):
    require(r);x=await body(r);i=x.get('id');v=x.get('status','answered')
    if type(i)!=int or v not in ('answered','waiting'):fail(400,'Invalid question action.')
    with db(True) as c:
        session(c,sid);n=c.execute('UPDATE questions SET status=? WHERE session_id=? AND id=?',(v,sid,i)).rowcount
        if not n:fail(404,'Question not found.')
        touch(c,sid)
    return {'ok':True}
@app.get('/api/join/{code}')
def join(r:Request,code:str):
    token=r.cookies.get('sp_participant','');pid=participant(r)
    if not pid:token=secrets.token_urlsafe(32);pid=digest(token)
    with db(True) as c:
        s=session(c,code,True)
        if s['state']!='ended':c.execute('INSERT INTO participants(session_id,id,last_seen) VALUES(?,?,?) ON CONFLICT(session_id,id) DO UPDATE SET last_seen=excluded.last_seen WHERE last_seen<?',(s['id'],pid,now(),now()-10))
        qs=question_rows(c,s['id'],'AND q.participant=?',(pid,),order='q.id DESC',limit=500)
        voting=question_rows(c,s['id'],"AND q.visibility='visible' AND q.status='waiting'",limit=100) if s['settings']['upvotes'] else []
        votes={x[0] for x in c.execute('SELECT v.question_id FROM votes v JOIN questions q ON q.id=v.question_id WHERE q.session_id=? AND v.participant=?',(s['id'],pid))}
        p=c.execute('SELECT nickname FROM participants WHERE session_id=? AND id=?',(s['id'],pid)).fetchone()
        result={'session':public(s),'mine':[no_private(q) for q in qs],'voting':[{**no_private(q),'voted':q['id'] in votes} for q in voting],'nickname':p[0] if p else ''}
        # Never expose moderation filter configuration publicly.
        result['session']['settings']={k:s['settings'][k] for k in ('language','upvotes','nicknames','submissions')}
    res=JSONResponse(result);cookie(res,'sp_participant',token,86400*30);return res
@app.post('/api/join/{code}/submit')
async def submit(r:Request,code:str):
    x=await body(r);pid=participant(r);kind=x.get('kind');nonce=x.get('nonce','');text=clean(x.get('body',''))
    if not pid:fail(409,'Join the session before submitting.')
    if kind not in ('comment','reaction','emoji','question') or not isinstance(nonce,str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,80}',nonce):fail(400,'Invalid submission.')
    if kind=='reaction' and text not in EN+AR:fail(400,'Invalid reaction.')
    if kind=='emoji' and text not in EMOJI:fail(400,'Invalid emoji.')
    with db(True) as c:
        s=session(c,code,True);sid=s['id'];table='questions' if kind=='question' else 'comments'
        if not c.execute('SELECT 1 FROM participants WHERE session_id=? AND id=?',(sid,pid)).fetchone():fail(409,'Join the session before submitting.')
        old=c.execute(f'SELECT id FROM {table} WHERE session_id=? AND participant=? AND nonce=?',(sid,pid,nonce)).fetchone()
        if old:return {'id':old[0],'duplicate':True}
        if s['state']!='live' or not s['settings']['submissions']:fail(409,'Submissions are currently closed or paused.')
        rate(c,'submit:'+sid+':'+pid,45,60)
        rate(c,'submit-ip:'+sid+':'+(r.client.host if r.client else 'unknown'),1500,60)
        words=[w.strip().casefold() for w in s['settings']['filter_words'].split(',') if w.strip()];vis='pending' if s['settings']['moderate'] else 'visible'
        if any(w in text.casefold() for w in words):vis='pending'
        if kind=='question':cur=c.execute('INSERT INTO questions(session_id,participant,nonce,body,created,visibility) VALUES(?,?,?,?,?,?)',(sid,pid,nonce,text,now(),vis))
        else:cur=c.execute('INSERT INTO comments(session_id,participant,nonce,kind,body,created,visibility) VALUES(?,?,?,?,?,?,?)',(sid,pid,nonce,kind,text,now(),vis))
        touch(c,sid);return {'id':cur.lastrowid,'visibility':vis}
@app.post('/api/join/{code}/nickname')
async def nickname(r:Request,code:str):
    x=await body(r);pid=participant(r);n=clean(x.get('nickname',''),40,False)
    with db(True) as c:
        s=session(c,code,True)
        if not pid or not s['settings']['nicknames']:fail(403,'Nicknames are not enabled.')
        c.execute('UPDATE participants SET nickname=? WHERE session_id=? AND id=?',(n,s['id'],pid))
    return {'ok':True}
@app.post('/api/join/{code}/vote')
async def vote(r:Request,code:str):
    x=await body(r);pid=participant(r);i=x.get('id')
    with db(True) as c:
        s=session(c,code,True)
        if not pid or not s['settings']['upvotes'] or s['state']!='live' or not s['settings']['submissions'] or not c.execute('SELECT 1 FROM participants WHERE session_id=? AND id=?',(s['id'],pid)).fetchone():fail(403,'Voting is not available.')
        if type(i)!=int or not c.execute("SELECT 1 FROM questions WHERE id=? AND session_id=? AND status='waiting' AND visibility='visible'",(i,s['id'])).fetchone():fail(404,'Question unavailable.')
        rate(c,'vote:'+s['id']+':'+pid,45,60);c.execute('INSERT OR IGNORE INTO votes VALUES(?,?)',(i,pid));touch(c,s['id'])
    return {'ok':True}
@app.get('/api/speaker/{sid}')
def speaker(r:Request,sid:str,capacity:int=7):
    require(r);t=now()
    with db(True) as c:
        s=session(c,sid);v=s['settings'];cap=max(1,min(capacity,v['max_bubbles'],12))
        c.execute("DELETE FROM slots WHERE session_id=? AND (comment_id IN (SELECT id FROM comments WHERE session_id=? AND (visibility!='visible' OR (kind='emoji' AND ?=0))))",(sid,sid,int(v['emojis'])))
        if s['state']=='ended':c.execute('DELETE FROM slots WHERE session_id=?',(sid,))
        if s['state']=='live' and v['animation']:
            c.execute('DELETE FROM slots WHERE session_id=? AND (expires<=? OR slot>=?)',(sid,t,cap))
            slots={x['slot'] for x in c.execute('SELECT slot FROM slots WHERE session_id=?',(sid,))}
            for slot in range(cap):
                if slot in slots:continue
                clause="AND kind!='emoji'" if not v['emojis'] else ''
                a=c.execute(f'''SELECT * FROM comments WHERE session_id=? AND visibility='visible' {clause} AND id NOT IN (SELECT comment_id FROM slots WHERE session_id=?) AND (shown=0 OR ?=1) ORDER BY CASE WHEN shown=0 THEN 0 ELSE 1 END,last_shown,id LIMIT 1''',(sid,sid,int(v['repeat']))).fetchone()
                if not a:break
                # Never choose a previously seen item while unseen eligible items are already active and no other unseen is waiting, unless rotation is enabled.
                dur=max(4,min(7,v['duration']+(1 if len(a['body'])>100 else 0)-(1 if v['catchup'] else 0)))
                c.execute('INSERT INTO slots VALUES(?,?,?,?,?)',(sid,slot,a['id'],t,t+dur));c.execute('UPDATE comments SET shown=shown+1,last_shown=? WHERE id=?',(t,a['id']));c.execute('INSERT INTO display_history(session_id,comment_id,started) VALUES(?,?,?)',(sid,a['id'],t))
        items=[dict(a) for a in c.execute('SELECT s.slot,s.started,s.expires,c.id,c.body,c.kind FROM slots s JOIN comments c ON c.id=s.comment_id WHERE s.session_id=? ORDER BY s.slot',(sid,))]
        if v['aggregate']:
            for a in items:
                if a['kind']!='comment':a['count']=count(c,"SELECT count(*) FROM comments WHERE session_id=? AND body=? AND kind=? AND visibility='visible'",(sid,a['body'],a['kind']))
        qs=question_rows(c,sid,"AND q.visibility='visible' AND q.status='waiting'",order='votes DESC,q.id' if v['order']=='votes' and v['upvotes'] else 'q.id',limit=3)
        return {'session':public(s),'stats':stats(c,sid),'slots':items,'questions':[no_private(q) for q in qs],'server_time':t}
@app.get('/api/events/{sid}')
async def events(r:Request,sid:str):
    # Session-scoped change notifications only; private data stays behind authenticated endpoints.
    with db() as c:
        session(c,sid)
        if not auth(r,c):
            pid=participant(r)
            if not pid or not c.execute('SELECT 1 FROM participants WHERE session_id=? AND id=?',(sid,pid)).fetchone():fail(403,'Join required.')
    async def stream():
        last=None;start=now()
        while now()-start<50 and not await r.is_disconnected():
            with db() as c:rev=c.execute('SELECT revision FROM sessions WHERE id=?',(sid,)).fetchone()[0]
            if rev!=last:yield f'event: change\ndata: {rev}\n\n';last=rev
            else:yield ': heartbeat\n\n'
            await asyncio.sleep(1.5)
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'X-Accel-Buffering':'no','Cache-Control':'no-cache'})
def origin(r):return ORIGIN or str(r.base_url).rstrip('/')
@app.get('/api/admin/{sid}/qr')
def qr(r:Request,sid:str,kind:str='audience',card:bool=False):
    require(r)
    with db() as c:s=session(c,sid)
    url=origin(r)+('/speaker/'+sid if kind=='speaker' else '/join/'+s['code']);q=qrcode.QRCode(box_size=12,border=4,error_correction=qrcode.constants.ERROR_CORRECT_M);q.add_data(url);q.make(fit=True);img=q.make_image(fill_color='#102c3c',back_color='white').convert('RGB')
    if card:
        canvas=Image.new('RGB',(1200,1400),'#effaf9');d=ImageDraw.Draw(canvas);font=ImageFont.load_default(size=46);small=ImageFont.load_default(size=30);d.text((600,100),'SpeakerPulse',font=font,fill='#102c3c',anchor='mm');d.text((600,185),'Scan to join the session',font=small,fill='#155e63',anchor='mm');img.thumbnail((900,900));canvas.paste(img,((1200-img.width)//2,250));d.text((600,1220),s['code'],font=font,fill='#102c3c',anchor='mm');img=canvas
    f=io.BytesIO();img.save(f,'PNG');return Response(f.getvalue(),media_type='image/png')
def safe_cell(v):return "'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@','\t','\r')) else v
@app.get('/api/admin/{sid}/export')
def export(r:Request,sid:str,format:str='csv'):
    require(r)
    with db() as c:
        session(c,sid);rows=[['Type','ID','Text','Timestamp UTC','Status','Display count']]
        for x in c.execute('SELECT * FROM comments WHERE session_id=? ORDER BY id',(sid,)):rows.append([x['kind'],x['id'],x['body'],time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime(x['created'])),x['visibility'],x['shown']])
        for x in c.execute('SELECT * FROM questions WHERE session_id=? ORDER BY id',(sid,)):rows.append(['question',x['id'],x['body'],time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime(x['created'])),x['status']+' / '+x['visibility'],''])
    rows=[[safe_cell(v) for v in a] for a in rows]
    if format=='xlsx':
        w=Workbook();ws=w.active;ws.title='Interactions'
        for a in rows:ws.append(a)
        ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
        for col,width in zip('ABCDEF',[18,12,80,25,25,18]):ws.column_dimensions[col].width=width
        b=io.BytesIO();w.save(b);data=b.getvalue();mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';ext='xlsx'
    else:
        f=io.StringIO();csv.writer(f).writerows(rows);data=f.getvalue().encode('utf-8-sig');mime='text/csv';ext='csv'
    return Response(data,media_type=mime,headers={'Content-Disposition':f'attachment; filename="speakerpulse-{sid}.{ext}"'})
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
@app.get('/')
@app.get('/admin/login')
@app.get('/join/{code}')
def page(code:str=''):return FileResponse(ROOT/'static'/'index.html')
@app.get('/admin')
@app.get('/admin/sessions/{sid}')
@app.get('/speaker/{sid}')
def protected(r:Request,sid:str=''):
    if not auth(r):
        from fastapi.responses import RedirectResponse
        return RedirectResponse('/admin/login?next='+r.url.path,303)
    return FileResponse(ROOT/'static'/'index.html')
