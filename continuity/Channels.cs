using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Threading;

namespace Dorothy;

public partial class MainWindow
{
    private static readonly string Pilot=Path.Combine(
        Updates.IsPreview?Updates.PreviewData:Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "DorothyChannelsPilot","v1");
    private readonly DispatcherTimer courier=new(){Interval=TimeSpan.FromSeconds(3)};
    private bool courierReady;
    private DateTime lastWarning=DateTime.MinValue;

    [DllImport("user32.dll",CharSet=CharSet.Unicode)]
    private static extern IntPtr FindWindow(string? cls,string title);
    [DllImport("user32.dll")]
    private static extern bool ShowWindowAsync(IntPtr hwnd,int cmd);
    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hwnd);

    private void OpenPilot(bool resume){
        if(verify!=null||closing)return;
        if(!Updates.IsPreview&&FindWindow("TkTopLevel","Dorothy  /  多渠道创作 · 2.2")!=IntPtr.Zero){
            Alert("请先正常退出 2.2 专号面板，再从这里打开新版。旧队列不会自动重发。",true);
            return;
        }
        var panel=FindWindow("TkTopLevel","Dorothy  /  多渠道创作 · 2.4"+(Updates.IsPreview?" · 独立验收":""));
        if(panel!=IntPtr.Zero){
            if(!resume){ShowWindowAsync(panel,9);SetForegroundWindow(panel);}
            return;
        }
        try{
            // Start the packaged panel from the same version as the running engine.
            var path=Updates.ProgramRoot;
            var start=new ProcessStartInfo(Path.Combine(path,"runtime","pythonw.exe")){
                WorkingDirectory=path,UseShellExecute=false,CreateNoWindow=true};
            var entry=Path.Combine(path,"engine","panel.py");
            if(!File.Exists(start.FileName)||!File.Exists(entry))throw new FileNotFoundException();
            foreach(var arg in new[]{"-I","-B","-X","utf8",entry,Updates.DataRoot})
                start.ArgumentList.Add(arg);
            if(resume)start.ArgumentList.Add("--resume");
            Process.Start(start)?.Dispose();
        }catch(Exception){Alert("专号面板未能启动，请检查 2.4 安装包是否解压完整。",true);}
    }

    private void ChannelsClick(object sender,RoutedEventArgs e)=>OpenPilot(false);

    private void EnvironmentClick(object sender,RoutedEventArgs e){
        if(verify!=null||closing)return;
        var existing=FindWindow("TkTopLevel","Dorothy  /  环境管理中心"+(Updates.IsPreview?" · 独立验收":""));
        if(existing!=IntPtr.Zero){
            ShowWindowAsync(existing,9);
            SetForegroundWindow(existing);
            return;
        }
        try{
            var path=Updates.ProgramRoot;
            var entry=Path.Combine(path,"engine","env_center.py");
            if(!File.Exists(entry))throw new FileNotFoundException();
            var start=new ProcessStartInfo(Path.Combine(path,"runtime","pythonw.exe")){
                WorkingDirectory=path,UseShellExecute=false,CreateNoWindow=true};
            foreach(var arg in new[]{"-I","-B","-X","utf8",entry,Updates.DataRoot})
                start.ArgumentList.Add(arg);
            Process.Start(start)?.Dispose();
        }catch(Exception){Alert("环境管理中心未能启动，请检查解压目录是否完整。",true);}
    }

    private void StartCourier(){
        if(verify!=null||courierReady)return;
        courierReady=true;
        courier.Tick+=async(_,_)=>await PumpChannels();
        Closed+=(_,_)=>courier.Stop();
        courier.Start();
        if(File.Exists(Path.Combine(Pilot,"v5f.resume")))OpenPilot(true);
    }

    private async Task PumpChannels(){
        if(verify!=null||closing||busy||!loaded)return;
        try{
            var beat=new FileInfo(Path.Combine(Pilot,"v5f.active"));
            var age=DateTime.UtcNow-beat.LastWriteTimeUtc;
            bool active=beat.Exists&&age>=TimeSpan.Zero&&age<TimeSpan.FromSeconds(12);
            if(active&&beat.Length!=37){ // dm24: followed by the 32-character lease
                ChannelsButton.Content="请重启旧版专号面板";
                if(DateTime.UtcNow-lastWarning>TimeSpan.FromMinutes(1)){
                    lastWarning=DateTime.UtcNow;
                    Alert("检测到旧版渠道。请正常退出旧值守面板，再打开 2.4 专号面板。",true);
                }
                return;
            }
            ChannelsButton.Content=active?"专号值守中  ·  2.4":"专号与创作  ·  2.4";
            if(!active||!File.Exists(Path.Combine(Pilot,"v5f.ready"))||HasDraft||dirty||uncertain!=null)return;
            await Run(async()=>{
                var answer=await engine.Ask(new{op="channel_tick"});
                if(answer.S("sync")=="settled"){
                    Render(answer,keepServiceEditor:true);
                    if(page==1)await LoadHistory(false);
                    if(page==7)await LoadAtlas(atlasOffset,atlasFocus);
                    if(page==5)await ShowRelationships(true);
                }
                else if(answer.S("sync") is "uncertain" or "reconcile" or "review" or "fault" or "withheld" or "blocked"){
                    if(DateTime.UtcNow-lastWarning>TimeSpan.FromMinutes(1)){
                        lastWarning=DateTime.UtcNow;
                        Alert("渠道发送未完成或回执待核对。请打开值守面板，勿重复发送。",true);
                    }
                }
            });
        }catch(Exception){if(!closing)Alert("渠道同步暂停，桌面仍可独立使用。",true);}
    }
}
