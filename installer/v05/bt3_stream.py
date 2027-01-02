"""Transactional Nightly data transfer for the 20261211 desktop client."""
import contextlib, hashlib, json, os, re, shutil, stat, subprocess
import urllib.request, uuid, zlib
from pathlib import Path, PureWindowsPath

REPO = 'Pyrosea98/BT3-TagTeam-Native'
BASE = 'nightly-20261211-6d665cfa'
LIMIT = 1024**3
MAX_FILE = 256 * 1024**2
TRIO = ('Tenkaichi3Decomp.exe','Tenkaichi3Decomp.exe.mem','Tenkaichi3Decomp.dat')
PIN = 'e9ee71a873ca7bb81f699e3b9c041a68afb20b626ec94e32026d9668c9d52dfc'

def require(ok, why='Paquete inválido'):
    if not ok:
        raise ValueError(why)

def hexdigest(data):
    return hashlib.sha256(data).hexdigest()

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def enc(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',',':')).encode()

def read(p):
    return json.loads(p.read_bytes().decode('utf-8-sig'))

def regular(p):
    if p.is_symlink() or (p.exists() and (getattr(p.lstat(),'st_file_attributes',0) & 0x400)):
        raise ValueError('Ruta redirigida: '+str(p))
    if p.exists() and not p.is_dir():
        require(p.is_file() and p.stat().st_nlink == 1, 'Archivo compartido o especial: '+str(p))
    return p

def safe(root, name):
    p = root
    for c in name.split('/'):
        require(re.fullmatch(r'[a-zA-Z0-9_.-]+',c) and c[-1]!='.' and not PureWindowsPath(c).is_reserved(), 'Ruta inválida')
        p = regular(p/c)
    return p

def target(a, d, name):
    if name.startswith('gamedata/'):
        require(re.fullmatch(r'gamedata/(?:p25_[12]|mods|beta8|dlc)/[a-zA-Z0-9_./-]+\.(?:bin|rgba)',name))
        return safe(d,name)
    require(name in TRIO or name in ('release-profile.json','alpha-update-receipt.json','online-update-receipt.json') or
            re.fullmatch(r'(assets|esencia-3d)/[a-zA-Z0-9_./-]+\.(?:rgb|rgba|png)',name))
    return safe(a,name)

def data_root(a):
    f = safe(a,'data-root.txt')
    d = Path(f.read_text(encoding='utf-8-sig').strip()).expanduser() if f.exists() else a/'data'
    require(d.is_absolute() and d.is_dir() and d != a, 'Directorio de datos inválido')
    return regular(d).resolve()

def write_new(p, data):
    with p.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())

def saved(p, data):
    temp = p.with_name(uuid.uuid4().hex+'.tmp')
    write_new(temp,data)
    os.replace(temp,p)

def full_hash(h):
    return isinstance(h,str) and bool(re.fullmatch('[0-9a-f]{64}',h))

PREV='nightly-20261231-734b6b2d'
HF1='nightly-20270101-hf1-ebb11fc2'
HF2='nightly-20270101-hf2-e8b9880d'
HF3='nightly-20270101-hf3-16f2c1ad'
LATEST='nightly-20270102-hf4-356c1def'
PATCH='v0.5.alpha.esencia.nightly-20270102-hf4'
HPIN='4bacf3847eee6a365fa74257ba0fa2f53cd233d08b148c151610cba390866d88'

