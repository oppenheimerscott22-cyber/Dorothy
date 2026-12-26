using System.Text;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;

namespace Dorothy;

public partial class MainWindow
{
    private ComboBox? copyPicker;
    private TextBox? copyName;
    private string pendingRescue="";
    private Task SaveCopy()=>Run(async()=>{
        var result=await engine.Ask(new{op="archive",action="save"});
        ShowArchives(result);
        Alert(result.S("notice"));
    });
    private async void SaveCopyClick(object _,RoutedEventArgs e){
        if(verify==null&&MessageBox.Show(this,"在本机 local\\snapshots 创建「"+state.S("name")+
            "」的独立备份？它含私人对话，未加密，请妥善保存。","备份当前个体",
            MessageBoxButton.YesNo,MessageBoxImage.Question)!=MessageBoxResult.Yes)return;
        await SaveCopy();
    }
    private void ShowArchives(JsonObject response,bool recovery=false){
        var panel=recovery?Rescue:BackupList;
        panel.Children.Clear();
        copyPicker=null;copyName=null;
        var entries=response.A("copies").OfType<JsonObject>().ToArray();
        if(entries.Length==0){
            Add(panel,Txt("这里还没有可用的完整备份。",13,"Dim"));
            return;
        }
        Add(panel,Txt($"选择备份   ·   共 {entries.Length} 份",12,"Dim")).Margin=new Thickness(0,6,0,7);
        var picker=Add(panel,new ComboBox());
        copyPicker=picker;
        System.Windows.Automation.AutomationProperties.SetName(picker,"本机备份");
        foreach(var entry in entries){
            string display=entry.S("created")+"   ·   "+entry.S("name")+$"   ·   {entry.I("turns")} 轮";
            picker.Items.Add(new ComboBoxItem{Content=display,Tag=entry,ToolTip=display+$"   {entry.N("bytes")/1048576.0:F2} MB\n{entry.S("id")}.dory"});
        }
        var row=Add(panel,new DockPanel{Margin=new Thickness(0,10,0,0)});
        var restore=Btn("恢复为新档案",async(_,_)=>await RecoverCopy(recovery),recovery?"Primary":"Small");
        DockPanel.SetDock(restore,Dock.Right);restore.Margin=new Thickness(10,0,0,0);Add(row,restore);
        var name=Add(row,Field("恢复后的新档案名",32));
        name.ToolTip="为恢复的副本取一个尚未使用的名字";
        copyName=name;
        picker.SelectionChanged+=(_,_)=>{
            if((picker.SelectedItem as ComboBoxItem)?.Tag is not JsonObject entry)return;
            string prefix=entry.S("name");
            if(prefix.Length>12)prefix=string.Concat(prefix.EnumerateRunes().Take(6).Select(x=>x.ToString()));
            name.Text=prefix+" · 副本 "+DateTime.Now.ToString("MMdd-HHmmss");
        };
        picker.SelectedIndex=0;
    }
    private async Task RecoverCopy(bool recovery){
        if((copyPicker?.SelectedItem as ComboBoxItem)?.Tag is not JsonObject item||copyName==null)return;
        if(string.IsNullOrWhiteSpace(copyName.Text)){
            const string note="请先为恢复的副本取个新名字。";
            if(recovery)Loading.Text=note;else Alert(note,true);
            copyName.Focus();
            return;
        }
        var query=new{op="archive",action="restore",id=item.S("id"),name=copyName.Text.Trim()};
        if(!recovery){
            await Run(async()=>{
                var result=await engine.Ask(query);
                Render(result);
                Alert("已恢复为「"+result.O("added").S("name")+"」。原档未变，可在列表中切换。");
                Profiles.ScrollToTop();
            });
            return;
        }
        if(busy||loaded)return;
        busy=true;Rescue.IsEnabled=Retry.IsEnabled=false;
        try{
            var result=await engine.Ask(query);
            pendingRescue=result.O("added").S("id");
            Rescue.Children.Clear();
            Loading.Text="已恢复为「"+result.O("added").S("name")+"」。原档还在；点击下方按钮切换到独立副本。";
            Add(Rescue,Btn("打开恢复副本",async(_,_)=>await OpenRescue(),"Primary")).HorizontalAlignment=HorizontalAlignment.Center;
        }catch(Exception ex){Loading.Text=ex.Message;}
        finally{Rescue.IsEnabled=Retry.IsEnabled=true;OperationFinished();}
    }
    private void OfferRescue(JsonObject message){
        pendingRescue="";
        LoadingTitle.Text="暂时打不开当前档案";
        Loading.Text="原档已保留。请检查文件占用和磁盘空间，再重试或从备份另建副本。";
        Rescue.Visibility=Retry.Visibility=Visibility.Visible;
        ShowArchives(message,true);
    }
    private async Task OpenRescue(){
        if(loaded||busy||pendingRescue.Length==0)return;
        if(verify==null&&(HasDraft||dirty)&&MessageBox.Show(this,
            "打开恢复副本会清空原档案尚未提交的草稿和未保存的模型设置。继续吗？",
            "打开恢复副本",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        busy=true;Rescue.IsEnabled=Retry.IsEnabled=false;
        try{
            var answer=await engine.Ask(new{op="archive",action="open_copy",id=pendingRescue});
            if(closing)return;
            await ResumeSession(answer);
            Title="Dorothy · 独立桌面版";
            Rescue.Children.Clear();pendingRescue="";
            Startup.Visibility=Visibility.Collapsed;
            if(verify==null)timer.Start();
            Input.Focus();
        }catch(Exception ex){loaded=false;Loading.Text=ex.Message+" 可重新载入后选择另一份备份。";}
        finally{Rescue.IsEnabled=Retry.IsEnabled=true;OperationFinished();}
    }
}
