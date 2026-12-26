using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Windows;
using System.Windows.Media;

namespace Dorothy;

public partial class App : Application
{
    private Mutex? single;
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(nint window);
    [DllImport("user32.dll")] private static extern bool ShowWindow(nint window, int cmd);
    [DllImport("user32.dll")] private static extern bool IsIconic(nint window);

    internal static string Root
    {
        get {
            for(var p=new DirectoryInfo(AppContext.BaseDirectory);p!=null;p=p.Parent)
                if(File.Exists(Path.Combine(p.FullName,"engine","ipc.py"))) return p.FullName;
            throw new InvalidOperationException("找不到 engine 文件夹，请保留应用的完整目录。");
        }
    }

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        string? check=null;
        bool ownedCheck=false;
        try {
            if(e.Args.Length==2 && e.Args[0]=="--verify-ui") {
                check=Path.GetFullPath(e.Args[1]);
                if(Directory.Exists(check) || File.Exists(check)) throw new InvalidOperationException("验收目录已存在。");
                Directory.CreateDirectory(check);
                ownedCheck=true;
                RenderOptions.ProcessRenderMode=System.Windows.Interop.RenderMode.SoftwareOnly;
            }
            string data=Path.Combine(check??Root,"local");
            string name=Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(data.ToUpperInvariant())))[..18];
            single=new Mutex(true,@"Local\DorothyDesktop_"+name,out bool first);
            if(!first){
                single.Dispose(); single=null;
                using var self=Process.GetCurrentProcess();
                foreach(var other in Process.GetProcessesByName(self.ProcessName)){
                    using(other) {
                        if(other.Id==self.Id || other.MainWindowHandle==0)continue;
                        try {
                            if(other.MainModule?.FileName!=self.MainModule?.FileName)continue;
                            if(IsIconic(other.MainWindowHandle))ShowWindow(other.MainWindowHandle,9);
                            SetForegroundWindow(other.MainWindowHandle);
                            break;
                        }catch(Exception){continue;}
                    }
                }
                Shutdown(0);
                return;
            }
            var main=new MainWindow(data,check);
            if(check==null&&e.Args.Contains("--no-focus"))main.ShowActivated=false;
            MainWindow=main;
            main.Show();
        }
        catch(Exception ex){
            if(ownedCheck&&check!=null)File.WriteAllText(Path.Combine(check,"startup.error"),ex.ToString());
            else if(check!=null)Console.Error.WriteLine(ex.Message);
            else MessageBox.Show(ex.Message,"Dorothy · 启动",MessageBoxButton.OK,MessageBoxImage.Error);
            Shutdown(2);
        }
    }
    protected override void OnExit(ExitEventArgs e){
        if(single!=null){single.ReleaseMutex();single.Dispose();}
        base.OnExit(e);
    }
}
