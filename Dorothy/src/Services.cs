using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;

namespace Dorothy;

public partial class MainWindow
{
    private bool configuring,dirty;
    private bool allowServiceDiscardInCheck;
    private JsonObject? SelectedService=>(Providers.SelectedItem as ComboBoxItem)?.Tag as JsonObject;
    private bool ConfirmServiceDiscard(string reason){
        if(!dirty)return true;
        if(verify!=null)return allowServiceDiscardInCheck;
        return MessageBox.Show(this,reason,"Dorothy · 模型设置",MessageBoxButton.YesNo,
            MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes;
    }
    private void ResetSettings(bool keepEditor=false){
        // Refresh the saved descriptors even if a request lost its reply.
        // Keep the same controls for edits: never copy a pending password.
        string? editing=keepEditor?SelectedService?.S("id"):null;
        configuring=true;
        try{
            var cfg=state.O("settings");
            ComboBoxItem? saved=null,retained=null;
            Providers.Items.Clear();
            foreach(var p in cfg.A("providers").OfType<JsonObject>()){
                var item=new ComboBoxItem{Content=p.S("label"),Tag=p};
                Providers.Items.Add(item);
                if(p.S("id")==cfg.S("provider"))saved=item;
                if(p.S("id")==editing)retained=item;
            }
            Providers.SelectedItem=retained??saved;
            if(Providers.SelectedIndex<0)Providers.SelectedIndex=0;
            LoadService(retained!=null);
            BrainModel.Text=$"Dorothy · 本地 CPU\n{state.I("parameters"):N0} 个共享参数\n主干 {state.I("seed")}"+
                (state.I("refinement")>0?"  ·  V4M 校准":"");
        }finally{configuring=false;}
        dirty=false;
        CompareServiceEdits();
    }
    private void LoadService(bool keepEditor=false){
        var p=SelectedService;
        if(p==null)return;
        if(!keepEditor){
            var active=state.O("settings");
            bool same=active.S("provider")==p.S("id");
            ForgetText(ModelId,p.S("model"));
            ForgetText(Endpoint,p.S("url"));
            Secret.Clear();
            Enable.IsChecked=same&&active.B("enable");
            Share.IsChecked=Enable.IsChecked==true&&active.B("share");
        }
        Endpoint.IsReadOnly=!p.B("custom");
        UrlHint.Text=p.S("protocol") switch{
            "gemini"=>"Gemini 原生协议  ·  在路径中用 {model} 代替模型 ID。",
            "responses"=>"Responses 协议  ·  /v1/responses",
            "messages"=>"Messages 协议  ·  /v1/messages",
            _=>p.S("id")=="local"?"本机回环地址  ·  /v1/chat/completions":"Chat Completions 兼容协议  ·  使用完整请求地址。"
        };
    }
    private void UpdateServiceControls(){
        if(!loaded||configuring)return;
        var p=SelectedService;
        if(p==null)return;
        bool saved=state.B("cloud");
        bool moved=p.B("custom")&&Endpoint.Text.Trim()!=p.S("url");
        SecretLabel.Text=moved&&p.B("hasKey")?"API 密钥 · 新地址不沿用":
            p.B("hasKey")?"API 密钥 · 已保存，留空沿用":p.S("id")=="local"?"API 密钥 · 本机可选":"API 密钥";
        KeyHelp.Text=moved?
            "地址已改。请重新确认启用和共享，并为新地址填入密钥。留空保存不会保留原密钥。":
            "由当前 Windows 用户保护。请勿粘贴聊天账号或登录信息。";
        bool isActive=saved&&p.S("id")==state.O("settings").S("provider");
        Share.IsEnabled=Enable.IsChecked==true;
        Test.IsEnabled=isActive&&!dirty&&!state.O("body").B("asleep");
        TurnOff.IsEnabled=saved;
        Forget.IsEnabled=p.B("hasKey")||p.B("custom");
        ServiceNote.Text=dirty?("本页有待确认的修改。"+(saved?"已启用 "+state.S("provider")+"。":"当前没有外部调用。")):
           state.O("body").B("asleep")?"睡眠中暂停测试，请先叫醒。":
           isActive?"当前使用 "+state.S("provider")+"。测试仅发送 7 + 8，不带对话。":
           saved?"当前仍在使用 "+state.S("provider")+"。浏览其他服务不会切换正在使用的模型。":
           "保存并启用后才可测试。请以服务商账号实际可用的模型 ID 为准。";
    }
    private void ProviderChanged(object _,SelectionChangedEventArgs e){
        if(!loaded||configuring)return;
        configuring=true;
        try{
            // SelectionChanged runs after the selection moved, but the fields
            // still belong to the previous service. Do not reload on cancel.
            if(e.RemovedItems.Count>0&&e.RemovedItems[0] is ComboBoxItem previous&&
               !ConfirmServiceDiscard("切换服务商会放弃尚未保存的模型设置。确定切换吗？")){
                Providers.SelectedItem=previous;
                return;
            }
            LoadService();
            dirty=false;
        }finally{
            configuring=false;
            UpdateServiceControls();
        }
    }
    private void SettingsChanged(object sender,RoutedEventArgs e){
        // Credentials typed for one recipient and its prior consent must
        // never silently travel with an address edit, even to another port.
        if(loaded&&!configuring&&ReferenceEquals(sender,Endpoint)&&SelectedService?.B("custom")==true){
            configuring=true;
            try{
                Enable.IsChecked=false;
                Share.IsChecked=false;
                Secret.Clear();
            }finally{configuring=false;}
        }
        CompareServiceEdits();
    }
    private void CompareServiceEdits(){
        if(!loaded||configuring||SelectedService is not { } p)return;
        // Compare against the displayed template, not the currently active
        // provider. Browsing or undoing all edits is not an unsaved change.
        var cfg=state.O("settings");
        bool enabled=p.S("id")==cfg.S("provider")&&cfg.B("enable");
        using var entered=Secret.SecurePassword;
        dirty=ModelId.Text!=p.S("model")||Endpoint.Text!=p.S("url")||entered.Length>0||
              (Enable.IsChecked==true)!=enabled||(Share.IsChecked==true)!=(enabled&&cfg.B("share"));
        UpdateServiceControls();
    }
    private void ConsentChanged(object sender,RoutedEventArgs e){
        if(!loaded||configuring)return;
        if(Enable.IsChecked!=true)Share.IsChecked=false;
        SettingsChanged(sender,e);
    }
    private async void OffClick(object _,RoutedEventArgs e)=>await DisableService();
    private Task DisableService()=>Run(async()=>{
        // Off is immediate, independent of unsaved text or the browsed service.
        // Keep the intent to disable even if the acknowledgement is lost.
        Enable.IsChecked=false;
        Share.IsChecked=false;
        Render(await engine.Ask(new{op="off"}),keepServiceEditor:true);
        if(dirty)Alert("已关闭外部模型和上下文共享。模型页的其他修改已保留，尚未保存。");
    });
    private async void SaveClick(object _,RoutedEventArgs e)=>await SaveSettings();
    private Task SaveSettings()=>Run(async()=>{
        var p=SelectedService??throw new InvalidOperationException("请选择一个服务。");
        var q=new{op="config",provider=p.S("id"),model=ModelId.Text.Trim(),url=Endpoint.Text.Trim(),
                  key=Secret.Password,enable=Enable.IsChecked==true,share=Share.IsChecked==true&&Enable.IsChecked==true};
        if(p.B("hasKey")&&p.S("url")!=q.url&&q.key.Length==0&&verify==null&&
           MessageBox.Show(this,"地址已更改，留空保存会移除这个模板原来的密钥。确定保存吗？",
            "确认更换地址",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        var answer=await engine.Ask(q);
        Render(answer);
    });
    private async void TestClick(object _,RoutedEventArgs e)=>await Run(async()=>{
        Alert("正在用虚构算术题测试连接…");
        var answer=await engine.Ask(new{op="test"});
        Alert(answer.S("notice"));
    });
    private async void ForgetClick(object _,RoutedEventArgs e){
        var p=SelectedService;
        if(p==null||MessageBox.Show(this,"移除 "+p.S("label")+" 在这个档案中保存的密钥和配置？"+
                      (dirty?"这也会放弃本页尚未保存的修改。":""),"确认清除",
                      MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        await Run(async()=>Render(await engine.Ask(new{op="forget",provider=p.S("id")})));
    }
}
