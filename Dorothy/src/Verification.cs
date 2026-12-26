using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using System.Text.Json;

namespace Dorothy;

public partial class MainWindow
{
    private readonly List<string> assertions=[];
    private void Expect(bool pass,string note){
        if(!pass)throw new InvalidOperationException(note);
        assertions.Add(note);
    }
    private static byte[] Png(BitmapSource image){
        var encoder=new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(image));
        using var memory=new MemoryStream();
        encoder.Save(memory);
        return memory.ToArray();
    }
    private void AppIcon(){
        var sizes=new[]{16,24,32,48,64,128,256};
        var data=new List<byte[]>();
        foreach(int size in sizes){
            var bmp=new RenderTargetBitmap(size,size,96,96,PixelFormats.Pbgra32);
            var visual=new DrawingVisual();
            using(var c=visual.RenderOpen())c.DrawImage((ImageSource)FindResource("Seed"),new Rect(0,0,size,size));
            bmp.Render(visual);data.Add(Png(bmp));
        }
        using var output=new BinaryWriter(File.Create(Path.Combine(verify!,"Dorothy.ico")));
        output.Write((ushort)0);output.Write((ushort)1);output.Write((ushort)sizes.Length);
        int offset=6+sizes.Length*16;
        for(int i=0;i<sizes.Length;i++){
            output.Write((byte)(sizes[i]%256));output.Write((byte)(sizes[i]%256));
            output.Write((ushort)0);output.Write((ushort)1);output.Write((ushort)32);
            output.Write(data[i].Length);output.Write(offset);
            offset+=data[i].Length;
        }
        foreach(var item in data)output.Write(item);
    }
    private async Task Snapshot(string title){
        await Dispatcher.InvokeAsync(()=>Frame.UpdateLayout(),DispatcherPriority.ApplicationIdle);
        int w=(int)Math.Ceiling(Frame.ActualWidth),h=(int)Math.Ceiling(Frame.ActualHeight);
        if(w<850||h<500)throw new InvalidOperationException("窗口尺寸异常");
        var bmp=new RenderTargetBitmap(w,h,96,96,PixelFormats.Pbgra32);
        bmp.Render(Frame);
        File.WriteAllBytes(Path.Combine(verify!,title+".png"),Png(bmp));
    }
    private async Task VerifyServiceRecovery(){
        // Commit a keyless local preference in the disposable profile but
        // drop its reply. No test, generation, or service request is made.
        Enable.IsChecked=true;Share.IsChecked=true;
        await engine.Ask(new{op="config",provider="local",model=ModelId.Text,url=Endpoint.Text,
                             key="",enable=true,share=true});
        Expect(dirty&&!state.B("cloud"),"lost settings reply leaves the prior view unchanged");
        loaded=false;
        await ResumeSession(await engine.Ask(new{op="hello"}));
        Expect(page==3&&!dirty&&state.B("cloud")&&state.B("share")&&TurnOff.IsEnabled&&Test.IsEnabled&&
               Enable.IsChecked==true&&Share.IsChecked==true,"reconnect reconciles a committed change without replay");
        Providers.SelectedItem=Providers.Items.Cast<ComboBoxItem>()
            .First(x=>((System.Text.Json.Nodes.JsonObject)x.Tag).S("id")=="custom");
        const string endpointDraft="https://example.invalid/v1/chat/completions";
        Endpoint.Text="https://old.example.invalid/v1/chat/completions";
        Secret.Password="unsent-demo";
        Enable.IsChecked=true;Share.IsChecked=true;
        Endpoint.Text=endpointDraft;
        using(var dropped=Secret.SecurePassword){
            Expect(dropped.Length==0&&Enable.IsChecked==false&&Share.IsChecked==false&&
                   !Share.IsEnabled&&KeyHelp.Text.Contains("新地址")&&state.B("share")&&state.B("cloud"),
                   "an endpoint change resets draft credential and both permissions without affecting the saved settings");
        }
        ModelId.Text="unsubmitted";Endpoint.Text=endpointDraft;Secret.Password="pending-ui-fixture";
        Enable.IsChecked=true;Share.IsChecked=true;
        var oldDescriptor=SelectedService;
        loaded=false;
        await ResumeSession(await engine.Ask(new{op="hello"}));
        await Navigate(4);
        Expect(page==3&&dirty&&!ReferenceEquals(oldDescriptor,SelectedService)&&SelectedService?.S("id")=="custom"&&
               TurnOff.IsEnabled&&!Test.IsEnabled&&Enable.IsChecked==true&&Share.IsChecked==true,
               "reconnect refreshes provider metadata and retains the page-leave confirmation");
        await DisableService();
        using(var pending=Secret.SecurePassword){
            Expect(!state.B("cloud")&&!state.B("share")&&!TurnOff.IsEnabled&&!Test.IsEnabled&&
                   Enable.IsChecked==false&&Share.IsChecked==false&&!Share.IsEnabled&&dirty&&
                   SelectedService?.S("id")=="custom"&&ModelId.Text=="unsubmitted"&&
                   Endpoint.Text==endpointDraft&&pending.Length>0,
                   "immediate off disables both consents without losing edits to another provider");
        }
        try{
            allowServiceDiscardInCheck=true;
            await Navigate(0);
        }finally{allowServiceDiscardInCheck=false;}
        using var cleared=Secret.SecurePassword;
        Expect(page==0&&!dirty&&cleared.Length==0&&!state.B("cloud")&&ModelId.Text=="offline-ui-check",
               "discard after off restores saved fields but never re-enables the service");
    }
    private async Task VerifyInterface(){
        if(verify==null)return;
        Expect(state.I("turns")==0&&!state.B("cloud")&&state.I("updates")==0,"blank and no outbound calls");
        AppIcon();
        await Snapshot("01-welcome");
        var firstLine=FirstLines.Children.OfType<Button>().First();
        PromptClick(firstLine,new RoutedEventArgs());
        Expect(Input.Text==(string)firstLine.Tag&&!FirstLines.IsEnabled,"a suggestion fills only the empty composer");
        Input.Text="只写了开头的草稿";
        PromptClick(firstLine,new RoutedEventArgs());
        Expect(Input.Text=="只写了开头的草稿"&&state.I("turns")==0,"a late welcome click never overwrites a draft");
        ForgetText(Input);
        Expect(FirstLines.IsEnabled,"clearing the composer restores suggestions");
        await Navigate(3);
        Expect(Providers.Items.Count>=17&&!Test.IsEnabled,"provider list and disabled test");
        await Snapshot("02-providers");
        foreach(var id in new[]{"gemini","openai","glm","deepseek","claude","custom","custom2","custom3","custom4","local"}){
            Providers.SelectedItem=Providers.Items.Cast<ComboBoxItem>().First(x=>((System.Text.Json.Nodes.JsonObject)x.Tag).S("id")==id);
            Expect(SelectedService?.S("id")==id&&Enable.IsChecked!=true,"isolate "+id);
        }
        Expect(!dirty&&!Test.IsEnabled&&!state.B("cloud"),"browsing providers does not edit or activate a service");
        var originalService=Providers.SelectedItem;
        var otherService=Providers.Items.Cast<ComboBoxItem>().First(x=>((System.Text.Json.Nodes.JsonObject)x.Tag).S("id")=="openai");
        string templateModel=ModelId.Text;
        ModelId.Text="preview-only";
        Expect(dirty,"typing a model id marks the displayed service as edited");
        ModelId.Text=templateModel;
        Expect(!dirty,"reverting all edits leaves no pending settings");
        ModelId.Text="draft-model";
        Secret.Password="unsaved-ui-fixture";
        Enable.IsChecked=true;Share.IsChecked=true;
        allowServiceDiscardInCheck=false;
        Providers.SelectedItem=otherService;
        using(var pendingKey=Secret.SecurePassword){
            Expect(Providers.SelectedItem==originalService&&ModelId.Text=="draft-model"&&pendingKey.Length>0&&
                   Enable.IsChecked==true&&Share.IsChecked==true&&dirty&&!Test.IsEnabled&&!state.B("cloud"),
                   "declining the switch retains the original service and its unsaved fields");
        }
        try{
            allowServiceDiscardInCheck=true;
            Providers.SelectedItem=otherService;
        }finally{allowServiceDiscardInCheck=false;}
        using(var clearedKey=Secret.SecurePassword){
            Expect(Providers.SelectedItem==otherService&&!dirty&&clearedKey.Length==0&&
                   Enable.IsChecked!=true&&Share.IsChecked!=true&&!state.B("cloud"),
                   "confirmed switch discards edits without saving or activating either service");
        }
        Providers.SelectedItem=originalService;
        Expect(ModelId.Text==templateModel&&!dirty,"returning to the template does not revive discarded fields");
        ModelId.Text="offline-ui-check";
        await SaveSettings();
        Expect(!state.B("cloud")&&ModelId.Text=="offline-ui-check","save without outbound");
        await VerifyServiceRecovery();
        await Navigate(0);
        await Care("feed");
        Expect(state.O("body").N("satiety")>.98,"meal");
        int mealVersion=state.I("version");
        var mealHistory=state["history"];
        var mealBody=state["body"];
        Input.Text="尚未发送的早餐记录";
        await RefreshBody();
        Expect(!ReferenceEquals(state["body"],mealBody)&&ReferenceEquals(state["history"],mealHistory)&&
               state.I("version")==mealVersion&&state.O("body").N("satiety")>.98,
               "timer status merges just the new body into the current snapshot");
        var tickBody=state["body"];
        await Navigate(3);
        await Navigate(0);
        Expect(!ReferenceEquals(state["body"],tickBody)&&ReferenceEquals(state["history"],mealHistory)&&
               state.I("version")==mealVersion&&state.I("turns")==0&&!state.B("cloud")&&
               Input.Text=="尚未发送的早餐记录"&&meters[1].label.Text==Pct(state.O("body").N("satiety")),
               "return to chat refreshes the meter without sending the draft or creating a turn");
        ForgetText(Input);
        await Care("sleep");
        Expect(state.O("body").B("asleep")&&!Feed.IsEnabled,"sleep");
        await Snapshot("03-sleep");
        Expect(!AskMoment.IsEnabled&&!AskBond.IsEnabled,"quick local reads are unavailable while asleep");
        int version=state.I("version");
        Input.Text="今天我有很多事情想说。";
        await SendTurn();
        Expect(state.I("version")==version&&state.I("turns")==0,"sleep blocks conversation");
        Expect(Input.Text=="今天我有很多事情想说。"&&Input.SelectedText==Input.Text,"sleep keeps the unsent draft selected");
        await Care("feed");
        Expect(state.I("version")==version,"sleep blocks feeding");
        Input.Text="吃饭";await SendTurn();
        Expect(Input.SelectedText=="吃饭"&&state.I("version")==version,"blocked food command is replaceable");
        Input.SelectedText="醒醒";
        Expect(Input.Text=="醒醒","typing wake replaces a blocked command instead of appending");
        Input.Text="醒醒";await SendTurn();
        Expect(!state.O("body").B("asleep"),"text wake");
        string initial=current;
        foreach(string sample in new[]{"我叫小桥","记住：窗台的薄荷周六浇水。","我叫什么？","你现在怎么样？","今天我在河边散步，想和你说一件事。"}){
            Input.Text=sample;await SendTurn();
        }
        Expect(state.I("turns")==5&&state.I("updates")==4&&state.I("pins")==2,"commits and interval updates");
        await Snapshot("04-chat");
        await Navigate(1);
        Expect(Timeline.Children.Count>5,"history");
        await Snapshot("05-history");
        Search.Text="窗台";
        await LoadHistory(false);
        Expect(Timeline.Children.Count==2,"filtered evidence");
        int hit=cursor;
        await EditMemory(hit,"exclude");
        Expect(state.I("pins")==1,"exclude unpins");
        await EditMemory(hit,"include");
        Expect(state.I("pins")==1,"restore only, never implicitly re-star or set a name");
        await EditMemory(hit,"pin");
        Expect(state.I("pins")==2,"star the restored passage");
        Search.Clear();
        await Navigate(0);
        for(int i=0;i<17;i++){
            Input.Text="今天我在河边散步，经过第 "+i+" 座桥。";
            await SendTurn();
        }
        await Care("sleep");
        Input.Text="等醒来再说的草稿";await SendTurn();
        await Care("wake");
        Expect(Input.Text=="等醒来再说的草稿"&&Input.SelectionLength==0&&state.I("turns")==22,
               "wake button preserves a blocked draft without selecting or submitting it");
        ForgetText(Input);
        Expect(state.I("blocks")>0&&state.O("body").I("reviewed")==22,"slow memory and wake review");
        await Navigate(2);
        await Snapshot("06-growth");
        await Navigate(5);
        var snapshot=trace??throw new InvalidOperationException("缺少感受记录");
        Expect(snapshot.I("count")==22&&snapshot.O("recent").O("social").I("count")==21,"per-contact predictions");
        await Snapshot("10-relations");
        Input.Text="一段还没有发送的原话。";
        await DraftQuestion("moment");
        Expect(page==5&&Input.Text=="一段还没有发送的原话。"&&state.I("turns")==22,
               "a relationship question never overwrites the conversation draft");
        ForgetText(Input);
        contactName!.Text="还没有确认";
        await DraftQuestion("bond");
        Expect(page==5&&contactName.Text=="还没有确认"&&Input.Text.Length==0,
               "an unconfirmed contact name stays in place");
        ForgetText(contactName);
        foreach(string type in new[]{"moment","bond"}){
            await DraftQuestion(type);
            Expect(page==0&&Input.Text==QuestionText(type)&&state.I("turns")==22,
                   "question is an editable draft, not a delivery: "+type);
            ForgetText(Input);
            await Navigate(5);
        }
        int last=snapshot.I("current"),speaker=peer;
        await OpenExperience(last);
        Expect(page==1&&cursor==last&&Timeline.Children.Count==2,"open exact experience ID");
        Search.Clear();await LoadHistory(false);
        await TagEvent(last,"moment","期待",false);
        await TagEvent(last,"moment","紧张",false);
        await TagEvent(last,"bond","友情",false);
        Expect(state.A("history").OfType<System.Text.Json.Nodes.JsonObject>().Single(x=>x.I("id")==last).A("labels").Count==3&&state.I("turns")==22,"coexisting captions without extra turn");
        await Navigate(5);
        Expect(trace!.O("matches").A("moment").Count==0,"no single-example label promotion");
        Input.Text="此前的消息草稿";Search.Text="此前的搜索文本";
        contactName!.Text="来访者";
        await ChangeContact("add");
        Expect(peer!=speaker&&state.I("contactTurns")==0&&state.I("pins")==0,"second speaker blank");
        Expect(!Input.CanUndo&&!Search.CanUndo&&Input.Text==""&&Search.Text=="","undo cannot recover a previous contact draft");
        await OpenExperience(last);
        Expect(page==1&&cursor==0&&Search.Text=="#"+last,"cannot open another contact by number");
        await Navigate(2);
        Expect(Insights.Children.Count>1,"growth with an empty contact");
        await Navigate(5);
        await ChangeContact("select",speaker);
        Expect(peer==speaker&&state.I("contactTurns")==22&&state.I("pins")==2,"speaker switch restores original notes");
        await Navigate(6);
        Expect(shelf.I("pending")==0&&shelf.I("approved")==0,"external shelf cold by default");
        await LoadShelf("add");
        await Snapshot("11-entry");
        const string customAddress="https://example.invalid/custom-draft";
        entryUrl!.Text=customAddress;
        CompletePublicRead(presets[0].key,presets[0].origin);
        Expect(entryUrl.Text==customAddress,"a preset cannot consume a different URL draft");
        CompletePublicRead("","https://example.invalid/older");
        Expect(entryUrl.Text==customAddress,"a changed URL stays in the editor");
        CompletePublicRead("",customAddress);
        Expect(entryUrl.Text==""&&!entryUrl.CanUndo,"only the submitted custom address is cleared");
        var captionFile=Path.Combine(verify,"example.srt");
        const string spokenLine="午后公园里的白鹭缓缓踱步，在浅水中寻找食物。";
        File.WriteAllText(captionFile,"1\n00:00:01,000 --> 00:00:05,000\n"+spokenLine+"\n",new UTF8Encoding(false));
        await PreviewText(captionFile);
        Expect(entryBody!.Text==spokenLine&&shelf.I("pending")==0&&state.I("turns")==22,"captions preview reached UI without automatic import");
        var batch=Path.Combine(verify,"example.jsonl");
        File.WriteAllText(batch,JsonSerializer.Serialize(new{text=spokenLine})+"\n");
        await PreviewText(batch);
        Expect(entryBody.Text.Contains(spokenLine)&&entryKind!.SelectedIndex==1,"structured excerpt preview");
        entryTitle!.Text="河边的树";
        entrySource!.Text="自然观察笔记";
        const string sampleNote="河边的香樟树在雨后长出了新叶，叶面有浅绿色的纹理。清晨沿着小路散步时，可以看到枝头停着几只白鹭。";
        entryBody!.Text=sampleNote;
        await SubmitEntry();
        Expect(shelf.I("pending")==1&&shelf.I("approved")==0,"external item requires review");
        Expect(!HasLocalEntryDraft&&!entryBody.CanUndo,"fully accepted submission releases the local draft");
        int item=shelf.A("items")[0]!.I("id");
        await Snapshot("12-pending");
        await LoadShelf("add");
        entryTitle!.Text="河边的树";entrySource!.Text="自然观察笔记";
        entryBody!.Text=sampleNote;
        await SubmitEntry();
        Expect(shelf.I("pending")==1&&shelf.O("stats").I("duplicate")==1,"external duplicate blocked");
        await LoadShelf("add");
        Expect(HasDraft&&entryBody!.Text==sampleNote&&entryTitle!.Text=="河边的树"&&entrySource!.Text=="自然观察笔记",
               "fully rejected entry survives reopening the intake form");
        entryBody!.Text=sampleNote+"\r\n\r\n植物园北门每周三上午检修喷灌管道，访客可从南门沿指示牌进入温室。\r\n\r\n嗯";
        string mixed=entryBody.Text;
        await SubmitEntry();
        var screening=shelf.O("stats");
        Expect(screening.I("accepted")==1&&screening.I("blocked")==1&&screening.I("duplicate")==1&&
               HasLocalEntryDraft&&entryBody.Text==mixed&&entryTitle!.Text=="河边的树"&&entrySource!.Text=="自然观察笔记",
               "partial intake retains the exact document including omitted paragraphs");
        int extra=shelf.A("items").OfType<System.Text.Json.Nodes.JsonObject>().Single(x=>x.I("id")!=item).I("id");
        await DecideSource("reject",extra);
        ForgetText(entryBody);ForgetText(entryTitle!);ForgetText(entrySource!);
        await DecideSource("approve",item);
        Expect(shelf.I("approved")==1&&shelf.I("pending")==0,"explicit approval");
        await LoadShelf("add");
        entryTitle!.Text="整理书架";entrySource!.Text="书友随笔";
        entryBody!.Text="那一摞旧杂志每本六元，挑中的给我留言。我周五下午从图书馆门口经过，到时把杂志带到长椅旁。";
        await SubmitEntry();
        static bool HasReviewButton(DependencyObject node) =>
            node is Button { Content: "核对后批准" } ||
            LogicalTreeHelper.GetChildren(node).OfType<DependencyObject>().Any(HasReviewButton);
        Expect(shelf.I("pending")==1&&shelf.I("approved")==1&&
               shelf.A("items")[0]!.S("caution").Contains("可能")&&HasReviewButton(WorldPanel),
               "soft promotion shows a cue in pending only, not auto approved");
        await Snapshot("27-review");
        await DecideSource("reject",shelf.A("items")[0]!.I("id"));
        Expect(shelf.I("pending")==0&&shelf.I("approved")==1,"decline leaves unrelated approval intact");
        await Navigate(0);
        Input.Text="查资料：香樟树";await SendTurn();
        Expect(page==6&&shelfTab=="lookup"&&WorldPanel.Children.Count==2&&state.I("turns")==22,"reference read without learning or transfer");
        await Snapshot("13-references");
        lookupTerm!.Text="香樟树雨后有什么变化？";
        await FindLocal(true);
        Expect(WorldPanel.Children.Count==2&&state.I("turns")==22,"passage comparison only reads approved text");
        await Snapshot("18-compare");
        await LoadShelf("sources");
        int sid=shelf.A("sources").OfType<System.Text.Json.Nodes.JsonObject>().First(x=>x.I("approved")==1).I("id");
        await DecideSource("mute",sid);
        Expect((await engine.Ask(new{op="inbox",action="lookup",query="香樟树"})).A("results").Count==0,"muted items invisible");
        await DecideSource("unmute",sid);
        await LoadShelf("approved");
        await DecideSource("withdraw",item);
        Expect(shelf.I("approved")==0,"withdrawn item removed");
        async Task AddPassage(string origin,string passage,string title="观鸟栈道"){
            await LoadShelf("add");
            entryTitle!.Text=title;entrySource!.Text=origin;entryBody!.Text=passage;
            await SubmitEntry();
            Expect(shelf.O("stats").I("accepted")==1&&shelf["intake"]!=null&&shelf.I("pending")==1,"visible screening result: "+origin);
            await DecideSource("approve",shelf.A("items")[0]!.I("id"));
        }
        await AddPassage("园区图册","观鸟栈道铺设在湖面北侧。步道全长1.2公里，开放区域以指引牌为准。");
        await AddPassage("步行记录","观鸟栈道的西段已经修复。维护结束后重新测量，整条路线全长1350米。");
        var distances=await engine.Ask(new{op="inbox",action="compare",query="观鸟栈道有多长？"});
        Expect(distances.I("sources")==2&&distances.A("converted").Count==1&&distances.A("units").Count==0,
               "literal source excerpts with comparable measurements");
        await ShowReferences(distances);
        Expect(WorldPanel.Children.Count==3&&state.I("turns")==22&&state.I("updates")==21,
               "comparison across different units leaves the person unchanged");
        await Snapshot("21-distances");
        await AddPassage("广场活动表","广场的露天电影周五晚上七点开始，票价35元，座位在草坪上，请记得带防潮垫。","周末活动");
        var strict=await engine.Ask(new{op="inbox",action="compare",query="户外放映多少钱？"});
        Expect(!strict.B("hints")&&strict.A("results").Count==0,"indirect lexical clues are not shown by default");
        await ShowReferences(strict);
        var clues=await engine.Ask(new{op="inbox",action="compare",query="户外放映多少钱？",hints=true});
        Expect(clues.A("results").Count==1&&clues.A("results")[0]!.B("weak")&&clues.A("units").Count==0,
               "partial lexical clues remain distinct from literal evidence");
        await FindLocal(true,true);
        Expect(WorldPanel.Children.Count==2&&state.I("turns")==22&&state.I("updates")==21,
               "uncertain reference leaves experience and learning unchanged");
        await Snapshot("22-clues");
        const string originalEntry=
            "青梧步道从东门外的旧石桥出发，沿河经过水渠和两片果园，再绕回湖边。雨后的第一个早晨，桥面还留着积水，巡护员先在入口摆放提示牌，然后沿坡道检查栏杆。"+
            "走到竹林时，能听见溪流冲过石缝的声音。这里设有一处遮雨亭，木桌旁边贴着当季鸟类的观察笔记，背面附有保护区的边界图。"+
            "离开亭子以后有两条岔路，左边通往水边的观景台，右边从树林里穿过，两条路在北岸的小码头会合。返回途中经过旧仓库，沿墙保留着修建渠道时留下的测量标记。"+
            "为了便于比较，工作人员用同一台测距仪复核每个路段，单独记录施工导致的绕行距离。当天回到起点后，又由另一组人员独立核对测量表里的数据。"+
            "本次通行线路全长12.75公里，原始表格随养护记录留存。";
        await AddPassage("步道工作日志",originalEntry,"线路复核");
        var longHit=await engine.Ask(new{op="inbox",action="lookup",query="青梧步道"});
        Expect(longHit.A("results").Count==1&&longHit.A("results")[0]!.S("full")==originalEntry,
               "long approved text retains the measurement beyond its short quotation");
        longHit["query"]="青梧步道";
        await ShowReferences(longHit);
        var expand=WorldPanel.Children.OfType<Border>().Select(x=>x.Child).OfType<StackPanel>()
                    .SelectMany(x=>x.Children.OfType<Expander>()).Single();
        expand.IsExpanded=true;
        Expect(expand.Content is TextBox box&&box.Text.Contains("12.75公里")&&state.I("turns")==22,
               "expanding the full entry does not add a conversational turn");
        await Snapshot("24-context");
        var excerpt=((StackPanel)expand.Parent).Children.OfType<TextBox>().First();
        Expect(excerpt.Visibility==Visibility.Collapsed,"the full passage replaces rather than duplicates its excerpt");
        expand.IsExpanded=false;
        Expect(excerpt.Visibility==Visibility.Visible&&lookupTerm!.Text=="青梧步道","collapsing restores the short excerpt and query");
        await Navigate(4);
        await Snapshot("07-profiles");
        await SaveCopy();
        Expect(copyPicker?.Items.Count==1&&copyName!=null,"backup stored separately, no profile change");
        copyName!.Text="还原副本 A";
        await RecoverCopy(false);
        string duplicate=state.A("people").OfType<System.Text.Json.Nodes.JsonObject>().Single(x=>x.S("name")=="还原副本 A").S("id");
        Expect(current==initial&&duplicate!=initial,"restoration leaves the current profile selected");
        await Navigate(4);Profiles.ScrollToBottom();
        await Snapshot("17-archives");
        await SelectProfile(duplicate);
        Expect(current==duplicate&&state.I("turns")==22&&state.I("pins")==2
            &&!state.B("cloud")&&!state.B("share")&&state.I("updates")==21,"copy preserves learning but no provider");
        await Navigate(6);
        Expect(shelf.A("sources").Count==0,"restored copy omits all source material");
        await Navigate(4);
        NewName.Text="新档案";
        await Create();
        Expect(current!=initial&&state.I("turns")==0&&state.I("pins")==0&&state.I("blocks")==0&&state.I("updates")==0,"new identity");
        await SelectProfile(initial);
        Expect(current==initial&&state.I("turns")==22&&state.I("updates")==21,"switch restores");
        await Care("sleep");
        engine.Dispose();
        engine=new Engine(folder);
        Render(await engine.Ask(new{op="hello"}));
        Expect(state.I("turns")==22&&state.O("body").B("asleep"),"restart");
        await Care("wake");
        Width=980;Height=650;
        await Navigate(3);
        await Snapshot("08-tight-model");
        await Navigate(0);
        await Snapshot("09-tight-chat");
        Expect(Chat.ActualWidth>660&&Composer.ActualWidth>365,"compact layout");
        Expect(AskMoment.ActualWidth>50&&AskBond.ActualWidth>50&&Send.ActualWidth>60&&InputHint.ActualWidth>75,
               "quick local reads fit beside Send at the compact size");
        await Navigate(5);
        await Snapshot("14-tight-feelings");
        await Navigate(6);
        await LoadShelf("add");
        await Snapshot("15-tight-add");
        await Navigate(1);
        await Snapshot("16-tight-review");
        await Navigate(0);
        var issued=(await engine.Ask(new{op="begin",text="桥头的桂花开了。"})).O("draft");
        string ack=issued.S("token"),sig=Digest(issued.S("reply"));
        uncertain=new DisplayReceipt(current,peer,ack,sig,"桥头的桂花开了。");
        await engine.Ask(new{op="confirm",token=ack,digest=sig});
        engine.Dispose();engine=new Engine(folder);
        Render(await engine.Ask(new{op="hello"}));
        await ResolveLastDisplay();
        Expect(uncertain==null&&Input.Text.Length==0&&state.I("turns")==23,"disconnect after commit cannot double-submit");
        var unknown=(await engine.Ask(new{op="begin",text="树上的果子成熟了。"})).O("draft");
        uncertain=new DisplayReceipt(current,peer,unknown.S("token"),Digest(unknown.S("reply")),"树上的果子成熟了。");
        engine.Dispose();engine=new Engine(folder);
        Render(await engine.Ask(new{op="hello"}));
        await ResolveLastDisplay();
        Expect(uncertain==null&&Input.Text=="树上的果子成熟了。"&&state.I("turns")==23,"disconnect before commit restores only the uncommitted draft");
        // Cross the numerical discovery threshold through the real composer.
        // A record is eligible, not guaranteed to form an association.
        for(int i=0;i<25;i++){
            Input.Text=i%2==0?"今天在老屋的窗台上看见了一朵刚开的栀子花。":"走过石桥。";
            await SendTurn();
        }
        await Navigate(5);
        var late=trace??throw new InvalidOperationException("缺少长期记录");
        Expect(late.I("count")==48&&state.I("updates")==47&&!state.B("cloud"),"long session uses committed transitions only");
        foreach(var kind in new[]{"moment","bond"}){
            var result=late.O("patterns").O(kind);
            Expect(result.I("pairs")>=result.I("minimum")&&result.I("minimum")>=34,"time separated estimation enabled: "+kind);
            var links=new StackPanel();
            AddExperienceLinks(links,late.O("similar").A(kind));
            var controls=(WrapPanel)links.Children[0];
            Expect(controls.Children.Count==late.O("similar").A(kind).Count,"all similar references actionable: "+kind);
        }
        Relations.ScrollToBottom();
        await Snapshot("19-long-session");
        await Navigate(3);
        ModelId.Text="old-owner-draft";Secret.Password="unsaved-rescue-fixture";
        // Hold an exclusive READ handle to the generated test profile. This
        // makes it unavailable without modifying it or fabricating corruption.
        engine.Dispose();
        string testDir=Path.GetFullPath(Path.Combine(verify,"local"));
        Expect(folder==testDir&&current==initial&&initial.Length==32&&initial.All(Uri.IsHexDigit),
               "exclusive read check restricted to the disposable profile");
        string path=Path.Combine(testDir,initial+".db");
        engine=new Engine(folder);
        loaded=false;Startup.Visibility=Visibility.Visible;
        using(var hold=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.None)){
            var menu=await engine.Ask(new{op="hello"});
            Expect(menu.B("rescue")&&menu.A("copies").Count==1,"unavailable active profile offers verified backup");
            OfferRescue(menu);
            copyName!.Text="恢复副本 B";
            await Snapshot("20-recovery");
            await RecoverCopy(true);
            Expect(pendingRescue.Length>0&&pendingRescue!=initial&&pendingRescue!=duplicate,"a second independent copy is ready");
            uncertain=new DisplayReceipt(current,peer,unknown.S("token"),Digest(unknown.S("reply")),"原档未核对的文字");
            await OpenRescue();
            Expect(loaded&&current!=initial&&state.I("turns")==22&&!state.B("cloud")&&!state.B("share")
                   &&Startup.Visibility==Visibility.Collapsed,"recovery opens a separate offline copy");
            using var afterRescue=Secret.SecurePassword;
            Expect(uncertain==null&&Input.Text.Length==0&&Notice.Text.Contains("原档案")&&page==0&&
                   !dirty&&afterRescue.Length==0&&ModelId.Text==SelectedService?.S("model")&&!ModelId.CanUndo,
                   "rescue neither replays the old receipt nor carries over a provider draft");
        }
        await Navigate(4);
        await SelectProfile(initial);
        Expect(current==initial&&state.I("turns")==48&&state.I("updates")==47,"original intact after recovery");
        var totals=state.O("trend");
        Expect(totals.I("possible")+totals.I("constrained")+totals.I("same")+totals.I("single")==48,
               "verified choices, equal wording, fixed tasks and single replies exhaust the contact's ledger");
        await Navigate(0);
        Input.Text="你把我当成家人了吗？";await SendTurn();
        Expect(state.O("trend").O("audit").S("creditKind")=="fixed"&&state.A("history")[0]!.S("via")=="本地技能",
               "relationship question reads personal evidence instead of choosing a role");
        Input.Text="别再追问";await SendTurn();
        Expect(state.O("trend").O("audit").B("obligation")&&state.O("trend").I("possible")==totals.I("possible"),
               "a boundary is not an extra voluntary outcome");
        Input.Text="我爱你。";await SendTurn();
        Expect(state.O("trend").O("audit").S("creditKind")=="fixed"&&state.I("turns")==51&&state.I("updates")==50&&
               !state.A("history")[0]!.S("reply").EndsWith('？'),"the short continuation still honors the listening boundary");
        Input.Text="说真的，我很喜欢你。";await SendTurn();
        Expect(state.O("trend").O("audit").S("creditKind")=="local"&&state.I("turns")==52&&state.I("updates")==51,
               "two local renderings still cost exactly one confirmed experience");
        await Navigate(2);
        await Snapshot("23-evidence");
        Expect(!state.B("rhythm"),"new contact defaults to no cadence adjustment");
        await SetRhythm(true);
        Expect(state.B("rhythm")&&state.I("turns")==52&&state.I("updates")==51,"form preference is not an experience");
        var rhythm=Insights.Children.OfType<Border>().Single(x=>x.Tag as string=="rhythm");
        Frame.UpdateLayout();rhythm.BringIntoView();
        await Snapshot("25-rhythm");
        await SetRhythm(false);
        Expect(!state.B("rhythm")&&state.I("turns")==52,"form adjustment can be disabled");
        await Navigate(0);
        string Visit(bool swap,string end){
            string a=swap?"临时改期":"准时到了",b=swap?"准时到了":"临时改期";
            return $"小林答应陪我，后来{a}；小叶答应陪我，后来{b}；{end}";
        }
        foreach(bool swapped in new[]{false,true}){
            Input.Text=Visit(swapped,"小林后来怎么了？");
            await SendTurn();
            string reply=state.A("history")[0]!.S("reply");
            Expect(reply.Contains("小林")&&reply.Contains(swapped?"临时改期":"准时到了")
                   &&!reply.Contains(swapped?"准时到了":"临时改期")
                   &&state.O("trend").O("audit").S("creditKind")=="fixed",
                   swapped?"exchanging events changes the fact, not the actor":"a named event lookup uses only this statement");
        }
        await Snapshot("26-attribution");
        Input.Text=Visit(false,"这次我决定再约小林。");
        await SendTurn();
        Expect(state.I("turns")==55&&state.I("updates")==54&&state.O("trend").I("bindingSeen")>=1&&
               state.O("trend").I("bindingReads")==0,"binding recognition is not enough to assign a learned influence");
        Input.Text="记住：给薄荷浇水。";await SendTurn();
        int earlierNote=state.A("history")[0]!.I("id");
        await OpenExperience(earlierNote);
        await TagEvent(earlierNote,"moment","愉快",false);
        await Navigate(0);
        Input.Text="记住：给薄荷浇水。";await SendTurn();
        Expect(state.A("history")[0]!.B("pinned")&&!state.A("history")[1]!.B("pinned")&&
               !state.A("history")[1]!.B("excluded")&&state.A("history")[1]!.A("labels").Count==1,
               "repeating a note moves its star without discarding the original experience");
        Input.Text="/name 晓舟";await SendTurn();
        int oldAlias=state.A("history")[0]!.I("id");
        await OpenExperience(oldAlias);
        await TagEvent(oldAlias,"moment","紧张",false);
        await Navigate(0);
        Input.Text="/name 晓禾";await SendTurn();
        Expect(state.A("history")[1]!.B("parked")&&state.A("history")[1]!.A("labels").Count==0,
               "a retired name hides rather than destroys its caption");
        await OpenExperience(oldAlias);
        await EditMemory(oldAlias,"include");
        await EditMemory(oldAlias,"pin");
        Expect(state.A("history")[1]!.A("labels").Count==1&&state.A("history")[0]!.B("pinned"),
               "a restored declaration is an independent bookmark");
        await Navigate(0);
        Input.Text="我叫什么？";await SendTurn();
        Expect(state.A("history")[0]!.S("reply").Contains("晓禾")&&state.I("turns")==60&&state.I("updates")==59,
               "starring an earlier declaration cannot change a current name or add a learning step");
        foreach(string incomplete in new[]{"查资料：","对照资料：","查资料“香樟树"}){
            Input.Text=incomplete;await SendTurn();
            Expect(Input.Text==incomplete&&page==0&&state.I("turns")==60,
                   "incomplete local reference keeps the original draft "+incomplete);
        }
        Input.Text="查资料“香樟树”";await SendTurn();
        Expect(page==6&&Input.Text==""&&state.I("turns")==60,"a quoted lookup opens the library without a new turn");
        await Navigate(0);
        Input.Text="你先睡吧，我把书放好也睡。";await SendTurn();
        Expect(state.O("body").B("asleep")&&state.I("turns")==60&&!Feed.IsEnabled&&Input.Text=="",
               "a direct sleep request with a compatible aside goes to care");
        int asleepVersion=state.I("version");
        foreach(string protectedText in new[]{"那行字写着「快醒醒」。","饭菜做好了，趁热吃点吧。","你先起床，再吃饭。"}){
            Input.Text=protectedText;await SendTurn();
            Expect(state.I("version")==asleepVersion&&state.O("body").B("asleep")&&Input.SelectedText==protectedText,
                   "quoted, competing or food command does not wake: "+protectedText);
        }
        Input.Text="早安，快起床！";await SendTurn();
        Expect(!state.O("body").B("asleep")&&Feed.IsEnabled&&Input.Text==""&&state.I("turns")==60,
               "addressed wake clears the blocked draft without a training turn");
        Input.Text="我改主意了，先别说话，让我缓一下。";await SendTurn();
        var paused=state.A("history")[0]!.S("reply");
        Expect(paused.Length>0&&!paused.Contains("？")&&!paused.Contains('?')&&
               state.O("trend").O("audit").S("creditKind")=="fixed"&&state.I("turns")==61,
               "request for quiet is not a follow-up question or autonomous preference");
        Input.Text="刚才我没等你说完就打断了。你现在生我的气吗？";await SendTurn();
        Expect(state.A("history")[0]!.S("via")=="本地技能"&&state.I("turns")==62&&
               state.O("trend").O("audit").S("creditKind")=="fixed",
               "a directed question after context uses local experience, not an assigned emotional stance");
        await Snapshot("28-listening");
        foreach(string type in new[]{"moment","bond"}){
            await Navigate(5);
            await DraftQuestion(type);
            await SendTurn();
            Expect(state.A("history")[0]!.S("via")=="本地技能"&&
                   state.O("trend").O("audit").S("creditKind")=="fixed",
                   "unmodified relationship prompt stays local: "+type);
        }
        Expect(state.I("turns")==64,"both local questions settled once each");
        void ClickRead(Button button)=>button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent,button));
        const string originalQuestion="事情讲完以后，你心里那点劲儿还在吗？";
        Input.Text=originalQuestion;
        ClickRead(AskMoment);
        Expect(Input.Text=="/感受 "+originalQuestion&&InputHint.Text.Contains("本轮本地")&&
               state.I("turns")==64,"moment preserves unsent wording");
        ClickRead(AskBond);
        Expect(Input.Text=="/关系 "+originalQuestion&&state.I("turns")==64,"switch replaces only the command");
        ClickRead(AskBond);
        Expect(Input.Text==originalQuestion&&state.I("turns")==64,"same button removes only the command");
        string atLimit=new string('影',Input.MaxLength-3);
        Input.Text=atLimit;ClickRead(AskMoment);
        Expect(Input.Text==atLimit&&state.I("turns")==64,"oversized suggestion never drops draft characters");
        Dismiss();
        Input.Text=originalQuestion;ClickRead(AskMoment);
        await Snapshot("29-question");
        await SendTurn();
        Expect(state.I("turns")==65&&state.A("history")[0]!.S("text")=="/感受 "+originalQuestion&&
               state.A("history")[0]!.S("via")=="本地技能"&&state.O("trend").O("audit").S("creditKind")=="fixed"
               &&Input.Text.Length==0&&!InputHint.Text.Contains("本轮本地"),"one local read, original wording saved, no mode carried over");
        ClickRead(AskBond);
        Expect(Input.Text.Trim()=="/关系"&&state.I("turns")==65,"empty draft can request a local review");
        await SendTurn();
        Expect(state.I("turns")==66&&state.A("history")[0]!.S("text")=="/关系"&&
               state.A("history")[0]!.S("via")=="本地技能"&&Input.Text.Length==0,
               "standalone relationship command commits once");
        var summary=JsonSerializer.Serialize(new{ok=true,passed=assertions.Count,checks=assertions,model=state.I("seed")},new JsonSerializerOptions{WriteIndented=true});
        File.WriteAllText(Path.Combine(verify,"ui.json"),summary);
        Close();
    }
    private void VerificationFailed(Exception e){
        if(verify!=null)File.WriteAllText(Path.Combine(verify,"ui.error"),string.Join("\n",assertions)+"\n"+e);
        Application.Current.Shutdown(3);
    }
}
