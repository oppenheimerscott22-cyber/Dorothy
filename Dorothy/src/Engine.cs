using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Dorothy;

internal static class Fields
{
    internal static string S(this JsonNode v,string name,string fallback="")=>v[name]?.GetValue<string>()??fallback;
    internal static int I(this JsonNode v,string name)=>v[name]?.GetValue<int>()??0;
    internal static double N(this JsonNode v,string name)=>v[name]?.GetValue<double>()??0.0;
    internal static bool B(this JsonNode v,string name)=>v[name]?.GetValue<bool>()??false;
    internal static JsonArray A(this JsonNode v,string name)=>v[name]?.AsArray()??new JsonArray();
    internal static JsonObject O(this JsonNode v,string name)=>v[name]?.AsObject()??new JsonObject();
}

internal sealed class Engine(string data):IDisposable
{
    private Process? child;
    private readonly SemaphoreSlim lane=new(1);
    private readonly CancellationTokenSource closed=new();
    private string fault="";
    private bool dead;
    internal bool Running=>child is {HasExited:false} && !dead;
    private static readonly Encoding Utf8=new UTF8Encoding(false);
    private void Launch(){
        string working=App.Root;
        var py=Environment.GetEnvironmentVariable("DOROTHY_PYTHON");
        if(string.IsNullOrWhiteSpace(py))py=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                                     "Python","pythoncore-3.14-64","python.exe");
        bool direct=Path.IsPathFullyQualified(py)&&File.Exists(py);
        string scratch=Path.Combine(data,"scratch");
        Directory.CreateDirectory(scratch);
        var start=new ProcessStartInfo {
            FileName=direct?py:"py.exe",WorkingDirectory=working,UseShellExecute=false,
            CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardInputEncoding=Utf8,StandardOutputEncoding=Utf8,StandardErrorEncoding=Utf8
        };
        if(!direct)start.ArgumentList.Add("-3.14");
        foreach(var arg in new[]{"-I","-B","-X","utf8",Path.Combine(working,"engine","ipc.py"),"--data",data})
            start.ArgumentList.Add(arg);
        start.Environment.Clear();
        foreach(var key in new[]{"SystemRoot","WINDIR","USERPROFILE","USERDOMAIN","USERNAME","LOCALAPPDATA","APPDATA",
                                  "PROGRAMDATA","ProgramFiles","ProgramFiles(x86)","SystemDrive","PATH","PATHEXT",
                                  "PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS","HOMEDRIVE","HOMEPATH","LANG","COMSPEC",
                                  "ProgramW6432","PUBLIC","CommonProgramFiles","OS"})
            if(Environment.GetEnvironmentVariable(key) is string value)start.Environment[key]=value;
        start.Environment["TMP"]=scratch;start.Environment["TEMP"]=scratch;
        start.Environment["OMP_NUM_THREADS"]="3";start.Environment["OPENBLAS_NUM_THREADS"]="2";
        start.Environment["TORCH_HOME"]=scratch;
        child=new Process{StartInfo=start};
        child.ErrorDataReceived+=(_,ev)=>{
            if(ev.Data!=null && ev.Data.Length<320 && ev.Data.Contains(".py:"))fault=ev.Data;
        };
        if(!child.Start())throw new IOException("本地引擎没有启动。");
        child.BeginErrorReadLine();
    }

    internal async Task<JsonObject> Ask(object input){
        await lane.WaitAsync(closed.Token);
        try{
            if(dead)throw new IOException("连接已关闭，请重新载入。");
            if(child==null)Launch();
            if(child!.HasExited)throw new IOException("本地引擎已退出。"+fault);
            using var timeout=CancellationTokenSource.CreateLinkedTokenSource(closed.Token);
            timeout.CancelAfter(TimeSpan.FromSeconds(135));
            await child.StandardInput.WriteLineAsync(JsonSerializer.Serialize(input).AsMemory(),timeout.Token);
            await child.StandardInput.FlushAsync(timeout.Token);
            string? line=await child.StandardOutput.ReadLineAsync(timeout.Token);
            if(string.IsNullOrEmpty(line))throw new IOException("本地引擎中断。"+fault);
            var result=JsonNode.Parse(line)!.AsObject();
            if(!result.B("ok")){
                if(result.B("fatal"))dead=true;
                throw new OperationException(result.S("error","本轮没有完成，请重试。"));
            }
            return result;
        }
        catch(OperationException){throw;}
        catch(OperationCanceledException){dead=true;throw new IOException("本次等待超时。请重新载入后核对最后一条经历。");}
        catch(Exception ex){dead=true;throw new IOException("请检查 Python 3.14、PyTorch 与应用目录。"+ex.Message);}
        finally{lane.Release();}
    }
    public void Dispose(){
        if(closed.IsCancellationRequested)return;
        closed.Cancel();
        if(child!=null){
            try{
                if(!child.HasExited){
                    child.StandardInput.Close();
                    if(!child.WaitForExit(1900))child.Kill(entireProcessTree:true);
                }
            }catch(InvalidOperationException){}catch(IOException){}catch(System.ComponentModel.Win32Exception){}
            child.Dispose();
            child=null;
        }
        dead=true;
    }
}

internal sealed class OperationException(string msg):Exception(msg);
