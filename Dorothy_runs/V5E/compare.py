"""Exact summaries for V5E. No Python ML packages needed to recompute counts."""
import argparse,gzip,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from math import comb
from fractions import Fraction
from captions import (ARMS,TASKS,N,FIRST,CLEAR,TERMS,HERE,script,captions,phrase,need,
                      stamp,encode,path,inventory,sha)
KEYS=('decision','sensors','forecast','social','experts','p','choice','credit',
      'physical','neural','calibration','people','receipt','reply','size')
BRAIN=KEYS[:-2]

def check(payload,i,manifest):
    arms=payload['arms']
    need(payload['i']==i and payload['protocol']==stamp(manifest) and len(arms)==len(TASKS),'id')
    ids=arms[0]['ids']
    need(2<=arms[0]['neighbors']<=6 and len({x['neighbors'] for x in arms})==1,'neighbor count')
    domain,query=phrase(i)
    need(len(ids)==len(set(ids))==2 and all(0<k<FIRST for k in ids),'historical IDs')
    for a,(read,key) in zip(arms,TASKS,strict=True):
        need(a['caption']==captions(i)[key] and (a['read'],a['arm'])==(read,key) and
             a['ids']==ids and a['domain']==domain and a['cancelled']==5,'pair condition')
        rows=a['steps']
        need(len(rows)==N and rows[:FIRST]==arms[0]['steps'][:FIRST],'prefix controls')
        for t,(r,(at,text,u)) in enumerate(zip(rows,script(i),strict=True)):
            special=read and t==FIRST
            need(r['input']==stamp([query if special else text,at,u]) and r['turns']==t+1,'input mismatch')
            need(0<=r['p']<=1 and r['choice']==int(u>=r['p']) and r['assigned']==special,'decision')
            need(r['credit'] in (('fixed',) if special else ('local','same')),'credit')
            need(0<r['size']<=9000 and 0<=r['energy']<=1 and 0<=r['load']<=1,'body')
            need(all(len(r[k])==64 for k in (*KEYS[:5],*KEYS[8:-1])),'digest size')
    # Cases all have identical state before caption operations and fixed recall.
    refs=[a['steps'][FIRST] for a in arms if a['read']]
    need(len({r['decision'] for r in refs})==1 and all(r['choice']==1 for r in refs),'recall policy')
    _,w,s,g,l,h=refs
    need(len({r['size'] for r in (w,s,g,h)})==1 and len({r['reply'] for r in (w,s,g)})==3,'two-character read')
    need(g['reply']==h['reply'] and l['size']-g['size']==len(captions(i)['long'])-2,'controlled length')

def diff(pairs):
    out={k:sum(a[k]!=b[k] for a,b in pairs) for k in KEYS}
    out['pairs']=len(pairs)
    out['nontext']=sum(any(a[k]!=b[k] for k in BRAIN) for a,b in pairs)
    out['matched_local']=sum(a['credit']==b['credit']=='local' for a,b in pairs)
    out['changed_matched_local']=sum(a['credit']==b['credit']=='local' and a['choice']!=b['choice'] for a,b in pairs)
    out['mean_abs_p_pp']=sum(abs(a['p']-b['p']) for a,b in pairs)*100/len(pairs)
    out['max_abs_p_pp']=max(abs(a['p']-b['p']) for a,b in pairs)*100
    return out

def contrasts(sets):
    result={}
    for read,base,others in [(False,'empty',ARMS[1:5]),(True,'thing',('word','swap','empty','long','shortened'))]:
        for arm in others:
            sides=[(s[read,base],s[read,arm]) for s in sets]
            label=('recall' if read else 'ordinary')+':'+base+'_'+arm
            def evaluate(start,end):
                return diff([(a[t],b[t]) for a,b in sides for t in range(start,end)])
            result[label]=dict(t17=evaluate(FIRST,FIRST+1),t18_48=evaluate(FIRST+1,N),
                                t33_48=evaluate(CLEAR,N),matched_local_changed_paths=sum(
                                  any(x['credit']==y['credit']=='local' and x['choice']!=y['choice']
                                      for x,y in zip(a[FIRST+1:],b[FIRST+1:])) for a,b in sides),
                                changed_paths=sum(any(x['choice']!=y['choice'] for x,y in
                                      zip(a[FIRST+1:],b[FIRST+1:])) for a,b in sides))
    return result

