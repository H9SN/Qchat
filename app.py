#!/usr/bin/env python3
# Qchat Network - app.py (with index.html + logo.svg in the same folder). Python 3.8+ stdlib only. Run: python app.py  (port 5001, LAN only)
import os,sys,json,time,hmac,hashlib,base64,struct,secrets,sqlite3,ssl,ipaddress,queue,threading,subprocess,re,mimetypes,socket
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlparse,parse_qs,quote,unquote
BASE=os.path.dirname(os.path.abspath(__file__));DB=os.path.join(BASE,'qchat.db');UP=os.path.join(BASE,'uploads');CRT=os.path.join(BASE,'qchat.crt');KEY=os.path.join(BASE,'qchat.key')
PORT=5001;MAXF=4<<30;TLS=False;os.makedirs(UP,exist_ok=True)
def q(sql,a=(),one=False):
    c=sqlite3.connect(DB,timeout=30);c.row_factory=sqlite3.Row
    try:
        cur=c.execute(sql,a);c.commit()
        if sql[:6].lower()=='insert':return cur.lastrowid
        return cur.fetchone() if one else cur.fetchall()
    finally:c.close()
def init():
    for s in('create table if not exists users(id integer primary key,email text unique collate nocase,username text unique collate nocase,salt text,pw text,totp text,totp_on integer default 0,ts real)',
    'create table if not exists sessions(th text primary key,uid integer,exp real)',
    'create table if not exists messages(id integer primary key,s integer,r integer,body text,fid text,fname text,mime text,size integer,ts real)',
    'create index if not exists mi on messages(s,r)','create table if not exists settings(uid integer primary key,data text)','create table if not exists stickers(id integer primary key,uid integer,fid text,ts real)'):q(s)
