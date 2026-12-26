"""Integrity inventory for the optional V5E study. No personal data or runtime configuration."""
from pathlib import Path
import argparse,hashlib,json,zipfile
ROOT=Path(__file__).resolve().parent
PREFIX='Dorothy_runs/V5E/'
OUTPUT=ROOT.parent/'Dorothy_V5E_描述词对照.zip'
PIN=OUTPUT.with_suffix('.zip.sha256')
INDEX=ROOT/'SHA256SUMS'

def need(x,k):
    if not x:raise ValueError(k)

def sha(f):
    with f.open('rb') as src:return hashlib.file_digest(src,'sha256').hexdigest()

def load(k):return json.loads((ROOT/k).read_text('utf8'))

def files():
    paths=['captions.py','compare.py','协议.md','lock.json','结果.json','结论.md','复验.md',
           'context_check.py','context.json','核对包.py']
    groups=['out/pair-%02d.json.gz'%i for i in range(12)]
    table={}
    for k in sorted(paths+groups):
        p=ROOT/k
        need(p.is_file() and p.resolve()==p and p.is_relative_to(ROOT),k)
        table[k]=sha(p)
    lock=load('lock.json')
    need(lock['files']=={k:table[k] for k in ['captions.py','compare.py','协议.md']},'preflight')
    data=load('结果.json')
    need(data['protocol']==lock and data['inputs']=={k[4:]:table[k] for k in groups},'report links')
    need(data['receipts']==6336 and data['cancelled']==660,'counts')
    need(load('context.json'),'missing adapter results')
    return table

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--archive',action='store_true',help='Also check the ZIP and hash sidecar in Dorothy_runs')
    cli.add_argument('--make',action='store_true',help='Author only. Refuses to overwrite an existing distribution.')
    args=cli.parse_args()
    inventory=files()
    listing=''.join(f'{v}  {k}\n' for k,v in inventory.items()).encode('utf8')
    if args.make:
        need(not any(f.exists() for f in (OUTPUT,PIN,INDEX)),'already distributed')
        with zipfile.ZipFile(OUTPUT,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k in inventory:z.write(ROOT/k,PREFIX+k)
            z.writestr(PREFIX+'SHA256SUMS',listing)
        with INDEX.open('xb') as f:f.write(listing)
    need(INDEX.read_bytes()==listing,'file inventory')
    print('V5E local files checked',len(inventory))
    if args.make or args.archive:
        with zipfile.ZipFile(OUTPUT,'r') as z:
            need(len(z.namelist())==len(inventory)+1 and
                 set(z.namelist())=={PREFIX+k for k in inventory}|{PREFIX+'SHA256SUMS'},'unexpected archive member')
            need(z.read(PREFIX+'SHA256SUMS')==listing,'archived manifest')
            for k,v in inventory.items():need(hashlib.sha256(z.read(PREFIX+k)).hexdigest()==v,k)
        blob=(sha(OUTPUT)+'  '+OUTPUT.name+'\n').encode('utf8')
        if args.make:
            with PIN.open('xb') as f:f.write(blob)
        need(PIN.read_bytes()==blob,'whole archive hash')
        print(OUTPUT.name,len(inventory)+1,OUTPUT.stat().st_size,sha(OUTPUT))

if __name__=='__main__':main()
