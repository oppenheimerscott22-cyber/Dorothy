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
          """        if 'v2' in m:
            from personal_growth import valid_audit
            _check(valid_audit(m['v2']))
        if 'creditKind' in m:""")
    core = root / "core.py"
    patch(core, "from atlas import Atlas", "from atlas import Atlas\nfrom personal_growth import Growth")
    patch(core, "        self.atlas=Atlas()", "        self.atlas=Atlas()\n        self.growth=Growth()")
    patch(core, "        self.atlas.clear()\n        self.store.close()",
          "        self.atlas.clear()\n        self.growth.clear()\n        self.store.close()")
    patch(core, "            state.update(people=s.people()", """            if self.growth.opened:
                state["adaptation"]=self.growth.summary(self.atlas,s,state["peer"])
            state.update(people=s.people()""")
    patch(core, "            with decisions.for_policy(self.db,s.person) as policy:",
          """            with (self.growth.bind(s,self.atlas.index,encounter.active_id(self.db),
                                   before,text,requested is None) as probe,
                  decisions.for_policy(self.db,s.person) as policy):""")
    patch(core, "            token=secrets.token_hex(24)", """            self.growth.annotate(probe,audit)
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
    patch(src/"MainWindow.xaml.cs", '2=>"只描述已经发生的变化",',
          '2=>"查看个人适配和变化依据",')
    patch(src/"MainWindow.xaml.cs", "        if(i==2)Visualize();",
          """        if(i==2)await Run(async()=>Render(await engine.Ask(
            new{op="growth",action="show",uid=current,peer})));""")
    patch(src/"Growth.cs", "        var habit=new StackPanel();",
          """        PersonalPanel(state.O("adaptation"),b.B("asleep"));
        var habit=new StackPanel();""")
    patch(src/"Verification.cs", "        await VerifyAtlasJourney();",
          """        await VerifyAtlasJourney();
        await VerifyPersonalGrowth();""")