th=lambda t:hashlib.sha256(t.encode()).hexdigest()
def hp(pw,salt):return hashlib.scrypt(pw.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1,dklen=32).hex()
def totp(sec,t):
    h=hmac.new(base64.b32decode(sec),struct.pack('>Q',int(t//30)),'sha1').digest();o=h[-1]&15
    return '%06d'%((struct.unpack('>I',h[o:o+4])[0]&0x7fffffff)%10**6)
def tv(sec,code):return any(hmac.compare_digest(totp(sec,time.time()+d*30),str(code).strip()) for d in(-1,0,1))
SUB={};LK=threading.Lock();TICK={};FAIL={}
def push(uid,d):
    for qu in list(SUB.get(uid,[])):qu.put(d)
def presence():
    for uid in list(SUB):push(uid,{'type':'presence'})
def limited(k):
    n,t=FAIL.get(k,(0,0))
    return n>=6 and time.time()-t<300
def fail(k):n,t=FAIL.get(k,(0,0));FAIL[k]=(n+1,time.time())
mj=lambda r:{'id':r['id'],'s':r['s'],'r':r['r'],'text':r['body'],'ts':r['ts'],'f':({'id':r['fid'],'name':r['fname'],'mime':r['mime'],'size':r['size']} if r['fid'] else None)}
def clean(b):
    o={}
    if b.get('theme') in('dark','light'):o['theme']=b['theme']
    if b.get('font') in('s','m','l'):o['font']=b['font']
    if re.fullmatch(r'#[0-9a-fA-F]{6}',str(b.get('accent',''))):o['accent']=b['accent']
    if re.fullmatch(r'w\d|custom',str(b.get('wall',''))):o['wall']=b['wall']
    for k in('anim','enter','sound'):
        if isinstance(b.get(k),bool):o[k]=b[k]
    return o
class H(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*a):pass
    def handle(self):
        try:super().handle()
        except(OSError,ssl.SSLError):pass
    def send(self,code,body,ct='text/html; charset=utf-8',hd=None):
        self.send_response(code);self.send_header('Content-Type',ct);self.send_header('Content-Length',str(len(body)));self.send_header('X-Content-Type-Options','nosniff')
        for k,v in(hd or{}).items():self.send_header(k,v)
        self.end_headers();self.wfile.write(body)
    def js(self,o,code=200,hd=None):
        if code>=400:self.close_connection=True
        self.send(code,json.dumps(o).encode(),'application/json',hd)
    def lan(self):
        try:a=ipaddress.ip_address(self.client_address[0]);return a.is_private or a.is_loopback or a.is_link_local
        except ValueError:return False
    def static(self,n,ct,cc):
        try:d=open(os.path.join(BASE,n),'rb').read()
        except OSError:return self.js({'error':'missing '+n},404)
        self.send(200,d,ct,{'Cache-Control':cc})
    def user(self):
        m=re.search(r'sid=([\w-]+)',self.headers.get('Cookie',''))
        if not m:return None
        return q('select u.id,u.email,u.username,u.totp_on,u.totp from sessions s join users u on u.id=s.uid where s.th=? and s.exp>?',(th(m[1]),time.time()),one=True)
    def sess(self,uid):
        t=secrets.token_urlsafe(32);q('insert into sessions values(?,?,?)',(th(t),uid,time.time()+7*86400))
        return {'Set-Cookie':f'sid={t}; HttpOnly; SameSite=Strict; Path=/; Max-Age=604800'+('; Secure' if TLS else '')}
    def me(self,u):return {'id':u['id'],'email':u['email'],'username':u['username'],'totp':bool(u['totp_on'])}
    def do_GET(self):
        if not self.lan():return self.js({'error':'LAN only'},403)
        p=urlparse(self.path);qs=parse_qs(p.query)
        if p.path=='/':return self.static('index.html','text/html; charset=utf-8','no-store')
        if p.path=='/logo.svg':return self.static('logo.svg','image/svg+xml','max-age=3600')
        u=self.user()
        if not u:return self.js({'error':'غير مسجل الدخول'},401)
        if p.path=='/api/me':return self.js(self.me(u))
        if p.path=='/api/users':
            s='%'+qs.get('q',[''])[0].replace('%','')+'%'
            return self.js([{'id':r['id'],'username':r['username'],'online':bool(SUB.get(r['id']))} for r in q('select id,username from users where id!=? and username like ? order by username limit 200',(u['id'],s))])
        if p.path=='/api/messages':
            o=int(qs.get('with',['0'])[0])
            rows=q('select * from (select * from messages where (s=? and r=?) or (s=? and r=?) order by id desc limit 300) order by id',(u['id'],o,o,u['id']))
            return self.js([mj(r) for r in rows])
        if p.path=='/api/settings':
            r=q('select data from settings where uid=?',(u['id'],),one=True);return self.js(json.loads(r['data']) if r else {})
        if p.path=='/api/stickers':return self.js([{'id':r['id'],'fid':r['fid']} for r in q('select id,fid from stickers where uid=? order by id desc',(u['id'],))])
        if p.path=='/api/events':return self.events(u)
        if p.path.startswith('/f/'):return self.file(u,p.path[3:],qs)
        self.js({'error':'404'},404)
    def events(self,u):
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Cache-Control','no-cache');self.send_header('Connection','close');self.end_headers()
        qu=queue.Queue();first=False
        with LK:
            first=not SUB.get(u['id']);SUB.setdefault(u['id'],[]).append(qu)
        if first:presence()
        try:
            self.wfile.write(b': ok\n\n');self.wfile.flush()
            while True:
                try:self.wfile.write(b'data: '+json.dumps(qu.get(timeout=15)).encode()+b'\n\n')
                except queue.Empty:self.wfile.write(b': k\n\n')
                self.wfile.flush()
        except OSError:pass
        finally:
            with LK:
                SUB[u['id']].remove(qu);last=not SUB[u['id']]
                if last:del SUB[u['id']]
            if last:presence()
            self.close_connection=True
    def file(self,u,fid,qs):
        ok=re.fullmatch(r'[0-9a-f]{32}',fid);r=q('select * from messages where fid=? and (s=? or r=?)',(fid,u['id'],u['id']),one=True) if ok else None
        if not r and ok and q('select 1 from stickers where fid=? and uid=?',(fid,u['id']),one=True):r={'fname':'sticker.png','mime':'image/png'}
        if not r:return self.js({'error':'404'},404)
        path=os.path.join(UP,fid);size=os.path.getsize(path);mime=r['mime'] or 'application/octet-stream'
        if not re.match(r'(image/(png|jpe?g|gif|webp|avif|bmp)|video/|audio/|application/pdf)',mime):
            mime='text/plain; charset=utf-8' if mime.startswith('text/') or re.search('json|xml|javascript|svg',mime) else 'application/octet-stream'
        a,b,code=0,size-1,200;m=re.match(r'bytes=(\d*)-(\d*)',self.headers.get('Range',''))
        if m and(m[1] or m[2]):
            if m[1]:a=int(m[1]);b=min(int(m[2]),size-1) if m[2] else b
            else:a=max(0,size-int(m[2]))
            if a>b:return self.send(416,b'',hd={'Content-Range':f'bytes */{size}'})
            code=206
        self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Accept-Ranges','bytes');self.send_header('Cache-Control','private, max-age=86400');self.send_header('Content-Length',str(b-a+1));self.send_header('X-Content-Type-Options','nosniff')
        if code==206:self.send_header('Content-Range',f'bytes {a}-{b}/{size}')
        self.send_header('Content-Disposition',('attachment' if 'dl' in qs else 'inline')+"; filename*=UTF-8''"+quote(r['fname']));self.end_headers()
        with open(path,'rb') as f:
            f.seek(a);n=b-a+1
            while n>0:
                d=f.read(min(65536,n))
                if not d:break
                self.wfile.write(d);n-=len(d)
    def add(self,u,to,text,f=None):
        f=f or(None,None,None,None)
        i=q('insert into messages(s,r,body,fid,fname,mime,size,ts) values(?,?,?,?,?,?,?,?)',(u['id'],to,text,*f,time.time()))
        m={'type':'msg','m':mj(q('select * from messages where id=?',(i,),one=True))};push(to,m);push(u['id'],m)
    def do_POST(self):
        if not self.lan():return self.js({'error':'LAN only'},403)
        p=urlparse(self.path);qs=parse_qs(p.query);u=self.user();ip=self.client_address[0]
        try:
            if p.path=='/api/upload':
                if not u:return self.js({'error':'غير مسجل الدخول'},401)
                return self.upload(u,qs)
            n=int(self.headers.get('Content-Length',0));b=json.loads(self.rfile.read(n)) if 0<n<1<<20 else {}
            g=lambda k:str(b.get(k,'')).strip()
            if p.path=='/api/register':
                e,un,pw=g('email').lower(),g('username'),str(b.get('password',''))
                if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',e) or not re.fullmatch(r'\w{3,20}',un,re.A) or len(pw)<8:return self.js({'error':'تحقق من البريد واسم المستخدم (3-20 حرف/رقم) وكلمة المرور (8+)'},400)
                if q('select 1 from users where email=? or username=?',(e,un),one=True):return self.js({'error':'البريد أو اسم المستخدم مستخدم'},409)
                s=secrets.token_hex(16);uid=q('insert into users(email,username,salt,pw,ts) values(?,?,?,?,?)',(e,un,s,hp(pw,s),time.time()))
                return self.js({'ok':1},200,self.sess(uid))
            if p.path=='/api/login':
                e=g('email').lower();k=ip+e
                if limited(k):return self.js({'error':'محاولات كثيرة، انتظر 5 دقائق'},429)
                r=q('select * from users where email=?',(e,),one=True)
                if not r or not hmac.compare_digest(hp(str(b.get('password','')),r['salt']),r['pw']):fail(k);return self.js({'error':'بيانات الدخول خاطئة'},401)
                if r['totp_on']:t=secrets.token_urlsafe(16);TICK[t]=[r['id'],time.time()+300,0];return self.js({'ticket':t})
                return self.js({'ok':1},200,self.sess(r['id']))
            if p.path=='/api/login2fa':
                t=TICK.get(g('ticket'))
                if not t or t[1]<time.time() or t[2]>=5:return self.js({'error':'انتهت الجلسة، سجّل الدخول من جديد'},401)
                r=q('select totp from users where id=?',(t[0],),one=True)
                if not tv(r['totp'],g('code')):t[2]+=1;return self.js({'error':'الرمز خاطئ'},401)
                del TICK[g('ticket')];return self.js({'ok':1},200,self.sess(t[0]))
            if not u:return self.js({'error':'غير مسجل الدخول'},401)
            if p.path=='/api/logout':
                m=re.search(r'sid=([\w-]+)',self.headers.get('Cookie',''));q('delete from sessions where th=?',(th(m[1]),));return self.js({'ok':1},200,{'Set-Cookie':'sid=; Max-Age=0; Path=/'})
            if p.path=='/api/send':
                to=int(b.get('to',0));t=str(b.get('text',''))[:4000]
                if to==u['id'] or not t.strip() or not q('select 1 from users where id=?',(to,),one=True):return self.js({'error':'طلب غير صالح'},400)
                self.add(u,to,t);return self.js({'ok':1})
            if p.path=='/api/signal':
                push(int(b.get('to',0)),{'type':'signal','from':u['id'],'data':b.get('data')});return self.js({'ok':1})
            if p.path=='/api/settings':
                r=q('select data from settings where uid=?',(u['id'],),one=True);o={**(json.loads(r['data']) if r else {}),**clean(b)};q('insert or replace into settings values(?,?)',(u['id'],json.dumps(o)));return self.js(o)
            if p.path=='/api/sticker/del':q('delete from stickers where id=? and uid=?',(int(b.get('id',0)),u['id']));return self.js({'ok':1})
            if p.path=='/api/sticker/send':
                to=int(b.get('to',0));r=q('select fid from stickers where id=? and uid=?',(int(b.get('id',0)),u['id']),one=True)
                if not r or to==u['id'] or not q('select 1 from users where id=?',(to,),one=True):return self.js({'error':'طلب غير صالح'},400)
                self.add(u,to,'',(r['fid'],'sticker.png','image/png',os.path.getsize(os.path.join(UP,r['fid']))));return self.js({'ok':1})
            if p.path=='/api/2fa/setup':
                if u['totp_on']:return self.js({'error':'مفعّل مسبقاً'},400)
                s=base64.b32encode(secrets.token_bytes(20)).decode();q('update users set totp=? where id=?',(s,u['id']))
                return self.js({'secret':s,'uri':f"otpauth://totp/Qchat:{quote(u['email'])}?secret={s}&issuer=Qchat"})
            if p.path in('/api/2fa/enable','/api/2fa/disable'):
                if not u['totp'] or not tv(u['totp'],g('code')):return self.js({'error':'الرمز خاطئ'},400)
                q('update users set totp_on=? where id=?',(int(p.path.endswith('enable')),u['id']));return self.js({'ok':1})
            self.js({'error':'404'},404)
        except(ValueError,TypeError,json.JSONDecodeError):self.js({'error':'طلب غير صالح'},400)
    def upload(self,u,qs):
        n=int(self.headers.get('Content-Length',0));st='sticker' in qs;to=int(qs.get('to',['0'])[0]);name=(os.path.basename(unquote(qs.get('name',['file'])[0])) or 'file')[:200]
        if n<=0 or n>(2<<20 if st else MAXF) or (not st and(to==u['id'] or not q('select 1 from users where id=?',(to,),one=True))):return self.js({'error':'ملف غير صالح'},400)
        fid=secrets.token_hex(16);left=n;path=os.path.join(UP,fid)
        with open(path,'wb') as f:
            while left>0:
                d=self.rfile.read(min(1<<20,left))
                if not d:break
                f.write(d);left-=len(d)
        if left:os.remove(path);return self.js({'error':'انقطع الرفع'},400)
        if st:
            with open(path,'rb') as f:ok=f.read(8)==b'\x89PNG\r\n\x1a\n'
            if not ok:os.remove(path);return self.js({'error':'PNG فقط'},400)
            return self.js({'ok':1,'id':q('insert into stickers(uid,fid,ts) values(?,?,?)',(u['id'],fid,time.time()))})
        mime=mimetypes.guess_type(name)[0] or 'application/octet-stream';mt=qs.get('mime',[''])[0]
        if name.startswith('voice-') and mt in('audio/webm','audio/ogg','audio/mp4'):mime=mt
        self.add(u,to,qs.get('text',[''])[0][:4000],(fid,name,mime,n));self.js({'ok':1})
def lan_ip():
    try:s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.connect(('10.255.255.255',1));return s.getsockname()[0]
    except OSError:return '127.0.0.1'
    finally:s.close()
def main():
    global TLS;init();ip=lan_ip();srv=ThreadingHTTPServer(('0.0.0.0',PORT),H);srv.daemon_threads=True
    if not(os.path.exists(CRT) and os.path.exists(KEY)):
        try:subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',KEY,'-out',CRT,'-days','3650','-subj','/CN=Qchat','-addext',f'subjectAltName=DNS:localhost,IP:127.0.0.1,IP:{ip}'],check=True,capture_output=True)
        except(OSError,subprocess.CalledProcessError):print('! openssl غير متوفر: سيعمل HTTP فقط (الكاميرا/المايك تعمل على localhost فقط)')
    if os.path.exists(CRT) and os.path.exists(KEY):
        c=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);c.load_cert_chain(CRT,KEY);srv.socket=c.wrap_socket(srv.socket,server_side=True,do_handshake_on_connect=False);TLS=True
    print(f"Qchat Network -> {'https' if TLS else 'http'}://{ip}:{PORT}  (LAN only)")
    try:srv.serve_forever()
    except KeyboardInterrupt:pass
if __name__=='__main__':main()