def index(app, revision):
    require(revision in (BASE,PREV,HF1,HF2,HF3,LATEST),'Nightly de origen no admitida')
    later=revision!=BASE
    pin=HPIN if later else PIN
    f = safe(app,'hotfix-parts.json' if later else 'nightly-parts.json')
    require(f.stat().st_size<=40*1024**2)
    data=f.read_bytes()
    require(hexdigest(data)==pin, 'Índice local dañado')
    idx=json.loads(data)
    require(idx['base']==(PREV if later else BASE) and idx['revision']==(LATEST if later else PREV) and idx['schema']==2)
    require(re.fullmatch(r'v0\.5\.alpha\.esencia\.nightly-[a-z0-9.-]+',idx['tag']))
    require(re.fullmatch(r'nightly-[a-z0-9.-]+',idx['revision']))
    if revision==HF1:
        require(idx['alternate']['revision']==HF1 and set(idx['alternate']['files'])==set(TRIO))
        idx['base']=HF1
        for row in idx['files']:
            row['before']=idx['alternate']['files'][row['name']]
    if revision==HF2:
        require(idx['second']['revision']==HF2 and set(idx['second']['files'])==set(TRIO))
        idx['base']=HF2
        for row in idx['files']:
            row['before']=idx['second']['files'][row['name']]
    if revision==HF3:
        require(idx['third']['revision']==HF3 and set(idx['third']['files'])==set(TRIO))
        idx['base']=HF3
        for row in idx['files']:
            row['before']=idx['third']['files'][row['name']]
    parts=idx['parts']
    require(1<=len(parts)<=16 and sum(p['size'] for p in parts)<=8*LIMIT)
    for i,p in enumerate(parts):
        require(0<p['size']<=LIMIT and full_hash(p['sha256']) and p['name']==part_name(idx['tag'],i))
    return idx

def part_name(tag,i):
    return 'BT3-TagTeam-'+tag+f'-Windows-Data-{i+1:03d}.bin'

def offer(app, releases, channel, profile, receipt, legacy):
    if channel!='nightly':
        return legacy(releases,channel,profile,receipt)
    revision=profile.get('revision')
    idx=index(app,revision)
    if revision==BASE:
        # A client still waiting for 31 must finish its data first.
        releases=[r for r in releases if r.get('tag_name')==idx['tag']]
    # A partial feed must never offer the bridge again or reinstall an older game.
    pinned=next((r for r in releases if r.get('tag_name')==idx['tag'] and not r.get('draft')),None)
    if not pinned:return None
    for r in sorted(releases,key=lambda x:x.get('published_at',''),reverse=True):
        if r.get('draft'): continue
        if r['tag_name']!=idx['tag']:
            if any(a['name'].startswith('BT3-TagTeam-') and a['name'].endswith('-Windows-Update.zip') for a in r['assets']):
                if not r.get('published_at') or r['published_at']<=pinned.get('published_at',''):continue
                return legacy([r],channel,profile,receipt)
            continue
        if profile.get('revision')==idx['revision']:return None
        require(profile.get('revision')==idx['base'],'Primero instala la Nightly del 11 de diciembre')
        require(r.get('prerelease') and '<!-- bt3-revision: '+idx['revision']+' -->' in (r.get('body') or ''))
        for p in idx['parts']:
            matches=[x for x in r['assets'] if x['name']==p['name']]
            require(len(matches)==1,'Publicación incompleta')
            a=matches[0]
            require(a['size']==p['size'] and a['digest']=='sha256:'+p['sha256'] and
                    a['browser_download_url']==url(idx,p),'Metadatos incorrectos')
        return dict(stream=True,tag=idx['tag'],sha256=(PIN if revision==BASE else HPIN),bytes=sum(p['size'] for p in idx['parts']),
                    title=('Nightly PC · Datos del 31 / Dec 31 data' if revision==BASE else 'Nightly PC · Hotfix 4'),notes=r.get('body',''),page=r['html_url'])
    return None

def url(idx,p):
    return 'https://github.com/'+REPO+'/releases/download/'+idx['tag']+'/'+p['name']

@contextlib.contextmanager
def locked(app):
    updates=safe(app,'.updates')
    updates.mkdir(exist_ok=True)
    with safe(updates,'update.lock').open('a+b') as f:
        if not f.tell():f.write(b'0');f.flush()
        f.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield updates

def idle():
    if os.name=='nt':
        result=subprocess.check_output(['tasklist','/FI','IMAGENAME eq Tenkaichi3Decomp.exe','/NH'])
        require(b'tenkaichi3decomp.exe' not in result.lower(),'Cierra el juego antes de actualizar')

