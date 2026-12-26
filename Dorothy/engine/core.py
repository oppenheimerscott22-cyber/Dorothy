"""Desktop boundary. The caller displays a draft, then acknowledges the exact
text. Each committed event, learned state, source notes and physiology share a
transaction. No background worker, external account task or chat listener.
"""
import time,secrets,json,hashlib,re
from body import command
from storage import Store,encode
from providers import (must,clean,visible,Invalid,Offline,CATALOG,profiles,configure,complete)
import episodes as ep
import encounter
import action_evidence as decisions
import turn_shape
from skills import local_skill
from dialogue import plan,event_fact,reference_route
from language import assist,offline

def checksum(text):return hashlib.sha256(text.encode('utf8')).hexdigest()

def expand(db,result,*,literal=None):
    """A quote is not the whole article. Expose the approved full *entry*
    to the local expansion control only. No new download or model input.
    """
    for hit in result['results']:
        saved=db.execute("""select i.excerpt from inbox_items i
                       join inbox_sources s on s.id=i.source_id where i.id=?
                       and i.status='approved' and s.muted=0""",(hit['id'],)).fetchone()
        must(saved and hit['excerpt'].strip('…') in saved[0],'资料状态已改变，请重新查阅。')
        full=saved[0]
        if literal is not None and len(full)>238:
            # Reuse safe overlapping windows for long literal matches as
            # well; even the legacy search must not show a partial number.
            from reading import _passages
            words=re.findall(r'[^\W_]+',ep.norm(literal))
            def score(chunk):
                normalized=ep.norm(chunk)
                return sum(k in normalized for k in words),len(chunk)
            hit['excerpt']=max(_passages(full),key=score,default='')
        if full.strip()!=hit['excerpt']:hit['full']=full
    return result

def reference_query(text):
    """Legacy lookup-only interface; a malformed lookup is still local."""
    route=reference_route(text)
    if route and route[0]=='lookup':return route[1] or ''
    return None

