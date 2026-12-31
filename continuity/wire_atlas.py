"""Auditable, exact overlays; the reproducible Dorothy/ baseline stays untouched."""
from pathlib import Path
import shutil
import shell

patch=shell.patch
HERE=Path(__file__).resolve().parent
RESET=("ipc.py","core.py","language.py","episodes.py","dialogue.py","skills.py","storage.py")


def _memory_controls(src):
    # Capture the owner of the displayed rows, not the currently selected
    # profile when a delayed WPF callback eventually fires. Two profiles can
    # both have an event #1. The engine independently validates the receipt.
    chat=src/"Conversation.cs"
    tags=src/"Relationships.cs"
    sky=src/"Atlas.cs"
    test=src/"Verification.cs"
    patch(chat,"    private async Task LoadHistory(bool more){",'''    private readonly record struct MemoryOwner(string Uid,int Peer);
    private MemoryOwner ViewedOwner=>new(current,peer);
    private bool CanEditMemory(MemoryOwner owner)=>owner==ViewedOwner&&!state.O("body").B("asleep");
    private async Task LoadHistory(bool more){
        var owner=ViewedOwner;''')
    patch(chat,'new{op="history",query=','new{op="history",uid=owner.Uid,peer=owner.Peer,query=')
    patch(chat,"        lastSearch=query;lastFilter=filter;",
          "        if(owner!=ViewedOwner||closing)return;\n        lastSearch=query;lastFilter=filter;")
    patch(chat,"async(_,_)=>await Run(()=>LoadHistory(true))",
          "async(_,_)=>{if(owner==ViewedOwner)await Run(()=>LoadHistory(true));}")
    patch(chat,"CaptionEditor(block,row,actions);","CaptionEditor(block,row,actions,owner);")
    patch(chat,'EditMemory(id,pinned?"unpin":"pin")));',
          '''EditMemory(id,pinned?"unpin":"pin",owner)));
                    pin.IsEnabled=CanEditMemory(owner);''')
    patch(chat,'EditMemory(id,excluded?"include":"exclude")));',
          'EditMemory(id,excluded?"include":"exclude",owner))).IsEnabled=CanEditMemory(owner);')
    patch(tags,"CaptionEditor(Panel block,JsonObject row,Panel actions){",
          "CaptionEditor(Panel block,JsonObject row,Panel actions,MemoryOwner owner){")
    patch(tags,"TagEvent(id,kind,text,true)));",
          "TagEvent(id,kind,text,true,owner)));\n            del.IsEnabled=CanEditMemory(owner);")
    patch(tags,'TagEvent(id,type.SelectedIndex==0?"moment":"bond",input.Text,false));',
          '''TagEvent(id,type.SelectedIndex==0?"moment":"bond",input.Text,false,owner));
        field.IsEnabled=CanEditMemory(owner);''')
    patch(tags,"if(panel.IsVisible)input.Focus();","if(panel.IsVisible&&CanEditMemory(owner))input.Focus();")
    for file,signature in (
        (tags,'AddExperienceLinks(Panel host,JsonArray numbers,string label=""){'),
        (sky,"AtlasCard(JsonObject n){"),
        (sky,"AtlasRow(JsonObject item){"),
        (sky,"AtlasMap(JsonObject center,JsonArray links){"),
    ):
        patch(file,signature,signature+"\n        var owner=ViewedOwner;")
    for file in (tags,sky):
        patch(file,"async(_,_)=>await OpenExperience(id)",
              "async(_,_)=>{if(owner==ViewedOwner)await OpenExperience(id);}")
    patch(sky,"async(_,_)=>await FollowMemory(id)",
          "async(_,_)=>{if(owner==ViewedOwner)await FollowMemory(id);}")
    patch(sky,"if(main)await OpenExperience(id);else await FollowMemory(id);",
          "if(owner!=ViewedOwner)return;if(main)await OpenExperience(id);else await FollowMemory(id);")
    patch(sky,'EditAtlas(id,n.B("pinned")?"unpin":"pin")','EditAtlas(id,n.B("pinned")?"unpin":"pin",owner)')
    patch(sky,'async(_,_)=>await DraftRevision(id)','async(_,_)=>{if(CanEditMemory(owner))await DraftRevision(id);}')
    patch(sky,'Add(actions,Btn("排除",async(_,_)=>{',
          'Add(actions,Btn("排除",async(_,_)=>{\n            if(!CanEditMemory(owner))return;')
    patch(sky,'await EditAtlas(id,"exclude");','await EditAtlas(id,"exclude",owner);')
    for file,method,params,old,new in (
        (chat,"EditMemory","int id,string kind",'op="edit",id,kind','op="edit",uid=owner.Uid,peer=owner.Peer,id,kind'),
        (tags,"TagEvent","int id,string domain,string name,bool remove",'op="label",id,domain','op="label",uid=owner.Uid,peer=owner.Peer,id,domain'),
        (sky,"EditAtlas","int id,string kind",'op="edit",uid=current,peer,id,kind','op="edit",uid=owner.Uid,peer=owner.Peer,id,kind'),
    ):
        signature="    private Task "+method+"("+params
        patch(file,signature+")=>Run(async()=>{",
              signature+",MemoryOwner owner)=>Run(async()=>{\n        if(!CanEditMemory(owner))return;")
        patch(file,old,new)
    # No ownerless UI write overload, including in the compiled verification code.
    for kind in ("pin","unpin"):
        patch(sky,f'EditAtlas(selected,"{kind}")',f'EditAtlas(selected,"{kind}",ViewedOwner)')
    for call in ('EditMemory(hit,"exclude"', 'EditMemory(hit,"include"', 'EditMemory(hit,"pin"',
                 'EditMemory(oldAlias,"include"', 'EditMemory(oldAlias,"pin"',
                 'TagEvent(last,"moment","期待",false', 'TagEvent(last,"moment","紧张",false',
                 'TagEvent(last,"bond","友情",false', 'TagEvent(earlierNote,"moment","愉快",false',
                 'TagEvent(oldAlias,"moment","紧张",false'):
        patch(test,call+");",call+",ViewedOwner);")
    restart='        Expect(state.I("turns")==22&&state.O("body").B("asleep"),"restart");'
    patch(test,restart+'\n        await Care("wake");',restart+'''
        await Navigate(routeOrder[1]);
        var sleepingOwner=ViewedOwner;
        static IEnumerable<Button> HistoryButtons(DependencyObject node){
            if(node is Button b)yield return b;
            foreach(var child in LogicalTreeHelper.GetChildren(node).OfType<DependencyObject>())
                foreach(var button in HistoryButtons(child))yield return button;
        }
        var mutations=HistoryButtons(Timeline).Where(b=>b.Content is "收藏原话" or "取消收藏" or "不再回忆" or "恢复回忆" or "留下描述").ToList();
        Expect(mutations.Count>0&&mutations.All(b=>!b.IsEnabled)&&!CanEditMemory(sleepingOwner),"sleep leaves history readable but disables edits");
        await Navigate(0);
        await Care("wake");
        Expect(CanEditMemory(sleepingOwner)&&!CanEditMemory(new("stale",peer))&&!CanEditMemory(new(current,peer+1)),
               "wake enables edits only on the displayed profile and peer");''')


