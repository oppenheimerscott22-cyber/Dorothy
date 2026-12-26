using System.IO;
using System.Text;
using System.Text.Json.Nodes;
using System.Security.Cryptography;
using System.Windows;
using System.Windows.Media;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Threading;
using System.Windows.Shapes;
using Path=System.IO.Path;
using SysBrush=System.Windows.Media.Brush;

namespace Dorothy;

public partial class MainWindow:Window
{
    private readonly string folder;
    private readonly string? verify;
    private Engine engine;
    private bool loaded,busy,closing,closeAfter;
    private int page;
    private string current="";
    private JsonObject state=new();
    private readonly List<Button> nav=[];
    private readonly List<(TextBlock label,Border fill,Grid track)> meters=[];
    private readonly string[] headings=["相处","经历","生长","模型","档案","感受与关系","外界"];
    private readonly int[] routeOrder=[0,1,2,5,6,3,4];
    private int peer;
    private readonly DispatcherTimer timer=new(){Interval=TimeSpan.FromSeconds(35)};
    private readonly DispatcherTimer clearNotice=new(){Interval=TimeSpan.FromSeconds(7)};
    private Task? bodyRefresh;
    private UIElement[] views=[];
    private readonly TextBlock progress=new(){FontSize=13};

    internal MainWindow(string data,string? verifyPath){
        folder=data;
        verify=verifyPath;
        engine=new Engine(folder);
        InitializeComponent();
        if(verify!=null){
            ShowInTaskbar=false;
            ShowActivated=false;
            WindowStartupLocation=WindowStartupLocation.Manual;
            Left=-14500;Top=-14500;
        }else{
            var a=SystemParameters.WorkArea;
            MinHeight=Math.Min(MinHeight,a.Height);
            MinWidth=Math.Min(MinWidth,a.Width);
            Width=Math.Min(Width,a.Width);
            Height=Math.Min(Height,a.Height);
            if(a.Height<700||a.Width<1020)WindowState=WindowState.Maximized;
        }
        views=[Chat,History,Growth,Models,Profiles,Relations,World];
        DataPath.Text=folder;
        NavButtons();
        MakeMeters();
        Loaded+=async(_,_)=>await Initialize();
        Closing+=GuardClosing;
        Closed+=(_,_)=>{closing=true;timer.Stop();clearNotice.Stop();engine.Dispose();};
        PreviewKeyDown+=Hotkeys;
        timer.Tick+=async(_,_)=>await RefreshBody();
        clearNotice.Tick+=(_,_)=>Dismiss();
    }

