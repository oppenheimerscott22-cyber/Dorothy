"""Build the integrated 2.1 + 2.2 client from the pinned model and source baseline."""
from pathlib import Path
import shutil, sys, zipfile, tempfile
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0,str(ROOT/"packaging"))
sys.path.insert(0,str(HERE))
import portable as portable
import shell
import wire_atlas
import wire_growth

TAG="2.2.0"
OUTPUT=ROOT/".portable-cache"/"integrated220"/"Dorothy"
MODULES=("hub","operations","quality","bridge","qq_actions","douyin_source","douyin_actions","desk_sync",
         "panel","qq_source","dy_inbox","public_choice","public_watch","timeline","studio","film","env_center","env_tools",
         "maintenance_view","render_policy","atlas","plasticity","personal_growth","growth_state",
         "experience_net","reflection","self_study")
patch=shell.patch


def wire(src):
    baseline(src)
    shutil.copyfile(HERE/"Channels.cs",src/"Channels.cs")
    wire_atlas.desktop(src)
    wire_growth.desktop(src)
    patch(src/"MainWindow.xaml",'<Button x:Name="UpdateButton"',
          '<Button x:Name="ChannelsButton" Content="专号与创作  ·  2.2" Click="ChannelsClick" '
          'Background="#244B43" Foreground="#EEF8F1" FontSize="12" Margin="0,6,0,0" MinHeight="28" Padding="3"/>'
          '<Button x:Name="EnvironmentButton" Content="环境管理中心" Click="EnvironmentClick" '
          'Background="Transparent" Foreground="#C4DED4" FontSize="12" Margin="0,4,0,0" MinHeight="28" Padding="3"/>'
          '<Button x:Name="UpdateButton"')
    patch(src/"MainWindow.xaml.cs","timer.Start();StartUpdates();","timer.Start();StartUpdates();StartCourier();")
    patch(src/"MainWindow.xaml.cs",'Title="Dorothy · 独立桌面版";','Title="Dorothy · 2.2.0 多渠道桌面版";')


def overlay(engine):
    for name in MODULES:
        shutil.copyfile(HERE/(name+".py"),engine/(name+".py"))
    patch(engine/"ipc.py","                    result=app.handle(q)",'''                    if isinstance(q,dict) and q.get("op")=="channel_tick":
                        from desk_sync import poll
                        result=poll(app)
                    else:
                        result=app.handle(q)''')
    patch(engine/"core.py","class Desktop:","class Desktop:\n    v5f_local=True")
    patch(engine/"core.py","def begin(self,text,*,uniform=None):","def begin(self,text,*,uniform=None,channel_local=False):")
    patch(engine/"core.py","if local_only else assist(","if (channel_local or local_only) else assist(")
    # Platform turns are available to the same verified contact locally. Never add
    # them to an LLM prompt as history, even when desktop context sharing is on.
    patch(engine/"language.py","and excluded=0 order by id desc limit 4",
          "and excluded=0 and json_extract(meta,'$.channel') is null order by id desc limit 4")
    patch(engine/"language.py","        data['related']=",'''        def desktop_only(item):
            return bool(db.execute("""select 1 from current_events where id=? and excluded=0
                 and json_extract(meta,'$.channel') is null""",(item.get('id'),)).fetchone())
        data['related']=''')
    patch(engine/"language.py","related[:3] if (r:=","related[:3] if desktop_only(item) and (r:=")
    patch(engine/"language.py","pinned(db,3) if (r:=","pinned(db,3) if desktop_only(item) and (r:=")
    wire_atlas.engine(engine)
    wire_growth.engine(engine)


baseline=shell.wire
import bundle_panel


def prepare(folder):
    assert folder.resolve()==folder and not (folder/"local").exists()
    assert (folder/"version.txt").read_text("ascii").strip()=="v"+TAG
    for name in (*wire_atlas.RESET,*wire_growth.RESET):
        shutil.copyfile(ROOT/"Dorothy"/"engine"/name,folder/"engine"/name)
    overlay(folder/"engine")
    if not (folder/"runtime"/"_tkinter.pyd").exists():
        bundle_panel.install(folder)
    guide=(HERE/"README.md").read_text("utf8").split("## 构建")[0]
    (folder/"使用说明.txt").write_text("Dorothy 2.2.0 · 解压后双击最外层 Dorothy.exe\n"
        "更新时请完整保留 local 文件夹。专号与创作功能默认关闭。\n\n"+guide,encoding="utf-8-sig")


def verify(folder, ui):
    portable.test(folder,ui,min_checks=187)
    py=folder/"runtime"/"python.exe"
    run=portable.run
    run(py,"-I","-B","-X","utf8",folder/"engine"/"panel.py","--self-test",cwd=folder)
    run(py,"-I","-B","-X","utf8",folder/"engine"/"env_center.py","--self-test",cwd=folder)
    if ui:
        run(py,"-I","-B","-X","utf8",HERE/"run_v5f.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_atlas.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_growth.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_joint.py",folder)
        run(sys.executable,"-I","-B","-X","utf8",HERE/"verify_legacy.py",folder,"--focused")
        run(sys.executable,"-I","-B","-X","utf8",HERE/"run_ipc_v5f.py",folder)
    assert not (folder/"local").exists()


def package(folder):
    portable.OUT.mkdir(exist_ok=True)
    archive=portable.OUT/("Dorothy-"+TAG+"-windows-x64.zip")
    assert not (folder/"local").exists()
    with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                assert f.resolve()==f and f.suffix.lower() not in (".db",".dory",".dpapi",".log",".pyc",".lnk",".env")
                z.write(f,"Dorothy/"+f.relative_to(folder).as_posix())
    with tempfile.TemporaryDirectory(prefix="Dorothy 解压 ",dir=portable.CACHE) as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        extracted=Path(tmp)/"Dorothy"
        verify(extracted,True)
        portable.run(sys.executable,"-I","-B","-X","utf8",ROOT/"packaging"/"check_migration.py",
                     extracted,archive,"v2.0.1")
    digest=portable.sha(archive)+"  "+archive.name
    archive.with_suffix(".zip.sha256").write_text(digest+"\n","ascii")
    print("Verified",digest,archive.stat().st_size,flush=True)


if __name__=="__main__":
    portable.VERSION=TAG
    portable.CACHE.mkdir(exist_ok=True,parents=True)
    shell.wire=wire
    if sys.argv[1:]==["release"]:
        portable.build_shell()
        with tempfile.TemporaryDirectory(dir=portable.CACHE) as tmp:
            folder=Path(tmp)/"Dorothy"
            portable.assemble(folder)
            prepare(folder)
            verify(folder,False)
            package(folder)
    elif sys.argv[1:] in (["refresh"],["refresh","zip"]):
        # Local developer shortcut for a clean, already compiled staging tree.
        prepare(OUTPUT)
        if "zip" in sys.argv:
            package(OUTPUT)
        else:
            verify(OUTPUT,False)
    else:
        raise SystemExit("Use: py -3.14 -I -B -X utf8 continuity/build_v5f.py release")