def desktop(src):
    shutil.copyfile(HERE/"Atlas.cs",src/"Atlas.cs")
    _memory_controls(src)
    main=src/"MainWindow.xaml.cs"
    patch(src/"MainWindow.xaml",'<Grid x:Name="History" Visibility="Collapsed">',
          '<Grid x:Name="AtlasGrid" Visibility="Collapsed"/>\n        <Grid x:Name="History" Visibility="Collapsed">')
    patch(main,'"感受与关系","外界"];','"感受与关系","外界","记忆星图"];')
    # Keep Ctrl+1 through Ctrl+7 stable even though the new view follows History.
    patch(main,"routeOrder=[0,1,2,5,6,3,4];","routeOrder=[0,1,2,5,6,3,4,7];")
    patch(main,"foreach(int index in routeOrder)","foreach(int index in new int[]{0,1,7,2,5,6,3,4})")
    patch(main,"e.Key<=Key.D7","e.Key<=Key.D8")
    patch(main,'views=[Chat,History,Growth,Models,Profiles,Relations,World];',
          'InitAtlas();\n        views=[Chat,History,Growth,Models,Profiles,Relations,World,AtlasGrid];')
    patch(main,r'"\uE774"};',r'"\uE774","\uE8F1"};')
    patch(main,'1=>"回看原话、收藏或排除回忆",',
          '1=>state.O("body").B("asleep")?"休眠中 · 可查看经历，叫醒后再修改":"回看原话、收藏或排除回忆",\n            7=>"追溯关联、巩固和更正",')
    patch(main,"i is 0 or 1 or 2 or 5?","i is 0 or 1 or 2 or 5 or 7?")
    patch(main,"if(i==6)await OpenShelf();","if(i==6)await OpenShelf();\n        if(i==7)await SearchAtlas();")
    patch(main,"ForgetText(Input);ForgetText(Search);ForgetText(NewName);",
          "ForgetText(Input);ForgetText(Search);ForgetText(NewName);ResetAtlas();")
    test=src/"Verification.cs"
    patch(test,"        var summary=JsonSerializer.Serialize(",
          "        await VerifyAtlasJourney();\n        var summary=JsonSerializer.Serialize(")
    patch(test,'        await Snapshot("06-growth");',
          '        await Snapshot("06-growth");\n        await VerifyAtlas();')
    patch(test,'        Expect(Insights.Children.Count>1,"growth with an empty contact");',
          '''        Expect(Insights.Children.Count>1,"growth with an empty contact");
        await Navigate(7);
        Expect(atlasData!.I("total")==0&&atlasFocus==0&&atlasSearch.Text==""&&!atlasSearch.CanUndo,"atlas empty contact, no undo");''')


