"""Enroll this nightly once, preserving subsequent channel choices."""
from pathlib import Path
import json,os
def ensure(app):
 app=Path(app);profile=json.loads((app/'release-profile.json').read_text(encoding='utf-8-sig'))
 if profile.get('release_channel')!='nightly':return
 marker=app/'nightly-enrollment.json'
 if marker.exists():return
 def atomic(p,v):
  t=p.with_suffix('.tmp');t.write_text(json.dumps(v,indent=2),encoding='utf-8');os.replace(t,p)
 atomic(app/'update-preferences.json',{'channel':'nightly','check_on_launch':True})
 atomic(marker,{'schema':1,'channel':'nightly','revision':profile['revision']})
if __name__=='__main__':
 import sys
 ensure(sys.argv[1])
