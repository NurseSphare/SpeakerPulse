"""Run against an isolated test server, never against real session data."""
import os, requests, uuid, time
URL=os.getenv('TEST_URL','http://127.0.0.1:8765'); PW=os.environ['TEST_PASSWORD']
a=requests.Session(); b=requests.Session(); c=requests.Session(); outsider=requests.Session()
def post(client,path,data,status=200):
    r=client.post(URL+path,json=data,headers={'Origin':URL},timeout=10);assert r.status_code==status,(r.status_code,r.text);return r.json()
def get(client,path,status=200):
    r=client.get(URL+path,timeout=10);assert r.status_code==status,(r.status_code,r.text);return r
get(outsider,'/api/sessions',401)
post(a,'/api/login',{'password':'wrong'},401);post(a,'/api/login',{'password':PW})
s=post(a,'/api/sessions',{'title':'Smoke test','language':'ar'});sid,code=s['id'],s['code'];base='/api/join/'+code;admin='/api/admin/'+sid;sp='/api/speaker/'+sid
assert get(a,admin+'/qr').headers['content-type']=='image/png'
get(outsider,sp,401)
for client in (b,c):assert get(client,base).json()['session']['id']==sid
assert get(a,admin).json()['stats']['participants']==2
n=str(uuid.uuid4());p={'kind':'comment','body':'Hello','nonce':n};post(b,base+'/submit',p);assert post(b,base+'/submit',p)['duplicate']
for i in range(4):post(b if i%2==0 else c,base+'/submit',{'kind':'question','body':f'Question {i+1}','nonce':str(uuid.uuid4())})
post(c,base+'/submit',{'kind':'emoji','body':'👏','nonce':str(uuid.uuid4())})
x=get(a,sp).json();assert len(x['questions'])==3 and x['stats']['pending']==4 and len(x['slots'])==2
first=x['questions'][0]['id'];post(a,admin+'/answer',{'id':first});y=get(a,sp).json();assert len(y['questions'])==3 and first not in [q['id'] for q in y['questions']] and y['questions'][-1]['body']=='Question 4';assert any(q['status']=='answered' for q in get(b,base).json()['mine'])
post(a,admin+'/answer',{'id':first,'status':'waiting'});assert get(a,sp).json()['questions'][0]['id']==first
s2=post(a,'/api/sessions',{'title':'Isolated session'});assert get(a,'/api/admin/'+s2['id']).json()['stats']['comments']==0
post(a,admin+'/settings',{'upvotes':True,'moderate':True});post(c,base+'/vote',{'id':first});assert get(a,sp).json()['questions'][0]['votes']==1
m=post(c,base+'/submit',{'kind':'comment','body':'Moderate me','nonce':str(uuid.uuid4())});assert m['visibility']=='pending';post(a,admin+'/moderate',{'kind':'comment','id':m['id'],'visibility':'visible'})
assert get(a,admin+'/export?format=xlsx').content.startswith(b'PK');assert b'Question 4' in get(a,admin+'/export?format=csv').content
post(a,admin+'/state',{'state':'paused'});post(b,base+'/submit',{'kind':'comment','body':'Paused','nonce':str(uuid.uuid4())},409);post(a,admin+'/state',{'state':'live'});post(a,admin+'/state',{'state':'ended'});post(a,admin+'/state',{'state':'live'},409)
assert get(a,admin).json()['stats']['comments']==2
print('PASS: authentication, authorization, QR PNG, independent cookie sessions, idempotency, question queue, answer/undo, session isolation, votes, moderation, exports, pause/end.')