def engine(root):
    core=root/"core.py"
    # Raw IPC writes always need both identifiers. The direct, in-process
    # legacy API can still edit its own current conversation when awake.
    patch(root/"ipc.py","                if app is not None:\n",'''                if app is not None:
                    if isinstance(q,dict) and q.get('op') in ('edit','label') and not ('uid' in q and 'peer' in q):
                        raise Invalid('请核对当前个体和对话对象。')
''')
    patch(core,"import episodes as ep","import episodes as ep\nfrom atlas import Atlas")
    patch(core,"self.store=Store(root,model,clock,active)","self.store=Store(root,model,clock,active)\n        self.atlas=Atlas()")
    patch(core,"        self.store.close()","        self.atlas.clear()\n        self.store.close()")
    patch(core,"        cue,overlap,related=ep.evidence(self.db,text)",'''        memory=self.atlas.recall(self.db,s,encounter.active_id(self.db),text,body.at,channel_local)
        if memory.issue:return dict(self.view(memory.issue),retainDraft=True)
        cue,overlap,related=memory.cue,memory.overlap,memory.related''')
    patch(core,"exact=(encounter.wording","exact=(memory.exact or encounter.wording")
    patch(core,"            evidence='fixed'","            memory.annotate(audit)\n            evidence='fixed'")
    patch(core,"if (channel_local or local_only) else assist(",
          "if (channel_local or local_only or memory.no_cloud) else assist(")
    patch(core,"self.db,text,choice,body,related,self.transport,contrast=contrast)",
          "self.db,text,choice,body,memory.shared,self.transport,contrast=contrast)")
    patch(core,"        if op=='hello':return self.view()",'''        if op=='atlas':
            return self.atlas.page(self.db,s,encounter.active_id(self.db),q,self.clock())
        if op in ('edit','label'):
            must(not s.body.asleep,'请先叫醒 Dorothy。')
        if op in ('edit','label','history') and ('uid' in q or 'peer' in q):
            must(q.get('uid')==s.uid and type(q.get('peer')) is int and
                 q['peer']==encounter.active_id(self.db),'请核对当前个体和对话对象。')
        if op in ('contact','select','create','edit','care'):
            self.atlas.clear()
        if op=='hello':return self.view()''')

    # Keep the original candidate window for cloud sharing. It may shrink but
    # never expand because a local long-term match was discovered.
    ep=root/"episodes.py"
    patch(ep,"def evidence(db,text):","def evidence(db,text,*,weight=None,legacy=None):")
    patch(ep,"    scored=[]\n    clusters","    scored=[]\n    unfiltered=[]\n    clusters")
    patch(ep,"        clusters[c].append(a)",'''        if legacy is not None and a>0:
            unfiltered.append((a*(1.+.16*pinned+.04*math.log1p(min(16,cycles))),i,ts,body,pinned))
        if weight is not None:
            factor=weight(i)
            if not factor:continue
            a*=factor
        clusters[c].append(a)''')
    patch(ep,"    return cue,overlap,related",'''    if legacy is not None:
        legacy.extend(dict(id=i,ts=t,quote=cut(u,140),pinned=bool(p))
                      for s,i,t,u,p in sorted(unfiltered,reverse=True)[:4] if s>=.19)
    return cue,overlap,related''')
    # The functions live only on the connection, not inside the archived schema.
    # Standalone maintenance tools get no shared material before a scoped turn.
    patch(root/"storage.py","    db.execute('pragma trusted_schema=off')",'''    db.execute('pragma trusted_schema=off')
    db.create_function("atlas_ok",1,lambda i:0)
    db.create_function("atlas_share",1,lambda i:0)''')
    lang=root/"language.py"
    patch(lang,"recent=db.execute(\"\"\"select utterance from current_events",
               "recent=db.execute(\"\"\"select id,utterance from current_events")
    patch(lang,"for raw, in reversed(recent) if not private_value(raw)",
               'for i,raw in reversed(recent) if not private_value(raw) and db.execute("select atlas_share(?)",(i,)).fetchone()[0]')
    patch(lang,"select 1 from current_events where id=? and excluded=0",
               "select 1 from current_events where id=? and excluded=0 and atlas_share(id)")
    for key in ("3","6"):
        prev="WHERE kind='turn' AND excluded=0 ORDER BY id DESC LIMIT "+key
        patch(root/"dialogue.py",prev,prev.replace("ORDER BY","AND atlas_ok(id) ORDER BY"))
    patch(root/"dialogue.py","WHERE id=? AND kind='turn' AND excluded=0",
          "WHERE id=? AND kind='turn' AND excluded=0 AND atlas_ok(id)")
    skills=root/"skills.py"
    # Check the exact last receipt. Do not fall through to an older line
    # when a local feedback, investigation or correction cannot be shared.
    patch(skills, '        q=db.execute("select ts,utterance from current_events where kind=\'turn\' and excluded=0 order by id desc limit 1").fetchone()',
          '''        q=db.execute("select ts,utterance,id from current_events where kind='turn' and excluded=0 order by id desc limit 1").fetchone()
        if q and not db.execute("select atlas_ok(?)",(q[2],)).fetchone()[0]:return PRIVATE_HISTORY''')
    patch(skills,r"""        q=pinned(db,5)
        if not q:return '还没有明确记下的事。说“记住：……”就可以留一条。'
        entries=[cut(r[1],90) for x in q if (r:=checked_excerpt(db,x,saved=True))]
        if not entries:return PRIVATE_HISTORY
        return ('你让我记下的有：\n'+'\n'.join('· '+v for v in entries)
                + ('\n还有原话可能含私人信息，请到「经历」核对。' if len(entries)<len(q) else ''))""",
          """        from atlas import saved_recall
        return saved_recall(db)""")
    patch(skills,"还没找到能对上的原话。你能给我一个当时说过的词吗？",
          "还没找到能对上的原话。可以到「经历」核对，或者给我一个当时说过的词。")
    patch(skills,"and instr(lower(utterance),lower(?))>0 order by id desc limit 1",
                 "and atlas_ok(id) and instr(lower(utterance),lower(?))>0 order by id desc limit 1")
