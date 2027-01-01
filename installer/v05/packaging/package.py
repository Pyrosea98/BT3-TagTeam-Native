"""Offline generator. The manifest and bridge are built only from explicit inputs."""
import hashlib,json,zipfile,zlib
from pathlib import Path
from bt3_stream import BASE,LIMIT,MAX_FILE,enc,hexdigest,digest,part_name,require

HERE=Path(__file__).resolve().parent
PUBLIC=HERE.parent/'codex-nightly-release-20261211/distribution/payload'
PROFILE=json.loads((PUBLIC/'release-profile.json').read_bytes())

def replace(source,old,new):
    require(source.count(old)==1,old)
    return source.replace(old,new)

def make_bridge(out,idx):
    raw=enc(idx)
    require(len(raw)<40*1024**2)
    client=(PUBLIC/'channel_updates.py').read_text(encoding='utf-8')
    require(hexdigest((PUBLIC/'channel_updates.py').read_bytes())=='0c103b56492013248f51cb22bb2fc2a642baed6cf7d8691cb004621a414372f6')
    client=replace(client," return choose(fetch_json("," from bt3_stream import offer\n return offer(app,fetch_json(")
    client=replace(client,"config(app)['channel'],profile,receipt)","config(app)['channel'],profile,receipt,choose)")
    client=replace(client,' from update_engine import apply',
        " if release.get('stream'):\n  import bt3_stream\n  return bt3_stream.install(app,release,report)\n from update_engine import apply")
    app=(PUBLIC/'app.pyw').read_text(encoding='utf-8')
    app=replace(app,'DATA=data_root();','from bt3_stream import recover\nrecover(APP)\nDATA=data_root();')
    stream=replace((HERE/'bt3_stream.py').read_text(encoding='utf-8'),'INDEX_DIGEST_PLACEHOLDER',hexdigest(raw))
    files={'nightly-parts.json':raw,'bt3_stream.py':stream.encode(),
           'app.pyw':app.encode(),'channel_updates.py':client.encode()}
    rows=[];name='BT3-TagTeam-'+idx['tag']+'-Windows-Update.zip'
    with zipfile.ZipFile(out/name,'x',compression=zipfile.ZIP_STORED) as z:
        for n,contents in files.items():
            prior=PUBLIC/n
            before=digest(prior) if prior.is_file() else None
            blob=zlib.compress(contents,6)
            h=hexdigest(blob)
            member='blobs/'+h+'.z'
            z.writestr('payload/'+member,blob)
            rows.append(dict(root='app',path=n,sha256=hexdigest(contents),bytes=len(contents),
                before=[before],plans={str(before):dict(kind='full',file=member,sha256=h)}))
        manifest={'schema':1,'version':PROFILE['version'],'revision':BASE,
                  'from_versions':[PROFILE['version']],'files':rows}
        z.writestr('payload/update.json',enc(manifest))
    require((out/name).stat().st_size<=LIMIT)
    return out/name

def build(out,tag,revision,entries,part_limit=512*1024**2):
    require(0<part_limit<=LIMIT)
    out.mkdir(exist_ok=False)
    index=dict(schema=2,base=BASE,revision=revision,tag=tag,parts=[],files=[])
    offsets={}; names=set()
    part=None
    def close():
        if part:
            part.close()
            f=Path(part.name)
            index['parts'].append(dict(name=f.name,size=f.stat().st_size,sha256=digest(f)))
    try:
        for name,before,expected,source,donor in entries:
            require(name.casefold() not in names)
            names.add(name.casefold())
            size=source.stat().st_size
            require(size<=MAX_FILE)
            row=dict(name=name,before=before,sha256=expected,size=size)
            if donor:
                row['donor']=donor
            else:
                if expected not in offsets:
                    raw=source.read_bytes()
                    require(hexdigest(raw)==expected,name)
                    blob=zlib.compress(raw,6)
                    del raw
                    require(len(blob)<=part_limit)
                    if not part or part.tell()+len(blob)>part_limit:
                        close()
                        part=(out/part_name(tag,len(index['parts']))).open('xb')
                    offsets[expected]=[len(index['parts']),part.tell(),len(blob)]
                    part.write(blob)
                row['block']=offsets[expected]
            index['files'].append(row)
    finally:
        if part and not part.closed:close()
    require(1<=len(index['parts'])<=16)
    return index,make_bridge(out,index)

