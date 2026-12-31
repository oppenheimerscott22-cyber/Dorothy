"""Build the integrated 2.3 + 2.4 client from the pinned model and source baseline."""
from pathlib import Path
import shutil, sys, zipfile, tempfile
if not __debug__:
    raise RuntimeError("Portable checks require Python assertions. Remove -O/-OO.")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0,str(ROOT/"packaging"))
sys.path.insert(0,str(HERE))
import portable as portable
import shell
import wire_atlas
import wire_growth

TAG="2.4.0"
OUTPUT=ROOT/".portable-cache"/"integrated240"/"Dorothy"
MODULES=("hub","operations","quality","bridge","qq_actions","douyin_source","douyin_actions","desk_sync",
         "panel","qq_source","dy_inbox","public_choice","public_watch","timeline","studio","film","env_center","env_tools",
         "maintenance_view","render_policy","atlas","plasticity","personal_growth","growth_state",
         "experience_net","reflection","self_study","situated","consolidation","long_view")
patch=shell.patch


def wire(src):
    baseline(src)
    shutil.copyfile(HERE/"Channels.cs",src/"Channels.cs")
    wire_atlas.desktop(src)
    wire_growth.desktop(src)
    patch(src/"MainWindow.xaml",'<Button x:Name="UpdateButton"',
          '<Button x:Name="ChannelsButton" Content="专号与创作  ·  2.4" Click="ChannelsClick" '
          'Background="#244B43" Foreground="#EEF8F1" FontSize="12" Margin="0,6,0,0" MinHeight="28" Padding="3"/>'
          '<Button x:Name="EnvironmentButton" Content="环境管理中心" Click="EnvironmentClick" '
          'Background="Transparent" Foreground="#C4DED4" FontSize="12" Margin="0,4,0,0" MinHeight="28" Padding="3"/>'
          '<Button x:Name="UpdateButton"')
    patch(src/"MainWindow.xaml.cs","timer.Start();StartUpdates();","timer.Start();StartUpdates();StartCourier();")
    patch(src/"MainWindow.xaml.cs",'Title="Dorothy · 独立桌面版";',f'Title="Dorothy · {TAG} 多渠道桌面版";')


def wire_preview(src):
    # Independent of archive completeness: losing a loose marker must
    # never re-enable normal updates or the installed account manager.
    wire(src)
    patch(src/"Updates.cs",
          'readonly bool IsPreview=File.Exists(Path.Combine(ProgramRoot,"engine","isolated.preview"));',
          'readonly bool IsPreview=true;')


def overlay(engine):
    for name in MODULES:
        shutil.copyfile(HERE/(name+".py"),engine/(name+".py"))
    patch(engine/"ipc.py","                    result=app.handle(q)",'''                    if isinstance(q,dict) and q.get("op")=="channel_tick":
                        from desk_sync import poll
                        result=poll(app)
                    else:
                        result=app.handle(q)''')
    patch(engine/"core.py","class Desktop:","class Desktop:\n    v5f_local=True")
    patch(engine/"core.py","def begin(self,text,*,uniform=None):","def begin(self,text,*,uniform=None,channel_local=False,linked_feedback=False):")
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
    (folder/"使用说明.txt").write_text(f"Dorothy {TAG} · 解压后双击最外层 Dorothy.exe\n"
        "更新时请完整保留 local 文件夹。专号与创作功能默认关闭。\n\n"+guide,encoding="utf-8-sig")


def verify(folder, ui):
    portable.test(folder,ui,min_checks=203)
    py=folder/"runtime"/"python.exe"
    run=portable.run
    run(py,"-I","-B","-X","utf8",folder/"engine"/"panel.py","--self-test",cwd=folder)
    run(py,"-I","-B","-X","utf8",folder/"engine"/"env_center.py","--self-test",cwd=folder)
    if ui:
        # Validate the assembled learning path, not only the checkout.
        run(sys.executable,"-I","-B","-X","utf8",HERE/"verify_240.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_v5f.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_atlas.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_growth.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_joint.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_situated.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_quiet240.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_dm_receipt240.py",folder)
        run(py,"-I","-B","-X","utf8",HERE/"run_memory_controls.py",folder)
        run(sys.executable,"-I","-B","-X","utf8",HERE/"verify_legacy.py",folder,"--focused")
        run(sys.executable,"-I","-B","-X","utf8",HERE/"run_ipc_v5f.py",folder)
    assert not (folder/"local").exists()
    assert not (folder/".dorothy-preview").exists()


