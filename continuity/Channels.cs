using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Threading;

namespace Dorothy;

public partial class MainWindow
{
    private static readonly string Pilot=Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"DorothyChannelsPilot","v1");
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
        var panel=FindWindow("TkTopLevel","Dorothy  /  多渠道值守 · V5F");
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
            foreach(var arg in new[]{"-I","-B","-X","utf8",entry,Updates.Home})
                start.ArgumentList.Add(arg);
            if(resume)start.ArgumentList.Add("--resume");
            Process.Start(start)?.Dispose();
        }catch(Exception){Alert("专号面板未能启动，请检查 1.5 安装包是否解压完整。",true);}
    }

    private void ChannelsClick(object sender,RoutedEventArgs e)=>OpenPilot(false);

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
            bool active=DateTime.UtcNow-File.GetLastWriteTimeUtc(Path.Combine(Pilot,"v5f.active"))<TimeSpan.FromSeconds(12);
            ChannelsButton.Content=active?"专号值守中  ·  1.5":"专号与自主值守  ·  1.5";
            if(!active||!File.Exists(Path.Combine(Pilot,"v5f.ready"))||HasDraft||dirty||uncertain!=null)return;
            await Run(async()=>{
                var answer=await engine.Ask(new{op="channel_tick"});
                if(answer.S("sync")=="settled"){
                    Render(answer,keepServiceEditor:true);
                    if(page==1)await LoadHistory(false);
                    if(page==5)await ShowRelationships(true);
                }
                else if(answer.S("sync") is "uncertain" or "reconcile" or "review" or "fault" or "withheld"){
                    if(DateTime.UtcNow-lastWarning>TimeSpan.FromMinutes(1)){
                        lastWarning=DateTime.UtcNow;
                        Alert("渠道发送未完成或回执待核对。请打开值守面板，勿重复发送。",true);
                    }
                }
            });
        }catch(Exception){if(!closing)Alert("渠道同步暂停，桌面仍可独立使用。",true);}
    }
}
