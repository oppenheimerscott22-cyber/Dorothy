"""Portable-only wiring. Keep the original 1.4.0 reproducibility baseline intact."""
from pathlib import Path
import shutil

def patch(file, old, new):
    text=file.read_text('utf8')
    if text.count(old)!=1:
        raise ValueError(f'Unexpected desktop baseline: {file.name}')
    file.write_text(text.replace(old,new),'utf8')

def wire(src):
    shutil.copyfile(Path(__file__).with_name('Updates.cs'),src/'Updates.cs')
    app=src/'App.xaml.cs'
    # A partial extraction below another install must not climb into the
    # ancestor's executable, model, configuration or personal profile.
    patch(app,'''            for(var p=new DirectoryInfo(AppContext.BaseDirectory);p!=null;p=p.Parent)
                if(File.Exists(Path.Combine(p.FullName,"engine","ipc.py"))) return p.FullName;''',
          '''            var home=Path.TrimEndingDirectorySeparator(AppContext.BaseDirectory);
            if(File.Exists(Path.Combine(home,"engine","ipc.py")) &&
               File.Exists(Path.Combine(home,"runtime","python.exe")) &&
               File.Exists(Path.Combine(home,"model","V4F","full.npz")) &&
               File.Exists(Path.Combine(home,"version.txt"))) return home;''')
    patch(app,'protected override void OnStartup','protected override async void OnStartup')
    patch(app,"            string data=Path.Combine(check??Root,",
          "            _=Root;\n            string data=Path.Combine(check??Root,")
    patch(app,'check??Root','check??Updates.DataRoot')
    patch(app,'            var main=new MainWindow(data,check);','''            if(check==null && await Updates.Prepare() is string next){
                var start=new ProcessStartInfo(Path.Combine(next,"Dorothy.exe")){
                    WorkingDirectory=next,UseShellExecute=false};
                if(e.Args.Contains("--no-focus"))start.ArgumentList.Add("--no-focus");
                single.ReleaseMutex(); single.Dispose(); single=null;
                Process.Start(start);
                Shutdown(0);
                return;
            }
            var main=new MainWindow(data,check);''')
    patch(src/'MainWindow.xaml.cs','if(verify==null)timer.Start();',
        'if(verify==null){timer.Start();StartUpdates();}')
    patch(src/'MainWindow.xaml','<TextBlock Text="独立桌面版   ·   1.4" FontSize="11" Foreground="#A4C3B9" Margin="9,18,0,0"/>',
        '<Button x:Name="UpdateButton" Content="版本与更新" Click="UpdateMenu" Background="Transparent" Foreground="#C4DED4" FontSize="12" Margin="0,7,0,0" MinHeight="28" Padding="3"/>')