def null_rates():
    # One caption only; recurrence requires >=2 among nearest and a strictly
    # higher within-nearest proportion. No semantic, body or intent variables.
    result={}
    for n in (14,15,94,95):
        m=n-6
        rates={}
        for j in (5,10,25,50):
            ways=sum(comb(6,x)*comb(m,y)*j**(x+y)*(100-j)**(n-x-y)
                     for x in range(2,7) for y in range(m+1) if m*x>6*y)
            rates[str(j)]=float(Fraction(ways,100**n))
        result[str(n)]=rates
    return result

def report():
    manifest=inventory()
    need(manifest==json.loads((HERE/'lock.json').read_text('utf8')),'lock')
    sets=[];inventory_rows={};separate=[]
    for i,word in enumerate(TERMS):
        data=json.loads(gzip.decompress(path(i).read_bytes()))
        check(data,i,manifest)
        inventory_rows[path(i).name]=sha(path(i))
        a={(r['read'],r['arm']):r['steps'] for r in data['arms']}
        sets.append(a)
        con=contrasts([a])
        separate.append(dict(i=i,word=word,ids=data['arms'][0]['ids'],neighbors=data['arms'][0]['neighbors'],
          sizes={k:a[True,k][FIRST]['size'] for k in ARMS},
          energy_drop=a[True,'thing'][FIRST]['energy']-a[True,'long'][FIRST]['energy'],
          later={k:[q['t18_48'][j] for j in ('nontext','p','choice','reply')] for k,q in con.items()}))
    table=contrasts(sets)
    def equal(k,at):return table[k][at]['nontext']==0
    gates=dict(
      no_read=all(equal('ordinary:empty_'+k,t) for k in ARMS[1:5] for t in ('t17','t18_48')),
      two_chars=all(equal('recall:thing_'+k,t) for k in ('word','swap') for t in ('t17','t18_48')),
      same_render=all(equal('recall:thing_shortened',t) and table['recall:thing_shortened'][t]['reply']==0
                      for t in ('t17','t18_48')),
      displayed_length=all(abs(r['energy_drop']-.0001*(r['sizes']['long']-r['sizes']['thing']))<1.e-12
                           for r in separate))
    return dict(protocol=manifest,inputs=inventory_rows,groups=len(sets),arms=len(TASKS),turns=N,
       receipts=len(sets)*len(TASKS)*N,cancelled=len(sets)*len(TASKS)*5,per_group=separate,
       null_probabilities=null_rates(),comparisons=table,gates=gates)

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--save',action='store_true')
    args=cli.parse_args()
    out=report()
    doc=HERE/'结果.json'
    if args.save:
        with doc.open('x',encoding='utf8',newline='\n') as f:
            json.dump(out,f,ensure_ascii=False,indent=1,sort_keys=True,allow_nan=False)
            f.write('\n')
    else:need(encode(out)==encode(json.loads(doc.read_text('utf8'))),'result differs')
    print('GROUPS',out['groups'],'TURNS',out['receipts'],'CANCELLED',out['cancelled'],out['gates'])
    for key,v in out['comparisons'].items():
        a=v['t17'];b=v['t18_48']
        print(key,'t17 body/word',a['physical'],a['reply'],'t18-48 numeric/p/choice/text',
              b['nontext'],b['p'],b['choice'],b['reply'],'max pp',round(b['max_abs_p_pp'],6))

if __name__=='__main__':main()