    private void GuardClosing(object? sender,System.ComponentModel.CancelEventArgs e){
        if(verify!=null||closing)return;
        if(busy){
            e.Cancel=true;
            if(!closeAfter){
                closeAfter=true;
                if(loaded)Alert("正在完成本次操作，结束后会关闭。再次点关闭可以选择继续等待或强制退出。");
                else Loading.Text="正在完成当前操作，结束后会关闭。再次关闭可选择强制退出。";
                return;
            }
            closeAfter=false;
            if(MessageBox.Show(this,"要中止正在进行的操作并退出吗？未保存的草稿会丢失，可能需要重新核对最后一条经历。选择“否”可取消退出。",
                "Dorothy · 仍在处理",MessageBoxButton.YesNo,MessageBoxImage.Warning,MessageBoxResult.No)==MessageBoxResult.Yes)
                e.Cancel=false;
            return;
        }
        if(HasDraft||dirty||uncertain!=null){
            string msg=uncertain!=null
              ?"上一条显示回执还没有核对。退出后请查看经历，不要直接重发。确定退出？"
              :"有尚未提交的文字或未保存的模型设置。退出会放弃这些修改，确定退出？";
            e.Cancel=MessageBox.Show(this,msg,"Dorothy · 退出",MessageBoxButton.YesNo,
                  MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes;
        }
    }
    private void OperationFinished(){
        busy=false;
        if(closing)return;
        Working(false);
        if(closeAfter){
            closeAfter=false;
            Dispatcher.BeginInvoke(DispatcherPriority.Background,new Action(()=>{if(!closing)Close();}));
        }
    }

    private static SysBrush ColorOf(string hex){
        var b=new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
        b.Freeze();
        return b;
    }
    private SysBrush Ink(string id)=>(SysBrush)FindResource(id);
    private TextBlock Txt(string s,double size=14,string color="Ink",bool bold=false){
        return new TextBlock{Text=s,FontSize=size,Foreground=color.StartsWith('#')?ColorOf(color):Ink(color),
            FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,TextWrapping=TextWrapping.Wrap};
    }
    private Button Btn(string label,RoutedEventHandler onClick,string style="Small"){
        var b=new Button{Content=label,Style=(Style)FindResource(style)};
        b.Click+=onClick;return b;
    }
    private Border Card(UIElement inner,int padding=20)=>new(){
        Style=(Style)FindResource("Card"),Padding=new Thickness(padding),Child=inner,Margin=new Thickness(0,0,0,14)};
    private static T Add<T>(Panel panel,T v) where T:UIElement{panel.Children.Add(v);return v;}
    private void NavButtons(){
        string[] glyph={"\uE8F2","\uE81C","\uE9D9","\uE713","\uE77B","\uE8D4","\uE774"};
        for(int i=0;i<headings.Length;i++){
            var row=new StackPanel{Orientation=Orientation.Horizontal};
            Add(row,new TextBlock{FontFamily=new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"),FontSize=18,
               Text=glyph[i],Margin=new Thickness(0,0,15,0),Foreground=ColorOf("#DAEAE0")});
            Add(row,Txt(headings[i],15,"#E1F1E9",true));
            var j=i;
            var b=Btn("",async(_,_)=>await Navigate(j),"Nav");
            b.Content=row;
            b.ToolTip=$"{headings[i]}    Ctrl + {Array.IndexOf(routeOrder,i)+1}";
            System.Windows.Automation.AutomationProperties.SetName(b,headings[i]);
            nav.Add(b);
        }
        foreach(int index in routeOrder)Add(Routes,nav[index]);
    }
    private void MakeMeters(){
        string[] labels={"精力","饱腹感","社交电量","睡眠压力"};
        string[] colors={"#459072","#D49965","#6596A2","#968EB6"};
        for(int i=0;i<4;i++){
            var row=Add(Meters,new DockPanel{Margin=new Thickness(0,14,0,7)});
            var val=Txt("—",12,"Dim");
            DockPanel.SetDock(val,Dock.Right); Add(row,val); Add(row,Txt(labels[i],13));
            var track=new Grid{Height=6};
            Add(Meters,new Border{Background=ColorOf("#EFF2EF"),CornerRadius=new CornerRadius(4),Child=track});
            var fill=Add(track,new Border{CornerRadius=new CornerRadius(4),HorizontalAlignment=HorizontalAlignment.Left,
                   Background=ColorOf(colors[i]),Height=6,Width=0});
            track.SizeChanged+=(_,_)=>fill.Width=track.ActualWidth*(double)(fill.Tag??0d);
            meters.Add((val,fill,track));
        }
    }
    private Task RefreshBody(){
        if(busy||!loaded||closing||page!=0)return Task.CompletedTask;
        // A return to the chat can overlap a timer tick. Share that read.
        if(bodyRefresh is {IsCompleted:false})return bodyRefresh;
        return bodyRefresh=ReadBody(engine);
    }
    private async Task ReadBody(Engine client){
        try{
            var snap=(await client.Ask(new{op="status"})).O("state");
            if(client!=engine||busy||!loaded||closing||page!=0||snap.S("id")!=current||
               snap.I("peer")!=peer||snap.I("version")!=state.I("version"))return;
            // A status result is deliberately partial. Preserve history, drafts
            // and settings; JsonNode values cannot have two different parents.
            if(snap["body"] is not JsonObject body||body.Count==0)return;
            state["body"]=body.DeepClone();
            UpdateBody(state);
        }catch(Exception ex){if(client==engine&&loaded&&!closing)Report(ex);}
    }
    private void UpdateBody(JsonObject snapshot){
        var b=snapshot.O("body");
        bool sleeping=b.B("asleep");
        double[] values=[b.N("energy"),b.N("satiety"),b.N("battery"),b.N("pressure")];
        for(int i=0;i<values.Length;i++){
            var (l,f,t)=meters[i];
            var v=Math.Clamp(values[i],0d,1d);
            l.Text=$"{v:P0}".Replace(" ","");
            f.Tag=v;
            f.Width=v*t.ActualWidth;
        }
        BodyLabel.Text=sleeping?"正在睡觉":(b.N("satiety")<.2?"醒着 · 可以吃点东西":"醒着");
        Pet.Sleep(sleeping);
        Rest.Content=sleeping?"叫醒":"睡觉";
        Rest.Tag=sleeping?"wake":"sleep";
        Feed.IsEnabled=!sleeping&&!busy;
        SleepCover.Visibility=sleeping?Visibility.Visible:Visibility.Collapsed;
        Placeholder.Text=sleeping?"输入「醒醒」或点击叫醒…":"和 Dorothy 说点什么…";
        RefreshScope(sleeping);
        if(page==0)SubtitleText.Text=sleeping?"正在休息":state.I("contactTurns")==0?"第一次见面":DateTime.Now.ToString("M 月 d 日   dddd",new System.Globalization.CultureInfo("zh-CN"));
    }

    private async Task Initialize(){
        if(busy)return;
        busy=true;
        loaded=false;
        Startup.Visibility=Visibility.Visible;
        Rescue.Children.Clear();
        Rescue.Visibility=Visibility.Collapsed;
        Retry.Visibility=Visibility.Collapsed;
        Loading.Text="正在校验模型，读取本地档案…";
        LoadingTitle.Text="Dorothy";
        try{
            var initial=await engine.Ask(new{op="hello"});
            if(closing)return;
            if(initial.B("rescue")){
                OfferRescue(initial);
                return;
            }
            await ResumeSession(initial);
            Title="Dorothy · 独立桌面版";
            Startup.Visibility=Visibility.Collapsed;
            if(verify==null)timer.Start();
        }catch(Exception ex){
            if(verify!=null){VerificationFailed(ex);return;}
            InitializationError(ex);
            return;
        }finally{OperationFinished();}
        if(verify!=null){
            try{await VerifyInterface();}catch(Exception e){VerificationFailed(e);}
        }else if(IsActive&&page==0)Input.Focus();
    }
    private async Task ResumeSession(JsonObject initial){
        var next=initial.O("state");
        bool resumeEditor=dirty&&next.S("id")==current&&next.I("peer")==peer;
        loaded=true;
        SetView(resumeEditor?3:0);
        Render(initial,keepServiceEditor:resumeEditor);
        if(resumeEditor)Alert("已重新读取实际设置，未自动重试。请核对当前服务和本页编辑内容。");
        await ResolveLastDisplay();
    }
    private void InitializationError(Exception ex){
        loaded=false;
        Title="Dorothy · 连接暂停";
        timer.Stop();
        Startup.Visibility=Visibility.Visible;
        LoadingTitle.Text="本地连接已暂停";
        Loading.Text=ex.Message;
        Retry.Visibility=Visibility.Visible;
    }
    private async void RetryClick(object _,RoutedEventArgs e){
        if(busy)return;
        engine.Dispose();engine=new Engine(folder);
        await Initialize();
    }
    private void Dismiss(){clearNotice.Stop();Banner.Visibility=Visibility.Collapsed;}
    private void DismissClick(object _,RoutedEventArgs e)=>Dismiss();
    private void Alert(string message,bool error=false){
        if(string.IsNullOrWhiteSpace(message))return;
        clearNotice.Stop();
        Banner.Visibility=Visibility.Visible;
        Banner.Background=ColorOf(error?"#F9E8DD":"#E3F0E8");
        Notice.Foreground=ColorOf(error?"#92482F":"#185F53");
        Notice.Text=message;
        if(!error&&verify==null)clearNotice.Start();
    }
    private void Report(Exception e){
        if(uncertain!=null)InitializationError(new IOException("上一条是否已结算尚待核对。请重新载入，不要重复发送。"+e.Message));
        else if(!engine.Running)InitializationError(e);
        else Alert(e.Message,true);
    }
    private void Working(bool value){
        Routes.IsEnabled=ProfilePill.IsEnabled=Channel.IsEnabled=ContactPill.IsEnabled=!value;
        Pages.IsEnabled=!value;
        Feed.IsEnabled=!value&&!state.O("body").B("asleep");
        Send.IsEnabled=!value&&!string.IsNullOrWhiteSpace(Input.Text);
        if(!value)Send.Content="发送   ↑";
    }
    private async Task Run(Func<Task> task){
        if(!loaded||busy||closing)return;
        busy=true; Working(true);Dismiss();
        try{await task();}
        catch(Exception e){if(!closing)Report(e);if(verify!=null)throw;}
        finally{OperationFinished();}
    }
    private void SetView(int i){
        page=i;
        TitleText.Text=headings[i];
        SubtitleText.Text=i switch{
            1=>"回看原话、收藏或排除回忆",
            2=>"只描述已经发生的变化",
            3=>"本地反应与可选的语言服务",
            4=>"每个个体，独立成长",
            5=>"观察变化，不预先定义关系",
            6=>"资料先审核，不当作亲身经历",
            _=>""
        };
        ContactPill.Visibility=i is 0 or 1 or 2 or 5?Visibility.Visible:Visibility.Collapsed;
        for(int j=0;j<views.Length;j++){
            views[j].Visibility=j==i?Visibility.Visible:Visibility.Collapsed;
            nav[j].Background=j==i?ColorOf("#345E50"):Brushes.Transparent;
        }
    }
    private async Task Navigate(int i){
        if(!loaded||busy)return;
        if(i!=3&&page==3&&dirty){
            if(!ConfirmServiceDiscard("尚未保存模型配置。放弃本页修改吗？"))return;
            ResetSettings();
        }
        bool backToChat=i==0&&page!=0;
        Dismiss();
        SetView(i);
        if(i==0){
            UpdateBody(state);ScrollEnd();Input.Focus();
            if(backToChat)await RefreshBody();
        }
        if(i==1)await Run(()=>LoadHistory(false));
        if(i==2)Visualize();
        if(i==3&&!dirty)ResetSettings();
        if(i==4){
            RenderProfiles();
            await Run(async()=>ShowArchives(await engine.Ask(new{op="archive",action="list"})));
        }
        if(i==5)await Run(()=>ShowRelationships(true));
        if(i==6)await OpenShelf();
    }
    private static void ForgetText(TextBox box,string replacement=""){
        // Clear() alone leaves old text in WPF's Ctrl+Z history.
        bool undo=box.IsUndoEnabled;
        box.IsUndoEnabled=false;
        try{box.Text=replacement;}finally{box.IsUndoEnabled=undo;}
    }
    private void Render(JsonObject answer,bool keepServiceEditor=false){
        state=answer.O("state");
        if(state.Count==0)throw new InvalidDataException("未收到档案。");
        bool newPerson=state.S("id")!=current;
        bool changedOwner=newPerson||state.I("peer")!=peer;
        if(changedOwner){
            ForgetText(Input);ForgetText(Search);ForgetText(NewName);
            current=state.S("id");
            peer=state.I("peer");
            ChatItems.Children.Clear();Timeline.Children.Clear();Insights.Children.Clear();
            BackupList.Children.Clear();
            RelationsPanel.Children.Clear();ClearSourceDraft();
            cursor=0;Filter.SelectedIndex=0;
            ResetSettings();
            if(newPerson)SetView(0);
        }
        ContactLabel.Text=state.A("contacts").OfType<JsonObject>().Single(x=>x.B("active")).S("name");
        ContactPill.ToolTip="对话对象："+ContactLabel.Text+"   ·   管理和切换";
        ProfileName.Text=state.S("name");
        ProfileName.ToolTip=ProfileName.Text;
        ProfileTurns.Text=$"{state.I("turns")} 轮对话";
        bool cloud=state.B("cloud");
        ChannelLabel.Text=cloud?state.S("provider")+(state.B("share")?" · 共享上下文":" · 仅本轮"):"仅本地";
        CloudDot.Fill=cloud?ColorOf("#D2844E"):ColorOf("#2D886F");
        UpdateBody(state);
        RefreshChat();
        if(page==2)Visualize();
        if(page==3&&!changedOwner)ResetSettings(keepServiceEditor);
        if(page==4)RenderProfiles();
        Alert(answer.S("notice"));
    }
    private async void ChannelClick(object _,RoutedEventArgs e)=>await Navigate(3);
    private async void ProfileClick(object _,RoutedEventArgs e)=>await Navigate(4);
    private async void ContactsClick(object _,RoutedEventArgs e)=>await Navigate(5);
    private async void GrowthClick(object _,RoutedEventArgs e)=>await Navigate(2);
    private async void Hotkeys(object sender,KeyEventArgs e){
        if(!loaded||busy)return;
        if(Keyboard.Modifiers==ModifierKeys.Control && e.Key>=Key.D1&&e.Key<=Key.D7){
            e.Handled=true;
            await Navigate(routeOrder[(int)e.Key-(int)Key.D1]);
        }else if(e.Key==Key.Escape)Dismiss();
    }
    private async void CreateClick(object _,RoutedEventArgs e)=>await Create();
    private bool HasDraft=>Input.Text.Length>0||HasLocalEntryDraft||entryUrl?.Text.Length>0;
    private bool DiscardForProfile()=>verify!=null||!HasDraft||MessageBox.Show(this,
        "切换档案会清空尚未提交的对话和资料草稿。继续吗？","切换档案",MessageBoxButton.YesNo,MessageBoxImage.Question)==MessageBoxResult.Yes;
    private async Task Create()=>await Run(async()=>{
        if(!DiscardForProfile())return;
        var answer=await engine.Ask(new{op="create",name=NewName.Text});
        NewName.Clear();
        Render(answer);
    });
    private void NameChanged(object _,TextChangedEventArgs e){
        if(NameHint!=null)NameHint.Visibility=NewName.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
    }
    private void RenderProfiles(){
        People.Children.Clear();
        foreach(var v in state.A("people").OfType<JsonObject>()){
            string id=v.S("id");
            var row=new DockPanel();
            UIElement r;
            if(id==current)r=Txt("正在使用",14,"Accent",true);
            else r=Btn("切换到此档案",async(_,_)=>await SelectProfile(id));
            DockPanel.SetDock(r,Dock.Right);Add(row,r);
            var detail=Add(row,new StackPanel{Margin=new Thickness(0,0,16,0)});
            Add(detail,Txt(v.S("name"),16,"Ink",true));
            Add(detail,Txt("创建于  "+DateTimeOffset.FromUnixTimeSeconds((long)v.N("created")).LocalDateTime.ToString("yyyy-MM-dd  HH:mm"),12,"Dim")).Margin=new Thickness(0,6,0,0);
            Add(People,Card(row));
        }
    }
    private Task SelectProfile(string id)=>Run(async()=>{if(DiscardForProfile())Render(await engine.Ask(new{op="select",id}));});
}