def download(idx, cache, report, open_url):
    cache.mkdir(exist_ok=True)
    paths=[]
    total=sum(p['size'] for p in idx['parts'])
    done=0
    for p in idx['parts']:
        dst=safe(cache,p['sha256']+'.bin')
        if not (dst.is_file() and dst.stat().st_size==p['size'] and digest(dst)==p['sha256']):
            tmp=safe(cache,p['sha256']+'.part')
            tmp.unlink(missing_ok=True)
            try:
                req=urllib.request.Request(url(idx,p),headers={'User-Agent':'BT3-TagTeam-Updater'})
                h=hashlib.sha256()
                n=0
                with open_url(req,timeout=45) as source,tmp.open('xb') as f:
                    require(source.geturl().startswith('https://'),'Se requiere HTTPS')
                    while True:
                        data=source.read(1024**2)
                        if not data:break
                        n+=len(data)
                        require(n<=p['size'],'Parte demasiado grande')
                        h.update(data);f.write(data)
                        report(int(60*(done+n)/total))
                    f.flush();os.fsync(f.fileno())
                require(n==p['size'] and h.hexdigest()==p['sha256'],'Parte dañada o incompleta')
                os.replace(tmp,dst)
            finally:
                tmp.unlink(missing_ok=True)
        done+=p['size'];paths.append(dst)
        report(int(60*done/total))
    return paths

def content(record, parts, d):
    size=record['size']
    require(0<=size<=MAX_FILE)
    if 'donor' in record:
        name=record['donor']
        require(re.fullmatch(r'pzs3us2/[0-9]{5}\.bin',name))
        src=safe(d,'gamedata/'+name)
        require(src.stat().st_size==size,'Recurso de importación incompatible')
        raw=src.read_bytes()
    else:
        i,offset,length=record['block']
        require(0<=i<len(parts) and 0<=offset and 0<length<=MAX_FILE+1024**2)
        with parts[i].open('rb') as f:
            f.seek(offset);buf=f.read(length)
        require(len(buf)==length)
        dec=zlib.decompressobj()
        raw=dec.decompress(buf,size+1)
        require(dec.eof and not dec.unused_data and not dec.unconsumed_tail)
    require(len(raw)==size and hexdigest(raw)==record['sha256'],'Contenido incorrecto: '+record['name'])
    return raw


def pending_path(updates):
    return safe(updates,'nightly-active.json')

def workspace(updates,d,token,name):
    require(re.fullmatch(r'[0-9a-f]{32}',token))
    if name.startswith('gamedata/'):
        return safe(d,'.bt3-nightly-'+token)
    return safe(updates,'nightly-'+token)

def rollback(app,updates):
    marker=pending_path(updates)
    if not marker.exists():return
    tx=read(marker); d=data_root(app)
    require(tx['app']==str(app) and tx['data']==str(d) and tx['pin'] in (PIN,HPIN),'Revisa las rutas de recuperación')
    idle()
    for i in reversed(range(len(tx['rows']))):
        name,old,new=tx['rows'][i]
        dst=target(app,d,name)
        work=workspace(updates,d,tx['token'],name)
        tmp=safe(work,'new-'+str(i))
        bak=safe(work,'old-'+str(i))
        if bak.exists():
            require(old and digest(bak)==old,'Respaldo incorrecto')
            require(not dst.exists() or digest(dst)==new,'Cambios ajenos durante recuperación')
            os.replace(bak,dst)
        elif old is None and not tmp.exists() and dst.exists():
            require(digest(dst)==new,'Archivo nuevo modificado')
            dst.unlink()
        elif old:
            require(dst.is_file() and digest(dst)==old,'Falta archivo original')
        tmp.unlink(missing_ok=True)
    marker.unlink()
    for name in ('release-profile.json','gamedata/'):
        w=workspace(updates,d,tx['token'],name)
        if w.is_dir() and not any(w.iterdir()):w.rmdir()

def recover(app):
    app=Path(app).resolve()
    with locked(app) as updates:
        rollback(app,updates)

