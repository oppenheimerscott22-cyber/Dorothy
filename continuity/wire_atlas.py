"""Auditable, exact overlays; the reproducible Dorothy/ baseline stays untouched."""
from pathlib import Path
import shutil
import shell

patch=shell.patch
HERE=Path(__file__).resolve().parent
RESET=("ipc.py","core.py","language.py","episodes.py","dialogue.py","skills.py","storage.py")


def desktop(src):
    shutil.copyfile(HERE/"Atlas.cs",src/"Atlas.cs")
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
          '1=>"回看原话、收藏或排除回忆",\n            7=>"追溯关联、巩固和更正",')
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
        if op in ('contact','select','create','edit','care'):
            self.atlas.clear()
        if op=='hello':return self.view()''')
    patch(core,"            k=q.get('kind')",'''            if 'uid' in q or 'peer' in q:
                must(not s.body.asleep and q.get('uid')==s.uid and type(q.get('peer')) is int and
                     q['peer']==encounter.active_id(self.db),'请确认当前档案、对话对象和清醒状态。')
            k=q.get('kind')''')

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
