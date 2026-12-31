using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using System.Windows.Media;
using System.Windows.Controls.Primitives;
using System.Text.RegularExpressions;

namespace Dorothy;

// Included only in portable builds. The original entry point is the stable launcher.
internal static class Updates
{
    internal static readonly string Tag="v"+typeof(App).Assembly.GetName().Version!.ToString(3);
    internal static readonly string ProgramRoot=Path.TrimEndingDirectorySeparator(App.Root);
    internal static readonly DirectoryInfo Here=new(ProgramRoot);
    internal static readonly bool Nested=Here.Parent?.Name==".dorothy-updates";
    internal static readonly string Home=Nested ? Here.Parent!.Parent!.FullName : ProgramRoot;
    // A locally built acceptance copy is deliberately not an update channel.
    // Standard releases never carry this marker.
    internal static readonly bool IsPreview=File.Exists(Path.Combine(ProgramRoot,"engine","isolated.preview"));
    internal static readonly string PreviewData=Path.Combine(Home,".dorothy-preview");
    internal static readonly string DataRoot=IsPreview?PreviewData:Home;
    internal static readonly string Cache=Path.Combine(Home,".dorothy-updates");
    internal static readonly string Disabled=Path.Combine(Cache,"disabled");
    internal static readonly string Pending=Path.Combine(Cache,"pending.json");
    internal static string Warning="";
    internal static bool Enabled=>!File.Exists(Disabled);
    internal static bool Ready=>File.Exists(Pending);

    internal static async Task<string> Run(string operation,CancellationToken ct,Action<string>? notify=null){
        var info=new ProcessStartInfo(Path.Combine(ProgramRoot,"runtime","python.exe")){
            WorkingDirectory=ProgramRoot,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardOutput=true,RedirectStandardError=true
        };
        foreach(var arg in new[]{"-I","-B","-X","utf8",Path.Combine(ProgramRoot,"updater.py"),operation})
            info.ArgumentList.Add(arg);
        using var child=Process.Start(info)??throw new IOException("更新组件未能启动。");
        using var reg=ct.Register(()=>{try{if(!child.HasExited)child.Kill(true);}catch{}});
        var errors=child.StandardError.ReadToEndAsync();
        string last="failed";
        while(await child.StandardOutput.ReadLineAsync() is string line){
            last=line;
            if(line.StartsWith("progress ")&&int.TryParse(line[9..],out int pct))
                notify?.Invoke($"下载中 {pct}%");
        }
        await child.WaitForExitAsync();
        await errors;
        return child.ExitCode==0||last=="space"?last:"failed";
    }

    internal static string? Active(){
        string stamp=Path.Combine(Cache,"active");
        if(!File.Exists(stamp))return null;
        string tag=File.ReadAllText(stamp).Trim();
        if(!Regex.IsMatch(tag,@"^v[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}$"))
            throw new IOException("更新记录异常，请检查 .dorothy-updates，原档案保留。");
        string root=Path.Combine(Cache,tag);
        string exe=Path.Combine(root,"Dorothy.exe");
        if((File.GetAttributes(Cache)&FileAttributes.ReparsePoint)!=0 ||
           (File.GetAttributes(root)&FileAttributes.ReparsePoint)!=0 ||
           !File.Exists(exe)||File.ReadAllText(Path.Combine(root,"version.txt")).Trim()!=tag)
            throw new IOException("更新目录不完整，原档案保留。请恢复程序文件。");
        return root;
    }

    internal static async Task<string?> Prepare(){
        if(IsPreview){
            if(Nested||File.Exists(Path.Combine(Home,"local","index.db"))||File.Exists(Path.Combine(Cache,"active")))
                throw new IOException("请把验收版解压到独立的新文件夹，不要覆盖原来的 Dorothy。");
            Directory.CreateDirectory(PreviewData);
            foreach(var part in new[]{"","local","DorothyChannelsPilot",Path.Combine("DorothyChannelsPilot","v1")}){
                var folder=Path.Combine(PreviewData,part);
                if(Directory.Exists(folder)&&(File.GetAttributes(folder)&FileAttributes.ReparsePoint)!=0)
                    throw new IOException("验收数据应当位于当前文件夹内。");
            }
            // The Python subprocesses inherit this value. Never read, resume
            // or change grants made in the user's ordinary installation.
            Environment.SetEnvironmentVariable("LOCALAPPDATA",PreviewData);
            return null;
        }
        if(Nested){
            if(!string.Equals(Active(),ProgramRoot,StringComparison.OrdinalIgnoreCase)
               ||!File.Exists(Path.Combine(Home,"local","index.db")))
                throw new IOException("请从最外层的 Dorothy.exe 启动，并保留原来的 local 档案目录。");
            return null;
        }
        if(Ready){
            // Hold the ordinary profile mutex. The application has not yet opened any DB.
            bool finished=false;
            var splash=new Window{Title="Dorothy · 应用更新",Width=420,Height=152,
                ResizeMode=ResizeMode.NoResize,WindowStartupLocation=WindowStartupLocation.CenterScreen,
                Content=new TextBlock{Text="正在校验新版并备份本机档案…\n完成后会自动打开，请稍候。",FontSize=16,
                VerticalAlignment=VerticalAlignment.Center,HorizontalAlignment=HorizontalAlignment.Center}};
            splash.Closing+=(_,e)=>e.Cancel=!finished;
            var app=Application.Current;
            app.ShutdownMode=ShutdownMode.OnExplicitShutdown;
            splash.Show();
            try{
                string status=await Run("activate",CancellationToken.None);
                if(status!="installed")Warning=status=="space"?"更新空间不足，已保留原版本和档案。":"更新或档案兼容性检查未通过，仍使用原版本。";
            }catch{Warning="更新未完成，仍使用原版本。";}
            finally{finished=true;splash.Close();app.ShutdownMode=ShutdownMode.OnMainWindowClose;}
        }
        return Active();
    }
}