def plan(app,d,idx):
    profile=read(safe(app,'release-profile.json'))
    receipt=read(safe(app,'alpha-update-receipt.json'))
    require(profile['revision']==idx['base'] and receipt['revision'] in ('nightly-20270102-hf4-client',idx['base']) and profile['version']=='0.5.alpha.esencia','Primero completa la Nightly del 11 de diciembre')
    require(safe(d,'gamedata/import-receipt.json').is_file(),'Importación necesaria')
    for n in (*TRIO,'SDL3.dll'):
        require(digest(safe(app,n))==profile['runtime'][n],'Motor modificado: '+n)
    require(len(idx['files'])<=120000)
    seen=set(); todo=[]; total=0
    for row in idx['files']:
        name=row['name'];key=name.casefold()
        require(key not in seen and not key.endswith('.json'),'Ruta repetida o reservada')
        seen.add(key)
        dst=target(app,d,name)
        before=row['before']; new=row['sha256']
        require(full_hash(new) and (before is None or full_hash(before)))
        require(0<=row['size']<=MAX_FILE)
        total+=row['size']
        require(total<=16*LIMIT)
        actual=digest(dst) if dst.is_file() else None
        if actual==new:continue
        require(actual==before,'Entrada modificada: '+name)
        todo.append(row)
    require(all(n.casefold() in seen for n in TRIO))
    for n in TRIO:
        profile['runtime'][n]=next(r['sha256'] for r in idx['files'] if r['name']==n)
    profile['revision']=idx['revision']
    return todo,profile,receipt

def install(app,release,report=lambda _:None,open_url=None):
    app=Path(app).resolve()
    with locked(app) as updates:
        rollback(app,updates)
        idle()
        require(read(safe(app,'update-preferences.json'))['channel']=='nightly','Canal Nightly requerido')
        revision=read(safe(app,'release-profile.json'))['revision']
        idx=index(app,revision)
        pin=PIN if revision==BASE else HPIN
        require(release['tag']==idx['tag'] and release['sha256']==pin)
        d=data_root(app)
        todo,profile,receipt=plan(app,d,idx)
        need=sum(r['size']+4096 for r in todo)+sum(p['size'] for p in idx['parts'])+128*1024**2
        require(min(shutil.disk_usage(app).free,shutil.disk_usage(d).free)>need,'Espacio insuficiente para la actualización')
        cache=safe(updates,'parts-'+pin)
        parts=download(idx,cache,report,open_url or urllib.request.urlopen)
        token=uuid.uuid4().hex
        receipt.update(revision=idx['revision'],files=len(todo),backup=str(workspace(updates,d,token,'')))
        extra={'alpha-update-receipt.json':enc(receipt),
               'online-update-receipt.json':enc({'tag':idx['tag'],'asset_sha256':pin}),
               'release-profile.json':enc(profile)}
        for name,data in extra.items():
            dst=target(app,d,name)
            todo.append(dict(name=name,before=digest(dst) if dst.exists() else None,sha256=hexdigest(data)))
        rows=[[r['name'],r['before'],r['sha256']] for r in todo]
        tx=dict(token=token,rows=rows,app=str(app),data=str(d),pin=pin)
        marker=pending_path(updates)
        journal=enc(tx)
        saved(marker,journal)
        try:
            for i,r in enumerate(todo):
                name=r['name']
                w=workspace(updates,d,token,name)
                w.mkdir(exist_ok=True)
                data=extra[name] if name in extra else content(r,parts,d)
                tmp=safe(w,'new-'+str(i))
                with tmp.open('xb') as file:file.write(data)
                del data
                if i%256==0:report(60+int(i*20/len(todo)))
            idle()
            for i,(name,before,new) in enumerate(rows):
                w=workspace(updates,d,token,name)
                tmp=safe(w,'new-'+str(i))
                dst=target(app,d,name)
                require((digest(dst) if dst.exists() else None)==before,'Cambio durante la instalación: '+name)
                dst.parent.mkdir(exist_ok=True,parents=True)
                if before is not None:os.replace(dst,safe(w,'old-'+str(i)))
                os.replace(tmp,dst)
                require(digest(dst)==new,'Fallo al escribir: '+name)
                if i%256==0 or i==len(todo)-1:report(80+int((i+1)*19/len(todo)))
            os.replace(marker,safe(workspace(updates,d,token,''),'completed.json'))
        except Exception:
            rollback(app,updates)
            raise
        for file in parts:
            with contextlib.suppress(OSError):file.unlink()
        with contextlib.suppress(OSError):cache.rmdir()
        report(100)

