using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Shapes;

namespace Dorothy;

public partial class MainWindow
{
    private readonly TextBox atlasSearch=new(){MaxLength=160,MinWidth=95,Padding=new Thickness(11,7,11,7)};
    private readonly ComboBox atlasMode=new(){Width=126,Margin=new Thickness(10,0,0,0)};
    private static readonly string[] atlasModes=["all","strong","conflict","faded","changes","pins"];
    private readonly StackPanel atlasList=new(),atlasPanel=new();
    private readonly ScrollViewer atlasScroll=new(){HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
    private readonly TextBlock atlasSummary=new(){TextWrapping=TextWrapping.Wrap,FontSize=13,Margin=new Thickness(2,11,0,14)};
    private readonly TextBlock atlasPage=new(){TextAlignment=TextAlignment.Center,VerticalAlignment=VerticalAlignment.Center};
    private readonly Grid atlasTools=new();
    private Button atlasPrev=null!,atlasNext=null!;
    private int atlasOffset,atlasLimit,atlasFocus;
    private string atlasQuery="";
    private bool changingAtlas;
    private JsonObject? atlasData;

    private static T SkyAt<T>(Panel parent,T child,int row,int col=0) where T:UIElement{
        Grid.SetRow(child,row);
        Grid.SetColumn(child,col);
        return Add(parent,child);
    }

    private static void SkyRows(Grid g,params GridLength[] heights){
        foreach(var value in heights)g.RowDefinitions.Add(new RowDefinition{Height=value});
    }

    private static void SkyCols(Grid g,params GridLength[] widths){
        foreach(var value in widths)g.ColumnDefinitions.Add(new ColumnDefinition{Width=value});
    }

    private void InitAtlas(){
        var fill=new GridLength(1,GridUnitType.Star);
        var auto=GridLength.Auto;
        SkyRows(AtlasGrid,auto,auto,fill);
        SkyAt(AtlasGrid,atlasTools,0);
        SkyCols(atlasTools,fill,auto,auto,auto);
        SkyAt(atlasTools,atlasSearch,0);
        AutomationProperties.SetName(atlasSearch,"搜索原话或输入编号");
        var hint=SkyAt(atlasTools,Txt("搜索原话中的词，或输入 #编号",14,"Dim"),0);
        hint.IsHitTestVisible=false;
        hint.Margin=new Thickness(13,0,0,0);
        hint.VerticalAlignment=VerticalAlignment.Center;
        hint.TextWrapping=TextWrapping.NoWrap;
        hint.TextTrimming=TextTrimming.CharacterEllipsis;
        atlasSearch.TextChanged+=(_,_)=>hint.Visibility=atlasSearch.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
        atlasSearch.PreviewKeyDown+=async(_,e)=>{
            if(e.Key==Key.Return){e.Handled=true;await SearchAtlas();}
        };
        foreach(var option in new[]{"全部原话","跨日巩固","待核对","已淡出","更正记录","已收藏"})atlasMode.Items.Add(option);
        atlasMode.SelectedIndex=0;
        AutomationProperties.SetName(atlasMode,"记忆范围");
        atlasMode.SelectionChanged+=async(_,_)=>{
            if(page==7&&loaded&&!busy&&!changingAtlas)await SearchAtlas();
        };
        SkyAt(atlasTools,atlasMode,0,1);
        var search=SkyAt(atlasTools,Btn("查找",async(_,_)=>await SearchAtlas(),"Primary"),0,2);
        search.Margin=new Thickness(10,0,0,0);
        var reset=SkyAt(atlasTools,Btn("重置",async(_,_)=>{
            if(busy)return;
            ResetAtlas();
            await SearchAtlas();
        }),0,3);
        reset.Margin=new Thickness(8,0,0,0);
        atlasSummary.Foreground=Ink("Dim");
        SkyAt(AtlasGrid,atlasSummary,1);
        var body=SkyAt(AtlasGrid,new Grid(),2);
        SkyCols(body,new GridLength(242),new GridLength(16),fill);
        var rail=new Grid();
        SkyRows(rail,fill,auto);
        var left=SkyAt(body,Card(rail,10),0);
        left.Margin=new Thickness(0);
        SkyAt(rail,new ScrollViewer{Content=atlasList,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,
                                  HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled},0);
        var pages=SkyAt(rail,new Grid{Margin=new Thickness(0,9,0,1)},1);
        SkyCols(pages,auto,fill,auto);
        atlasPrev=SkyAt(pages,Btn("上一页",async(_,_)=>await Run(()=>LoadAtlas(Math.Max(0,atlasOffset-atlasLimit)))),0);
        SkyAt(pages,atlasPage,0,1);
        atlasNext=SkyAt(pages,Btn("下一页",async(_,_)=>await Run(()=>LoadAtlas(atlasOffset+atlasLimit))),0,2);
        atlasPrev.Padding=atlasNext.Padding=new Thickness(10,5,10,5);
        atlasScroll.Content=atlasPanel;
        SkyAt(body,atlasScroll,0,2);
    }

    private void ResetAtlas(){
        changingAtlas=true;
        try{
            ForgetText(atlasSearch);atlasMode.SelectedIndex=0;atlasQuery="";
            atlasData=null;atlasOffset=atlasFocus=0;
            atlasSummary.Text=atlasPage.Text="";
            atlasList.Children.Clear();atlasPanel.Children.Clear();
            atlasNext.IsEnabled=atlasPrev.IsEnabled=false;
        }finally{changingAtlas=false;}
    }

    private Task SearchAtlas()=>Run(async()=>{
        atlasQuery=atlasSearch.Text.Trim();
        await LoadAtlas(0);
    });

    private void AtlasBlank(string title,string sub){
        var f=new StackPanel{Margin=new Thickness(6,16,6,14)};
        Add(f,Txt(title,19,"Ink",true));
        Add(f,Txt(sub,14,"Dim")).Margin=new Thickness(0,12,0,8);
        var chat=Add(f,Btn("回到相处",async(_,_)=>await Navigate(0)));
        chat.HorizontalAlignment=HorizontalAlignment.Left;
        chat.Margin=new Thickness(0,8,0,0);
        Add(atlasPanel,Card(f));
    }

    private async Task LoadAtlas(int offset=0,int focus=0){
        bool asleep=state.O("body").B("asleep");
        atlasTools.IsEnabled=!asleep;
        if(asleep){
            ResetAtlas();
            atlasSummary.Text="休眠中 · 已暂停回忆与更正";
            AtlasBlank("她正在睡觉","请先回到「相处」叫醒她。");
            return;
        }
        string mode=atlasModes[Math.Max(0,atlasMode.SelectedIndex)];
        string uid=current;
        int who=peer;
        var data=await engine.Ask(new{op="atlas",uid,peer=who,mode,offset,focus,query=atlasQuery});
        if(uid!=current||who!=peer||page!=7||closing)return;
        atlasData=data;
        atlasList.Children.Clear();atlasPanel.Children.Clear();
        atlasScroll.ScrollToHome();
        var c=data.O("counts");
        atlasSummary.Text=$"本地原话  {c.I("all")}     ·     跨日巩固  {c.I("strong")}     ·     待核对  {c.I("conflict")}     ·     淡出  {c.I("faded")}     ·     更正记录  {c.I("changes")}";
        atlasOffset=data.I("offset");
        atlasLimit=Math.Max(1,data.I("limit"));
        int total=data.I("total");
        atlasPrev.IsEnabled=atlasOffset>0;
        atlasNext.IsEnabled=atlasOffset+atlasLimit<total;
        atlasPage.Text=total==0?"0 / 0":$"{1+atlasOffset/atlasLimit} / {(total+atlasLimit-1)/atlasLimit}";
        var center=data.O("center");
        atlasFocus=center.I("id");
        if(atlasFocus<=0){
            bool empty=c.I("all")==0;
            AtlasBlank(empty?"星图从第一段经历开始":"没有匹配的原话",
                empty?"这里只收录当前对话对象已经确认的原话。外界素材、未送达的草稿和她生成的回复都不算个人经历。":"试试换一个关键词或切换筛选范围。被排除的记录只能在「经历」中恢复。");
            return;
        }
        foreach(var item in data.A("items").OfType<JsonObject>())AtlasRow(item);
        AtlasMap(center,data.A("links"));
        AtlasCard(center);
    }

    private static string AtlasLabel(JsonObject n)=>n.S("state") switch{
        "conflict"=>"待核对","strong"=>"跨日巩固","faded"=>"已淡出","retired"=>"已更正",
        _=>n.B("pinned")?"已收藏":n.B("wake")?"已复习":"经历"
    };

    private static string AtlasColor(JsonObject n)=>n.S("state") switch{
        "conflict"=>"#995420","retired"=>"#756785","faded"=>"#667379",_=>"#246757"
    };

    private static string Headline(JsonObject n)=>$"#{n.I("id")}   ·   {n.S("day")}   ·   {n.S("channel")}";

    private Task FollowMemory(int id)=>Run(()=>LoadAtlas(atlasOffset,id));

    private void AtlasRow(JsonObject item){
        int id=item.I("id");
        var b=Add(atlasList,Btn("",async(_,_)=>await FollowMemory(id)));
        b.Padding=new Thickness(10,8,10,8);
        b.Margin=new Thickness(0,0,1,5);
        b.HorizontalContentAlignment=HorizontalAlignment.Stretch;
        b.Background=ColorOf(id==atlasFocus?"#DFEEE5":"#FAFBF8");
        b.BorderBrush=ColorOf(id==atlasFocus?"#719D89":"#E9ECE6");
        var stack=new StackPanel();
        Add(stack,Txt(Headline(item),11.5,"Dim"));
        var label=Add(stack,Txt(item.S("text"),14,"Ink",id==atlasFocus));
        label.TextWrapping=TextWrapping.NoWrap;
        label.TextTrimming=TextTrimming.CharacterEllipsis;
        label.Margin=new Thickness(0,3,0,2);
        Add(stack,Txt(AtlasLabel(item),11.5,AtlasColor(item)));
        b.Content=stack;
        AutomationProperties.SetName(b,Headline(item)+" "+item.S("text"));
    }

    private void AtlasMap(JsonObject center,JsonArray links){
        var stack=new StackPanel();
        var header=Add(stack,new DockPanel{Margin=new Thickness(2,0,2,4)});
        var total=Txt(links.Count==0?"独立记录":links.Count+" 条关联",13,"Dim");
        DockPanel.SetDock(total,Dock.Right);Add(header,total);
        Add(header,Txt("相连的原话",16,"Ink",true));
        var nodes=links.OfType<JsonObject>().ToArray();
        var sky=new Canvas{Width=660,Height=nodes.Length==0?140:280};
        var box=Add(stack,new Viewbox{Stretch=Stretch.Uniform,MaxHeight=290,Child=sky});
        AutomationProperties.SetName(box,"记忆关联图");
        double cy=sky.Height/2;
        foreach(double r in nodes.Length==0?new[]{56d}:new[]{69d,113d}){
            var ring=Add(sky,new Ellipse{Width=2*r,Height=2*r,Stroke=ColorOf("#DCE9E0"),
                StrokeThickness=1.3,StrokeDashArray=new DoubleCollection{3,5},IsHitTestVisible=false});
            Canvas.SetLeft(ring,330-r);Canvas.SetTop(ring,cy-r);
        }
        var coords=new List<(double x,double y)>();
        for(int i=0;i<nodes.Length;i++){
            bool left=i%2==0;
            int count=left?(nodes.Length+1)/2:nodes.Length/2;
            double x=left?110:550,y=cy+(i/2-(count-1)/2.0)*88;
            coords.Add((x,y));
            Add(sky,new Line{X1=330,Y1=cy,X2=x,Y2=y,Stroke=ColorOf("#A6C8B7"),StrokeThickness=1.6,IsHitTestVisible=false});
        }
        void Mark(JsonObject n,double x,double y,bool main){
            var info=new StackPanel();
            var title=main?$"#{n.I("id")}  ·  {AtlasLabel(n)}":$"#{n.I("id")}  ·  {n.S("reason")}";
            var cap=Add(info,Txt(title,14,main?"#CEE7DA":AtlasColor(n),true));
            cap.TextWrapping=TextWrapping.NoWrap;
            cap.TextTrimming=TextTrimming.CharacterEllipsis;
            var label=Add(info,Txt(n.S("text"),16,main?"#FFFFFF":"Ink",true));
            label.TextWrapping=TextWrapping.NoWrap;label.TextTrimming=TextTrimming.CharacterEllipsis;
            label.Margin=new Thickness(0,4,0,0);
            int id=n.I("id");
            var b=Add(sky,Btn("",async(_,_)=>{if(main)await OpenExperience(id);else await FollowMemory(id);}));
            b.Width=main?188:198;b.Height=main?76:67;
            b.Padding=new Thickness(12,5,12,5);
            b.Content=info;b.HorizontalContentAlignment=HorizontalAlignment.Stretch;
            b.Background=ColorOf(main?"#225848":"#EFF5EF");
            b.BorderBrush=ColorOf(main?"#225848":"#CFE1D6");
            b.ToolTip=new TextBlock{Text=Headline(n)+"\n"+n.S("text"),MaxWidth=340,TextWrapping=TextWrapping.Wrap};
            AutomationProperties.SetName(b,title+" "+n.S("text"));
            Canvas.SetLeft(b,x-b.Width/2);Canvas.SetTop(b,y-b.Height/2);
        }
        for(int i=0;i<nodes.Length;i++)Mark(nodes[i],coords[i].x,coords[i].y,false);
        Mark(center,330,cy,true);
        Add(stack,Txt(nodes.Length==0?"暂时没有可核对的关联，未自动补全。":"点外围节点查看关联，点中心查看完整经历。相似片段不代表同一事实。",12,"Dim"));
        Add(atlasPanel,Card(stack,17));
    }

    private void AtlasCard(JsonObject n){
        int id=n.I("id");
        var stack=new StackPanel();
        var tag=AtlasLabel(n);
        Add(stack,Txt(Headline(n)+"     /     "+tag,13,AtlasColor(n),true));
        Add(stack,Txt(n.S("text"),17,"Ink",true)).Margin=new Thickness(0,8,0,8);
        var info=n.S("state") switch{
            "retired"=>"这条原话已有更正，只保留历史记录，不再作为当前依据。",
            "conflict"=>"同一字段存在不同说法。暂不采用任何一方；可发送「更正：我的字段是新内容」统一核对。",
            "faded"=>"长期没有新证据，已停止主动联想。仍能查找原文，收藏可恢复。",
            _=>$"关联天数 {n.I("days")}   ·   保留强度 {n.I("level")}%   ·   "+(n.B("wake")?"醒来后已复习":"尚未复习")+(n.B("pinned")?"   ·   已收藏":"")
        };
        Add(stack,Txt(info,13,"Dim"));
        var actions=Add(stack,new WrapPanel{Margin=new Thickness(0,14,0,0)});
        Add(actions,Btn("打开经历",async(_,_)=>await OpenExperience(id)));
        Add(actions,Btn(n.B("pinned")?"取消收藏":"收藏",async(_,_)=>await EditAtlas(id,n.B("pinned")?"unpin":"pin")));
        if(n.B("canCorrect"))Add(actions,Btn("写更正",async(_,_)=>await DraftRevision(id),"Primary"));
        Add(actions,Btn("排除",async(_,_)=>{
            if(MessageBox.Show(this,$"将 #{id} 从星图和回忆中排除？这会取消收藏和标注。若排除更正，旧说法可能重新出现。原话仍可在经历里恢复。",
                  "排除回忆",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes)
                await EditAtlas(id,"exclude");
        }));
        foreach(Button b in actions.Children){
            b.Padding=new Thickness(12,6,12,6);
            b.Margin=new Thickness(0,0,7,5);
        }
        Add(atlasPanel,Card(stack,18));
        Add(atlasPanel,Txt("星图只在本机生成。保留强度是回忆线索，不是情感、人格或事实可信度。输入「回忆：关键词」可主动查找。",12.5,"Dim")).Margin=new Thickness(3,0,6,10);
    }

    private Task EditAtlas(int id,string kind)=>Run(async()=>{
        Render(await engine.Ask(new{op="edit",uid=current,peer,id,kind}));
        await LoadAtlas(atlasOffset,kind=="exclude"||atlasMode.SelectedIndex!=0?0:id);
    });

    private async Task DraftRevision(int id){
        if(page!=7||busy||id!=atlasFocus||state.O("body").B("asleep"))return;
        if(HasDraft||Input.Text.Length!=0||uncertain!=null){
            Alert("输入框里还有草稿或未确认的消息，已原样保留。",true);return;
        }
        string who=current;
        int contact=peer;
        await Navigate(0);
        if(page!=0||busy||current!=who||peer!=contact||HasDraft||Input.Text.Length!=0||state.O("body").B("asleep"))return;
        Input.Text=$"更正 #{id}：";Input.CaretIndex=Input.Text.Length;Input.Focus();
        Alert("补充新内容后由你发送。发送前不会修改任何记忆。");
    }

    private async Task VerifyAtlas(){
        int turns=state.I("turns");
        await Navigate(7);
        Expect(page==7&&AtlasGrid.IsVisible&&atlasData!=null&&atlasData.I("total")>=17,"atlas scoped settled rows");
        Expect(atlasList.Children.Count==7&&atlasData!.A("links").Count>0,"atlas visible links and bounded page");
        await Snapshot("12-atlas");
        int first=atlasFocus;
        await FollowMemory(atlasData!.A("links")[0]!.I("id"));
        Expect(atlasFocus!=first&&atlasFocus>0,"atlas click traverses graph");
        await Run(()=>LoadAtlas(7));
        Expect(atlasOffset==7&&atlasPrev.IsEnabled,"atlas pagination");
        atlasSearch.Text="#"+first;
        await SearchAtlas();
        Expect(atlasData!.I("total")==1&&atlasFocus==first,"atlas exact provenance");
        Input.Text="先保留的草稿";
        await DraftRevision(first);
        Expect(page==7&&Input.Text=="先保留的草稿","atlas does not overwrite composer");
        ForgetText(Input);
        await DraftRevision(first);
        Expect(page==0&&Input.Text==$"更正 #{first}："&&state.I("turns")==turns,"revision is a draft only");
        ForgetText(Input);ResetAtlas();
    }

    private async Task VerifyAtlasJourney(){
        // Disposable QA profile only. The release never seeds a person's history.
        if(verify==null)throw new InvalidOperationException();
        Width=1280;Height=860;
        await Run(async()=>Render(await engine.Ask(new{op="create",name="星图示例"})));
        await Navigate(7);
        Expect(atlasFocus==0&&atlasData!.I("total")==0&&!state.B("cloud"),"blank independent atlas");
        await Navigate(0);
        foreach(string sample in new[]{
            "我的观测代号是晚风","我的观测代号是芦苇"
        }){Input.Text=sample;await SendTurn();}
        await Navigate(7);
        Expect(atlasData!.O("counts").I("conflict")==2&&atlasData!.A("links").Count==1,"two incompatible observations");
        await Navigate(0);
        Input.Text="更正：我的观测代号是月白";await SendTurn();
        await Navigate(7);
        Expect(atlasData!.O("counts").I("conflict")==0&&atlasData!.O("counts").I("changes")==3,"field correction reconciles prior sources");
        await Snapshot("13-revisions");
        await Navigate(0);
        foreach(string sample in new[]{
            "记住：在银杏巷买了铜制望远镜。",
            "银杏巷的老钟楼修好了。",
            "海风把灯塔旁的雾吹散了。",
            "我在白鹭湾画了灯塔。",
            "铜制望远镜里有一弯月亮。",
            "在白鹭湾看到了第一颗星。",
            "我带着铜制望远镜，在白鹭湾看见了灯塔。"
        }){Input.Text=sample;await SendTurn();}
        await Care("sleep");await Navigate(7);
        Expect(!atlasTools.IsEnabled&&atlasData==null&&atlasList.Children.Count==0,"sleep clears and locks atlas");
        await Navigate(0);await Care("wake");await Navigate(7);
        Expect(atlasFocus>0&&atlasData!.A("links").Count>=2&&atlasData!.O("center").B("wake"),"waking restores scoped atlas");
        await Snapshot("15-constellation");
        int selected=atlasFocus;
        await EditAtlas(selected,"pin");
        Expect(atlasData!.O("center").B("pinned")&&state.I("turns")==10,"star without replay");
        await EditAtlas(selected,"unpin");
        Expect(!atlasData!.O("center").B("pinned")&&state.I("turns")==10,"unstar without replay");
        double oldW=Width,oldH=Height;
        Width=980;Height=650;
        await Snapshot("14-atlas-small");
        Expect(atlasGridFits(),"atlas toolbar fits minimum window");
        Width=oldW;Height=oldH;
        await OpenExperience(selected);
        Expect(page==1&&cursor==selected&&Search.Text=="#"+selected,"atlas opens original experience");
        bool atlasGridFits()=>atlasTools.ActualWidth>0&&atlasMode.ActualWidth>=100&&atlasSearch.ActualWidth>110;
    }
}
