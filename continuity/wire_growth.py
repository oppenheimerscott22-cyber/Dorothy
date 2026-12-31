"""Exact, fail-closed V2 overlays for the pinned seven-layer desktop."""
from pathlib import Path
import shutil

from shell import patch

HERE = Path(__file__).resolve().parent
RESET = ("plastic.py", "domain_head.py", "affinity.py", "profile_archive.py")


def engine(root):
    plastic = root / "plastic.py"
    patch(plastic, "        self.xx=np.zeros", """        self.controls={}
        self.xx=np.zeros""")
    patch(plastic, "return dict(xx=self.xx.tolist()", """return dict(**({'v2': self.controls} if self.controls else {}),xx=self.xx.tolist()""")
    patch(plastic, "        if not record: return s", """        if not record: return s
        if 'v2' in record:
            from personal_growth import controls
            s.controls=controls(record['v2'])""")
    patch(root/"storage.py", "        person.social=Resonance.load(saved['resonance'])",
          """        if person.adapter.controls:
            owners={str(i) for i, in db.execute("select id from contacts")}
            maximum=db.execute("select coalesce(max(id),0) from events").fetchone()[0]
            must(all(k in owners and v[1]<=maximum for k,v in person.adapter.controls.items()),
                 '个人适配的对象或起点与经历不符。')
        person.social=Resonance.load(saved['resonance'])""")
    head = root / "domain_head.py"
    patch(head, "    def forward(self,rows,prior):", "    def forward(self,rows,prior,trace=None):")
    patch(head, "        correction,conserve=self.net(u).chunk(2,-1)", """        if trace is None:
            outputs=self.net(u)
        else:
            for j,layer in enumerate(self.net):
                if j==4:trace.append(u)
                u=layer(u)
            outputs=u
        correction,conserve=outputs.chunk(2,-1)""")
    patch(head, "        corrected=self.head(x,mean)\n        updated=var*self.head.cal",
          """        growth=getattr(self,'personal_v2',None)
        trace=[] if growth is not None else None
        corrected=self.head(x,mean,trace)
        updated=var*self.head.cal
        if growth is not None:
            corrected=growth.project(trace[0],corrected,updated)""")
    patch(root/"affinity.py", "        chosen=int(u>=final[0])",
          """        growth=getattr(session.shared.mixer,'personal_v2',None)
        if growth is not None:
            if len(allowed)!=2:raise ValueError('personal policy needs two choices')
            final,base,erase=growth.policy(table,signal,u,final,base,erase)
        chosen=int(u>=final[0])""")
    patch(root/"profile_archive.py", "        if 'creditKind' in m:",
          """        from situated import valid_extras
        _check(valid_extras(m,text))
        if 'v22' in m:
            from reflection import valid_record
            _check(valid_record(m['v22'],i,text,m))
        if 'v2' in m:
            from personal_growth import valid_audit
            _check(valid_audit(m['v2']))
        if 'creditKind' in m:""")
    patch(root/"profile_archive.py", "def _crosscheck(db):",
          '''def _crosscheck(db):
    # A historical correction/check may refer to a now-excluded event.
    # It must never point to a different person, a future or a care event.
    _check(not db.execute("""SELECT 1 FROM events e
        LEFT JOIN events s ON s.id=coalesce(json_extract(e.meta,'$.v22.source'),
                          json_extract(e.meta,'$.v22.defer'),json_extract(e.meta,'$.v22.goal'))
        WHERE (json_extract(e.meta,'$.v22.source')>0 OR json_extract(e.meta,'$.v22.goal')>0
               OR json_extract(e.meta,'$.v22.defer')>0)
        AND (s.id IS NULL OR s.peer!=e.peer OR s.kind!='turn' OR s.id>=e.id
             OR json_extract(s.meta,'$.channel') IS NOT NULL
             OR (coalesce(json_extract(e.meta,'$.v22.goal'),json_extract(e.meta,'$.v22.defer'))>0 AND
                 json_extract(s.meta,'$.v22.source') IS NULL)) LIMIT 1""").fetchone())''')
    core = root / "core.py"
    patch(core, "from atlas import Atlas", "from atlas import Atlas\nfrom personal_growth import Growth")
    patch(core, "        self.atlas=Atlas()", "        self.atlas=Atlas()\n        self.growth=Growth()")
    patch(core, "        self.atlas.clear()\n        self.store.close()",
          "        self.atlas.clear()\n        self.growth.clear()\n        self.store.close()")
    patch(core, "            state.update(people=s.people()", """            if self.growth.opened:
                state["adaptation"]=self.growth.summary(self.atlas,s,state["peer"])
            state.update(people=s.people()""")
    patch(core, "        exact=(memory.exact or encounter.wording",
          """        direct,source=self.growth.direct(self.atlas,s,encounter.active_id(self.db),
                                         text,body.at,channel_local,linked_feedback)
        exact=(memory.exact or direct or encounter.wording""")
    patch(core, "        allowed=(0,1) if requested is None else (requested,)",
          """        receipt_reply=bool(source and ('source' in source or 'feedback24' in source))
        if receipt_reply:
            # Both choices have exactly the same local acknowledgement.
            # It is neither a forced task nor evidence for a motor.
            requested,local_only=None,True
        if source and 'defer' in source:
            requested,local_only=0,True
        allowed=(0,1) if requested is None else (requested,)""")
    patch(core, "            evidence='fixed'", "            evidence='same' if receipt_reply else 'fixed'")
    patch(core, "            with decisions.for_policy(self.db,s.person) as policy:",
          """            with (self.growth.bind(s,self.atlas.index,encounter.active_id(self.db),
                                   before,text,requested is None and not receipt_reply,channel_local,linked_feedback) as probe,
                  decisions.for_policy(self.db,s.person) as policy):
                checking=self.growth.planning(probe,text,body,local_only)""")
    patch(core, "if (channel_local or local_only or memory.no_cloud) else assist(",
          "if (checking or channel_local or local_only or memory.no_cloud) else assist(")
    patch(core, "                        if observed and evidence=='local':audit.update(formRead=observed)",
          """                        if observed and evidence=='local':audit.update(formRead=observed)
                        if checking and evidence=='local':
                            reply=self.growth.realize(probe,reply,other,choice,audit)""")
    patch(core, "            token=secrets.token_hex(24)", """            self.growth.annotate(probe,audit,source)
            token=secrets.token_hex(24)""")
    patch(core, "                s.commit(after,s.turns+1)",
          """                self.growth.checkpoint(s,self.atlas,meta)
                s.commit(after,s.turns+1)""")
    patch(core, "            with self.db:ep.edit(self.db,q['id'],k)", """            with self.db:
                ep.edit(self.db,q['id'],k)
                if k in ('include','exclude'):
                    import growth_state
                    growth_state.drop(self.db,encounter.active_id(self.db))""")
    patch(core, "            self.wait=None\n            s.reload()\n            raise\n        return self.view(w['notice'])",
          """            self.wait=None
            self.growth.clear()
            self.atlas.clear()
            s.reload()
            raise
        return self.view(w['notice'])""")
    patch(core, "        if op=='atlas':", """        if op=='growth':
            return self.view(self.growth.action(s,encounter.active_id(self.db),q))
        if op=='atlas':""")
    patch(core, """        if op in ('contact','select','create','edit','care'):
            self.atlas.clear()""", """        if op in ('contact','select','create','edit','care'):
            self.growth.clear()
            self.atlas.clear()""")