class Desktop:
    def __init__(self,root,model,*,clock=time.time,transport=None,active=False):
        self.clock,self.transport=clock,transport
        self.store=Store(root,model,clock,active)
        self.wait=None

    @property
    def db(self):return self.store.db

    def close(self):
        self.wait=None
        self.store.close()

    def settings(self):
        p,enable,share=self.db.execute('select provider,enabled,share from preferences').fetchone()
        return dict(provider=p,enable=bool(enable),share=bool(share),label=CATALOG[p][0],
                    providers=profiles(self.db))

    def status(self,history=False):
        s=self.store
        body=s.body.project(self.clock())
        p,on,extra=self.db.execute('select provider,enabled,share from preferences').fetchone()
        state=dict(id=s.uid,name=s.name,created=ep.date(s.created),turns=s.turns,version=s.version,
                   body=body.summary(),cloud=bool(on),share=bool(extra),provider=CATALOG[p][0],
                   personal=s.active,seed=s.model.bundle.seed,updates=s.person.adapter.count,
                   parameters=s.person.parameters,refinement=s.person.refinement,
                   blocks=sum(x[0] for x in s.person.session.life._slow.values()),
                   pins=self.db.execute('select count(*) from current_notes').fetchone()[0],
                   peer=encounter.active_id(self.db),rhythm=turn_shape.enabled(self.db))
        if history:
            state.update(people=s.people(),history=ep.timeline(self.db,n=38)['items'],
                         trend=ep.trend(self.db),settings=self.settings(),
                         contacts=encounter.names(self.db),contactTurns=self.db.execute(
                            "select count(*) from current_events where kind='turn'").fetchone()[0])
        return state

    def view(self,notice=''):return dict(state=self.status(True),notice=notice)

    def change_body(self,kind):
        must(not self.wait,'等待本轮显示回执。')
        must(kind in ('sleep','feed','wake'),'没有这个照料动作。')
        s=self.store
        body=s.body.project(self.clock())
        result,notice=body.care(kind,s.turns)
        if result is body:return self.view(notice)
        try:
            if kind=='sleep':s.person.rest()
            elif kind=='wake':s.person.wake()
            must(result.asleep==s.person.asleep,'休眠状态不一致。')
            with self.db:
                if kind=='wake':
                    # Exactly one review per new item. No invented observation or duplicate replay.
                    self.db.execute("""update events set cycles=1 where kind='turn' and cycles=0
                                       and excluded=0 and id>(select coalesce(max(id),0) from events where kind='wake')""")
                self.db.execute("""insert into events(receipt,kind,ts,utterance,response,cue,meta,peer)
                             values(?,?,?,'',?,-1,'{}',?)""",
                             (secrets.token_hex(16),kind,result.at,notice,encounter.active_id(self.db)))
                s.commit(result,s.turns)
            s.advance(result,s.turns)
        except Exception:
            s.reload()
            raise
        return self.view(notice)

    def begin(self,text,*,uniform=None):
        must(not self.wait,'请先确认上一条。')
        text=clean(text,4000)
        must(text and not re.search(r'[\ud800-\udfff]',text)
             and not any(ord(x)<32 and x not in '\r\n\t' for x in text),'请先输入要说的话。')
        code=command(text)
        s=self.store
        if code:return self.change_body(code)
        if s.body.asleep:return self.view('正在睡觉。请先叫醒 Dorothy。')
        # Explicit reference lookup is not a conversation turn. Never fall
        # through to a remote provider, even for an empty or oversized query.
        route=reference_route(text)
        if route is not None:
            action,arg=route
            if arg is None:
                return dict(self.view('请补齐资料查询的引号或括号。'),retainDraft=True)
            query=clean(arg,120)
            if not query or not re.search(r'[^\W_]',query):
                tip='在「对照资料：」后写出想核对的问题。' if action=='compare' else '在「查资料：」后填写要查的词。'
                return dict(self.view(tip),retainDraft=True)
            result=self.handle({'op':'inbox','action':action,'query':query})
            if action=='lookup':result=dict(query=query,**result)
            return dict(reference=result)
        started=time.monotonic()
        # 1. Physical perception, 2. prior overlap, 6. contact evidence and
        # 7. verified reviews are available before local neural appraisal.
        body=s.body.project(self.clock()).sense(text)
        cue,overlap,related=ep.evidence(self.db,text)
        counts=decisions.exposures(self.db,cue)
        before=body.sensors(overlap,counts,(body.at-s.created)/86400,s.turns*2+1)
        item=ep.category(text)
        exchanges=self.db.execute("select count(*) from current_events where kind='turn'").fetchone()[0]
        exact=(encounter.wording(self.db,text) or local_skill(self.db,text,body,item,related,exchanges)
               or event_fact(text))
        requested,local_only=(1,True) if exact else plan(self.db,text)
        allowed=(0,1) if requested is None else (requested,)
        try:
            # 3. Local appraisal, 4. attention budget, 5. learned action links.
            with decisions.for_policy(self.db,s.person) as policy:
                ticket,audit=encounter.begin(self.db,s.person,s.turns,cue,before,allowed,text,body.at,uniform)
            choice=audit['chosen']
            audit.update(sensors=before,obligation=requested is not None,cue=cue,
                         sources=[r['id'] for r in related],samples=counts,
                         latencyMs=round(1000*(time.monotonic()-started),3))
            evidence='fixed'
            if exact:
                reply,via,warn=exact,'本地技能',''
            else:
                contrast={} if requested is None else None
                reply,via,warn=(None,'本地','') if local_only else assist(
                    self.db,text,choice,body,related,self.transport,contrast=contrast)
                if reply is None:
                    def render(k):
                        form=turn_shape.Choice(self.db,k,audit['social']['observed'],exchanges) if requested is None else None
                        line=offline(self.db,text,k,related,exchanges,body,reaction=audit,selector=form)
                        return line,form
                    reply,measured=render(choice)
                    if requested is None:
                        # The alternative is only a deterministic rendering. No
                        # new prediction, sampling, body cost, journal or call.
                        other,alternate=render(1-choice)
                        if not visible(reply) or not visible(other):
                            raise Invalid('没有得到有效的本地措辞。')
                        # Cadence operates *inside* an action. It must never
                        # manufacture primary credit for synonyms or a shared
                        # phrase pool merely by changing one of the endings.
                        left,right=measured.initial(reply),alternate.initial(other)
                        shared=bool(measured.offered and measured.offered==alternate.offered)
                        if shared or not decisions.distinct(left,right):
                            reply,evidence=left,'same'
                        else:
                            evidence='local' if decisions.distinct(reply,other) else 'same'
                        observed=measured.committed(reply)
                        if observed and evidence=='local':audit.update(formRead=observed)
                elif contrast is not None:
                    evidence=contrast.get('creditKind','single')
                    if evidence=='pair':audit['verifiedPair']=contrast.get('verifiedPair') is True
            must(visible(reply) and len(reply)<=9000,'这次没有可显示的正文。')
            reply=reply.strip().replace('\r\n','\n').replace('\r','\n')
            must(all(ord(c)>=32 or c in '\t\n' for c in reply),'回复里有异常控制字符。')
            audit.update(via=via,creditKind=evidence,creditedPolicy=policy)
            token=secrets.token_hex(24)
            self.wait=dict(token=token,ticket=ticket,body=body,text=text,reply=reply,meta=audit,
                           item=item,notice=warn)
            return dict(draft=dict(token=token,text=text,reply=reply,via=via),notice=warn)
        except Exception:
            self.wait=None
            s.reload()
            raise

    def confirm(self,token,digest):
        w=self.wait
        if not w:
            row=self.db.execute("select response from events where receipt=? and kind='turn'",(token,)).fetchone()
            must(row and checksum(row[0])==digest,'这条回执不存在。')
            return self.view('这条消息已经结算。')
        must(token==w['token'] and digest==checksum(w['reply']),'显示内容和回执不匹配。')
        s=self.store
        try:
            before=w['body']
            # A reply is charged once, including its own social/self-sensing cost.
            displayed=before.project(self.clock())
            after=displayed.after(w['reply'])
            post=[after.energy,after.load]
            must(s.person.settle(w['ticket'],post),'动作结算失败。')
            meta=w['meta']
            meta.update(post=post)
            if displayed.at!=before.at:
                meta.update(inputAt=float(before.at),beforeDisplay=[displayed.energy,displayed.load])
            encounter.observed(s.person,meta,w['text'],after.at,post,w['reply'])
            with self.db:
                cur=self.db.execute("""insert into events(receipt,kind,ts,utterance,response,cue,meta,peer)
                                     values(?,'turn',?,?,?,?,?,?)""",
                                     (token,after.at,w['text'],w['reply'],meta['cue'],encode(meta),meta['peer']))
                ep.save_note(self.db,cur.lastrowid,w['item'])
                s.commit(after,s.turns+1)
            s.advance(after,s.turns+1)
            self.wait=None
        except Exception:
            self.wait=None
            s.reload()
            raise
        return self.view(w['notice'])

    def cancel(self,token):
        must(self.wait and token==self.wait['token'],'回执已失效。')
        self.wait=None
        # Roll back the whole speculative transition, including evidence from
        # the previous step. Retrying cannot cause a second personal update.
        self.store.reload()
        return self.view('已撤回未显示的响应。')

    def handle(self,q):
        must(type(q)==dict and type(q.get('op'))==str,'请求格式不符。')
        op=q['op']
        s=self.store
        if op=='confirm':return self.confirm(q.get('token'),q.get('digest'))
        if op=='cancel':return self.cancel(q.get('token'))
        must(not self.wait,'等待本轮显示回执。')
        if op=='hello':return self.view()
        if op=='status':return dict(state=self.status())
        if op=='receipt_status':
            # On a lost reply the UI may reconnect and ask exactly once. It
            # must not replay begin(), reissue a cloud request or settle again.
            token=q.get('token');digest=q.get('digest')
            must(q.get('uid')==s.uid and type(q.get('peer'))==int and q['peer']==encounter.active_id(self.db)
                 and isinstance(token,str) and re.fullmatch(r'[0-9a-f]{48}',token)
                 and isinstance(digest,str) and re.fullmatch(r'[0-9a-f]{64}',digest),'无法核对这条回执的归属。')
            row=self.db.execute("select response from current_events where kind='turn' and receipt=?",(token,)).fetchone()
            must(not row or checksum(row[0])==digest,'已结算的正文与本次显示不一致。请先核对经历。')
            return dict(settled=row is not None)
        if op=='begin':return self.begin(q.get('text'))
        if op=='care':return self.change_body(q.get('kind'))
        if op=='rhythm':
            must(not s.body.asleep,'请先叫醒 Dorothy。')
            on=q.get('enabled')
            must(type(on) is bool and q.get('uid')==s.uid and type(q.get('peer')) is int
                 and q['peer']==encounter.active_id(self.db),'请核对当前个体和对话对象。')
            with self.db:turn_shape.set_enabled(self.db,on)
            return self.view('已允许参考共同经历调整问句节奏。' if on else '已关闭问句节奏调整。既有对话记录保留。')
        if op=='contact':
            must(not s.body.asleep,'请先叫醒 Dorothy。')
            with self.db:msg=encounter.switch(self.db,q)
            return self.view(msg)
        if op=='trace':return dict(trace=encounter.detail(self.db))
        if op=='label':
            with self.db:msg=encounter.title(self.db,q)
            return self.view(msg)
        if op=='preview':
            must(not s.body.asleep,'请先叫醒 Dorothy。')
            import transcripts
            try:
                parsed=transcripts.parse(q.get('format'),q.get('text'))
            except transcripts.TranscriptError as e:raise Invalid(str(e)) from None
            must(isinstance(parsed,str) and parsed.strip() and len(parsed)<=12000,'没有可预览的正文。')
            return dict(preview=parsed)
        if op=='inbox':
            import inbox
            try:
                action=q.get('action')
                if action=='compare':
                    must(not s.body.asleep,'请先叫醒 Dorothy。')
                    from reading import compare
                    return expand(self.db,compare(self.db,q.get('query'),hints=q.get('hints',False)))
                if action=='lookup':
                    term=clean(q.get('query'),120)
                    must(term,'请填写查询词。')
                    return expand(self.db,dict(results=inbox.lookup(self.db,term,n=3)),literal=term)
                if action in ('fetch','preset','add'):must(not s.body.asleep,'请先叫醒 Dorothy。')
                return inbox.handle(self.db,q,self.clock())
            except inbox.InboxError as e:raise Invalid(str(e)) from None
        if op=='create':
            s.create(q.get('name'))
            return self.view('已新建空白个体，未复制经历或密钥。')
        if op=='select':
            s.select(q.get('id'))
            return self.view('已切换档案。')
        if op=='archive':
            import profile_archive as archive
            action=q.get('action')
            if action=='list':return dict(copies=archive.listing(s.root))
            if action=='save':return dict(saved=archive.create(s),copies=archive.listing(s.root),
                 notice='已在本机备份当前个体。不含服务配置、密钥和外界资料库。')
            if action=='restore':
                added=archive.restore(s.root,s.model,q.get('id'),q.get('name'))
                return dict(added=added,**self.view('已恢复为独立副本。当前档案没有变化。'))
            raise Invalid('未知的备份操作。')
        if op=='history':
            filter=q.get('filter','all')
            before=q.get('before',0)
            must(filter in ('all','pins','chat','care','hidden') and type(before)==int and 0<=before<2**62,'筛选条件有误。')
            return ep.timeline(self.db,clean(q.get('query',''),160),filter,before)
        if op=='edit':
            k=q.get('kind')
            must(k in ('pin','unpin','exclude','include') and type(q.get('id'))==int and 0<q['id']<2**62
                 and self.db.execute("select 1 from current_events where id=? and kind='turn'",(q['id'],)).fetchone(),
                 '记忆操作无效。')
            with self.db:ep.edit(self.db,q['id'],k)
            return self.view('已更新回忆范围。' if k in ('exclude','include') else '已更新收藏。')
        if op=='config':
            active=configure(self.db,q)
            return self.view('已开启语言协作。' if active else '设置已保存，当前只用本地。')
        if op=='off':
            with self.db:self.db.execute('update preferences set enabled=0,share=0')
            return self.view('已关闭外部模型和上下文共享。')
        if op=='forget':
            pid=q.get('provider')
            must(pid in CATALOG,'服务不存在。')
            with self.db:
                self.db.execute('delete from providers where provider=?',(pid,))
                self.db.execute('update preferences set enabled=0,share=0 where provider=?',(pid,))
            return self.view('已移除这个服务保存的密钥和设置。')
        if op=='test':
            must(not s.body.asleep,'请先叫醒 Dorothy。')
            result=complete(self.db,'只输出算术结果。','7 + 8 = ?',limit=512,transport=self.transport)
            if not re.fullmatch(r'\s*15[.。]?\s*',result):raise Offline('已连接，但未通过算术回执核对。')
            return dict(notice='连接成功。核对结果为 15，未发送聊天记录。')
        raise Invalid('没有这个操作。')