def package(folder, *, preview=False):
    # Publish neither a final filename nor its digest before ALL checks pass.
    # Staging on the destination volume also keeps earlier good files intact
    # if an assertion fails during the multi-minute desktop checks.
    portable.OUT.mkdir(exist_ok=True)
    assert (folder/"engine"/"isolated.preview").is_file() == preview
    name="Dorothy-"+TAG+("-preview" if preview else "")+"-windows-x64.zip"
    with tempfile.TemporaryDirectory(dir=portable.OUT,prefix=".building-") as tmp:
        archive=Path(tmp)/name
        archive_files(folder,archive)
        before=portable.sha(archive)
        verify_archive(archive,preview)
        assert before==portable.sha(archive)
        digest=before+"  "+name
        sidecar=archive.with_suffix(".zip.sha256")
        sidecar.write_text(digest+"\n","ascii")
        size=archive.stat().st_size
        archive.replace(portable.OUT/name)
        sidecar.replace(portable.OUT/sidecar.name)
    print("Verified",digest,size,flush=True)


def archive_files(folder,archive):
    assert not (folder/"local").exists()
    assert not (folder/".dorothy-preview").exists()
    assert not (folder/".dorothy-updates").exists()
    assert not archive.resolve().is_relative_to(folder.resolve())
    with zipfile.ZipFile(archive,"x",zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                assert f.resolve()==f and f.suffix.lower() not in (".db",".dory",".dpapi",".log",".pyc",".lnk",".env")
                z.write(f,"Dorothy/"+f.relative_to(folder).as_posix())


def verify_archive(archive,preview):
    import updater
    with tempfile.TemporaryDirectory(prefix="Dorothy 解压 ",dir=portable.CACHE) as tmp:
        extracted=Path(tmp).resolve()/"Dorothy"
        with archive.open("rb") as stream:
            updater.unpack(stream,extracted)
        assert (extracted/"engine"/"isolated.preview").is_file() == preview
        verify(extracted,True)
        portable.run(sys.executable,"-I","-B","-X","utf8",ROOT/"packaging"/"check_migration.py",
                     extracted,archive,"v2.2.0")
    if preview:
        portable.run(sys.executable,"-I","-B","-X","utf8",ROOT/"packaging"/"check_preview.py",archive)


def preview(destination):
    """An unsigned local acceptance copy, never an in-place upgrade."""
    assert shell.wire is wire_preview
    out=destination.absolute()
    if out.exists() or out.resolve()!=out or not out.parent.is_dir():
        raise ValueError("Use a new directory with a real, existing parent")
    if any((p/"engine"/"ipc.py").is_file() or (p/"local"/"index.db").is_file() for p in out.parents):
        raise ValueError("Preview must be independent of any installed Dorothy")
    portable.OUT=out
    out.mkdir()
    folder=out/"Dorothy"
    portable.assemble(folder)
    prepare(folder)
    patch(folder/"engine"/"hub.py","PREVIEW_ONLY = False","PREVIEW_ONLY = True")
    (folder/"engine"/"isolated.preview").write_text("Dorothy preview "+TAG+"\n","ascii")
    guide=folder/"使用说明.txt"
    guide.write_text(
        "独立验收版 · 请解压到全新目录。不要覆盖正式版，也不要复制正式档案。\n"
        "直接双击同目录 Dorothy.exe。聊天与记忆、专号配置分别写在 .dorothy-preview 下的 local 和 DorothyChannelsPilot。\n"
        "不会接续已安装版的账号和更新。请勿将开始使用后的目录重新打包分享。\n\n"+
        guide.read_text("utf-8-sig"),"utf-8-sig")
    verify(folder,False)
    package(folder,preview=True)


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
    elif len(sys.argv)==3 and sys.argv[1]=="preview":
        shell.wire=wire_preview
        portable.build_shell()
        preview(Path(sys.argv[2]))
    elif sys.argv[1:] in (["refresh"],["refresh","zip"]):
        # Local developer shortcut for a clean, already compiled staging tree.
        prepare(OUTPUT)
        if "zip" in sys.argv:
            package(OUTPUT)
        else:
            verify(OUTPUT,False)
    else:
        raise SystemExit("Use: py -3.14 -I -B -X utf8 continuity/build_v5f.py release | preview NEW_FOLDER")