def desktop(src):
    shutil.copyfile(HERE/"PersonalGrowth.cs", src/"PersonalGrowth.cs")
    shutil.copyfile(HERE/"SelfReflection.cs", src/"SelfReflection.cs")
    shutil.copyfile(HERE/"ContextGrowth.cs", src/"ContextGrowth.cs")
    # Pause/resume deliberately do not increment the turn version. Also bind
    # the rendered adaptation object, so a detached button cannot change a
    # newer panel even after switching back to the same profile and peer.
    personal = src/"PersonalGrowth.cs"
    patch(personal, '        var toggle=Add(actions,Btn(paused?"恢复个人适配":"暂停个人适配",async(_,_)=>await ChangeLearning(paused?"resume":"pause")));',
          '''        var displayed=ViewedOwner;
        int displayedVersion=state.I("version");
        Task ChangeDisplayedLearning(string action){
            if(page!=2||!CanEditMemory(displayed)||state.I("version")!=displayedVersion||
               !ReferenceEquals(data,state["adaptation"]))return Task.CompletedTask;
            return ChangeLearning(action);
        }
        var toggle=Add(actions,Btn(paused?"恢复个人适配":"暂停个人适配",async(_,_)=>await ChangeDisplayedLearning(paused?"resume":"pause")));''')
    patch(personal, 'Btn("重新积累",async(_,_)=>await ChangeLearning("restart"))',
          'Btn("重新积累",async(_,_)=>await ChangeDisplayedLearning("restart"))')
    paused = '        Expect(Read().B("paused")&&state.I("turns")==turns&&state.I("version")==version,"pause is not an extra turn");'
    patch(personal, paused, paused+'''
        var staleToggle=Control("PersonalToggle");
        await Navigate(routeOrder[1]);
        bool sawHistory=page==1&&Timeline.Children.Count>1;
        await Navigate(routeOrder[7]);
        bool sawAtlas=page==7&&atlasData!=null;
        await Navigate(routeOrder[2]);
        staleToggle.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Expect(sawHistory&&sawAtlas&&page==2&&!busy&&Read().B("paused")&&
               state.I("version")==version&&state.I("turns")==turns,
               "history, atlas and growth shortcut routes preserve pause and ignore detached controls");''')
    patch(src/"MainWindow.xaml.cs", '2=>"只描述已经发生的变化",',
          '2=>"查看自我判断、目标与学习证据",')
    patch(src/"MainWindow.xaml.cs", "        if(i==2)Visualize();",
          """        if(i==2)await Run(async()=>Render(await engine.Ask(
            new{op="growth",action="show",uid=current,peer})));""")
    patch(src/"Growth.cs", "        var habit=new StackPanel();",
          """        SelfPanel(state.O("adaptation"),b.B("asleep"));
        ContextPanel(state.O("adaptation"),b.B("asleep"));
        PersonalPanel(state.O("adaptation"),b.B("asleep"));
        var habit=new StackPanel();""")
    patch(src/"Verification.cs", "        await VerifyAtlasJourney();",
          """        await VerifyAtlasJourney();
        await VerifyPersonalGrowth();
        await VerifySelfReflection();
        await VerifyContextGrowth();""")