public partial class MainWindow
{
    private readonly DispatcherTimer updatesTimer=new(){Interval=TimeSpan.FromHours(6)};
    private CancellationTokenSource? updateRequest;
    private bool updaterStarted;
    private void UpdateLabel(string? label=null){
        UpdateButton.Content=label??(Updates.Ready?"下次启动更新":"版本 "+Updates.Tag+"  ·  更新");
        UpdateButton.ToolTip=Updates.Ready?"已下载，正常退出后再次打开即可更新。":"检查 GitHub 正式版或设置自动更新";
    }
    private void StartUpdates(){
        if(verify!=null||updaterStarted)return;
        updaterStarted=true;
        if(Updates.IsPreview){
            Title="Dorothy · "+Updates.Tag+" 独立验收版";
            UpdateButton.Content="独立验收  ·  "+Updates.Tag;
            UpdateButton.ToolTip="验收版的档案、专号设置和正式版分开保存。自动更新关闭。";
            return;
        }
        UpdateLabel();
        Closed+=(_,_)=>{updatesTimer.Stop();updateRequest?.Cancel();};
        updatesTimer.Tick+=async(_,_)=>await CheckUpdate(true);
        updatesTimer.Start();
        if(Updates.Warning.Length>0||File.Exists(Path.Combine(Updates.Cache,"failed.json"))){
            Alert(Updates.Warning.Length>0?Updates.Warning:"上次更新未完成，档案保留。可手动重试。",true);
            try{File.Delete(Path.Combine(Updates.Cache,"failed.json"));}catch{}
            return;
        }
        _=CheckUpdate(true);
    }
    private async Task CheckUpdate(bool automatic){
        if(closing||updateRequest!=null||Updates.Ready||automatic&&!Updates.Enabled)return;
        using var cancel=new CancellationTokenSource(TimeSpan.FromMinutes(30));
        updateRequest=cancel;
        if(!automatic)UpdateLabel("检查中…");
        try{
            string result=await Updates.Run(automatic?"auto":"check",cancel.Token,UpdateLabel);
            if(closing)return;
            if(result=="ready")Alert("新版已校验下载。正常退出后再启动即可更新，记忆和聊天记录会保留。");
            else if(result=="space")Alert("更新所需磁盘空间不足，稍后可手动重试。",true);
            else if(!automatic)Alert(result=="current"?"已经是最新正式版。":"暂时无法完成更新，请检查网络和磁盘空间。",result!="current");
        }catch{if(!closing&&!automatic)Alert("本次更新未完成，原程序和档案未改变。",true);}
        finally{updateRequest=null;if(!closing)UpdateLabel();}
    }
    private void UpdateMenu(object sender,RoutedEventArgs e){
        if(verify!=null)return;
        if(Updates.IsPreview){
            Alert("独立验收版不接收正式更新。对话和专号配置分别保存在 .dorothy-preview 下的 local 和 DorothyChannelsPilot 文件夹。");
            return;
        }
        var menu=new ContextMenu{PlacementTarget=UpdateButton,Placement=PlacementMode.Top};
        menu.Items.Add(new MenuItem{Header="Dorothy "+Updates.Tag,IsEnabled=false});
        var check=new MenuItem{Header=Updates.Ready?"新版已就绪 · 下次启动生效":updateRequest!=null?"正在检查或下载…":"立即检查并下载",IsEnabled=!Updates.Ready&&updateRequest==null};
        check.Click+=async(_,_)=>await CheckUpdate(false);
        menu.Items.Add(check);
        var auto=new MenuItem{Header="自动检查并下载正式版",IsCheckable=true,IsChecked=Updates.Enabled};
        auto.Click+=(_,_)=>{
            try{
                Directory.CreateDirectory(Updates.Cache);
                if(auto.IsChecked){File.Delete(Updates.Disabled);_=CheckUpdate(true);}
                else{File.WriteAllText(Updates.Disabled,"off");updateRequest?.Cancel();}
                Alert(auto.IsChecked?"已启用 GitHub 自动更新。":"已停止自动检查。已下载完成的版本仍将在下次启动时应用。");
            }catch{Alert("无法保存更新设置，请确认目录可写。",true);}
        };
        menu.Items.Add(auto);
        var link=new MenuItem{Header="在 GitHub 查看发布说明"};
        link.Click+=(_,_)=>{try{Process.Start(new ProcessStartInfo("https://github.com/oppenheimerscott22-cyber/Dorothy/releases"){UseShellExecute=true});}catch{Alert("无法打开浏览器。",true);}};
        menu.Items.Add(link);
        menu.IsOpen=true;
    }
}
