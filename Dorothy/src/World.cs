using System.IO;
using System.Text;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using Microsoft.Win32;

namespace Dorothy;

public partial class MainWindow
{
    private string shelfTab="pending";
    private JsonObject shelf=new();
    private TextBox? entryTitle,entrySource,entryBody,entryUrl,lookupTerm;
    private bool HasLocalEntryDraft=>entryTitle?.Text.Length>0||entrySource?.Text.Length>0||entryBody?.Text.Length>0;
    private ComboBox? entryKind;
    private readonly (string key,string label,string origin)[] presets=[
        ("solidot","奇客 Solidot","https://www.solidot.org/index.rss"),
        ("ithome","IT 之家","https://www.ithome.com/rss/"),
        ("nasa","NASA","https://www.nasa.gov/feed/"),
        ("who","世卫组织 · 健康饮食","https://www.who.int/zh/news-room/fact-sheets/detail/healthy-diet")];

    private void ClearSourceDraft(){
        WorldPanel.Children.Clear();InboxNav.Children.Clear();
        entryTitle=entrySource=entryBody=entryUrl=lookupTerm=null;entryKind=null;
        trace=null;switchTo=null;contactName=null;
        shelf=new();shelfTab="pending";
    }
    private Task OpenShelf()=>Run(async()=>await LoadShelf(shelfTab));
    private async Task LoadShelf(string tab,int ix=0,bool stay=false){
        var res=await engine.Ask(new{op="inbox",action="list",status=tab=="approved"?"approved":"pending",page=ix});
        RenderShelf(res,tab,stay);
    }
    private void ShelfNavigation(){
        InboxNav.Children.Clear();
        foreach(var (tab,text) in new[]{
            ("pending",$"待审核  {shelf.I("pending")}"),("approved",$"资料库  {shelf.I("approved")}"),
            ("sources","来源"),("lookup","本地查阅")}){
            var btn=Add(InboxNav,Btn(text,async(_,_)=>await Run(()=>LoadShelf(tab))));
            btn.Margin=new Thickness(0,0,8,0);
            if(tab==shelfTab){
                btn.Background=ColorOf("#DFEEE5");btn.BorderBrush=ColorOf("#BDDACD");
                btn.FontWeight=FontWeights.SemiBold;
            }
        }
        Bring.Content=shelfTab=="add"?"返回审核":"接入资料  ＋";
    }
    private void ClearWorld(){
        WorldPanel.Children.Clear();
        WorldScroll.ScrollToTop();
        ShelfNavigation();
    }
    private async void BringClick(object _,RoutedEventArgs e)=>await Run(()=>LoadShelf(shelfTab=="add"?"pending":"add"));
    private Task DecideSource(string action,int id)=>Run(async()=>{
        string status=shelfTab=="approved"?"approved":"pending";
        var result=await engine.Ask(new{op="inbox",action,id,source_id=id,status,page=shelf.I("page")});
        RenderShelf(result,shelfTab,true);
    });
    private void RenderShelf(JsonObject result,string tab,bool stay=false){
        double offset=WorldScroll.VerticalOffset;
        shelf=result.O("inbox");
        shelfTab=tab;
        ClearWorld();
        Alert(result.S("notice"));
        if(tab=="add"){ShowEntry();return;}
        if(tab=="lookup"){RenderReferences(null);return;}
        var sources=shelf.A("sources").OfType<JsonObject>().ToArray();
        if(tab=="sources"){
            var intro=new StackPanel();
            Add(intro,Txt("留下有用的来源",17,"Ink",true));
            Paragraph(intro,"最多接入 48 个来源。一个来源每 24 小时最多进 16 条，全部来源合计最多 64 条。静音后停止接收和引用，已有资料不删除。");
            Paragraph(intro,"每个网络来源只在你点击时读取一次。这里统计仍在库的资料、待审数量，以及累计拒绝和拦截次数，不是可信度评级。",6,"Dim",13);
            Add(WorldPanel,Card(intro));
            foreach(var o in sources){
                bool muted=o.B("muted");
                var p=new StackPanel();
                var dock=Add(p,new DockPanel());
                var toggle=Btn(muted?"取消静音":"静音",async(_,_)=>await DecideSource(muted?"unmute":"mute",o.I("id")));
                DockPanel.SetDock(toggle,Dock.Right);Add(dock,toggle);
                Add(dock,Txt(o.S("source")+(muted?"   ·   已静音":""),16,"Ink",true));
                if(!string.IsNullOrEmpty(o.S("url")))Add(p,CopyText(o.S("url"),12,"Dim"));
                Paragraph(p,$"在库 {o.I("approved")}      待审 {o.I("pending")}      已拒绝 {o.I("rejected")}      已拦截 {o.I("blocked")}",9);
                Add(WorldPanel,Card(p));
            }
            if(sources.Length==0)EmptyShelf("尚未接入来源。");
        }else{
            bool approved=tab=="approved";
            var info=new StackPanel();
            Add(info,Txt(approved?"已审核的参考资料":"接入不等于采信",17,"Ink",true));
            Paragraph(info,approved?"可以点「本地查阅」，或在相处时输入「查资料：关键词」。只检索已批准且未静音的资料，不把查阅计入经历。":
                "新资料先做去重、隐私与垃圾筛选。请核对原始出处再批准。资料与聊天分开，不进入情感学习或语言服务。最多暂存 96 条待审资料。",7);
            if(!approved&&shelf["intake"] is JsonObject intake){
                var stats=shelf.O("stats");
                Paragraph(info,$"本次筛选    待审核 {stats.I("accepted")}     重复 {stats.I("duplicate")}     拦截 {stats.I("blocked")}     超限 {stats.I("limited")}",12,"Accent",14);
                var blocked=intake.O("blockedBy").Where(p=>p.Value?.GetValue<int>()>0)
                    .Select(p=>$"{p.Key} {p.Value!.GetValue<int>()}").ToArray();
                if(blocked.Length>0)Paragraph(info,"拦截原因    "+string.Join("    ·    ",blocked),6,"Dim",13);
                if(intake.I("revisions")>0)
                    Paragraph(info,$"本批有 {intake.I("revisions")} 条可能是内容更正。请对照原始来源，尤其是日期、数量和地点。",6,"#96512D",13);
            }
            Add(WorldPanel,Card(info));
            foreach(var item in shelf.A("items").OfType<JsonObject>()){
                int id=item.I("id");
                bool muted=sources.Any(o=>o.I("id")==item.I("source_id")&&o.B("muted"));
                var box=new StackPanel();
                Add(box,Txt(item.S("source")+"   ·   "+LocalTime(item.N("created"))+(muted?"   ·   已静音":""),13,"Accent",true));
                Paragraph(box,item.S("title"),9,"Ink",16);
                var copy=Add(box,CopyText(item.S("excerpt"),14));
                copy.Margin=new Thickness(0,11,0,10);
                if(!string.IsNullOrEmpty(item.S("url")))Add(box,CopyText(item.S("url"),12,"Dim"));
                bool caution=!approved&&!string.IsNullOrEmpty(item.S("caution"));
                if(caution)Paragraph(box,item.S("caution"),7,"#96512D",14);
                var actions=Add(box,new WrapPanel{Margin=new Thickness(0,12,0,0)});
                if(!approved){
                    var accept=Add(actions,Btn(caution?"核对后批准":"批准入库",async(_,_)=>await DecideSource("approve",id),"Primary"));
                    accept.Margin=new Thickness(0,0,9,0);accept.IsEnabled=!muted;
                }
                var remove=Add(actions,Btn(approved?"撤回并删除摘录":"拒绝并删除摘录",async(_,_)=>{
                    if(approved&&verify==null&&MessageBox.Show(this,"只删除本地这条摘录；原始文件或网页不受影响。","撤回资料",
                        MessageBoxButton.YesNo,MessageBoxImage.Question)!=MessageBoxResult.Yes)return;
                    await DecideSource(approved?"withdraw":"reject",id);
                }));
                remove.ToolTip="删除本地摘录并保留去重标记，不删除原件。";
                Add(WorldPanel,Card(box));
            }
            if(shelf.A("items").Count==0)EmptyShelf(approved?"资料库还没有已批准的内容。":"目前没有待审核资料。");
            int ix=shelf.I("page"),num=shelf.I("pages");
            if(num>1){
                var footer=Add(WorldPanel,new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Center});
                Add(footer,Btn("上一页",async(_,_)=>await Run(()=>LoadShelf(tab,ix-1)))).IsEnabled=ix>0;
                Add(footer,Txt($"{ix+1} / {num}",14,"Dim")).Margin=new Thickness(18,0,18,0);
                Add(footer,Btn("下一页",async(_,_)=>await Run(()=>LoadShelf(tab,ix+1)))).IsEnabled=ix+1<num;
            }
        }
        if(stay){WorldScroll.UpdateLayout();WorldScroll.ScrollToVerticalOffset(offset);}
    }
    private void EmptyShelf(string text){
        var empty=new StackPanel{Margin=new Thickness(0,23,0,24)};
        Add(empty,Txt(text,16,"Dim")).HorizontalAlignment=HorizontalAlignment.Center;
        var btn=Add(empty,Btn("从本地或公开来源接入",BringClick));
        btn.HorizontalAlignment=HorizontalAlignment.Center;btn.Margin=new Thickness(0,14,0,0);
        Add(WorldPanel,Card(empty));
    }
    private async Task ShowReferences(JsonObject reference){
        await LoadShelf("lookup");
        RenderReferences(reference);
    }
    private void RenderReferences(JsonObject? request){
        ClearWorld();
        var header=new StackPanel();
        var dock=Add(header,new DockPanel());
        var go=Btn("查资料",async(_,_)=>await FindLocal(),"Primary");
        go.Margin=new Thickness(10,0,0,0);
        DockPanel.SetDock(go,Dock.Right);Add(dock,go);
        var compare=Btn("按问题对照",async(_,_)=>await FindLocal(true));
        compare.Margin=new Thickness(10,0,0,0);compare.IsEnabled=!state.O("body").B("asleep");
        DockPanel.SetDock(compare,Dock.Right);Add(dock,compare);
        lookupTerm=Add(dock,Field("在本地已批准资料中检索",120));
        lookupTerm.Text=request?.S("query")??"";
        lookupTerm.PreviewKeyDown+=async(_,e)=>{if(e.Key==Key.Enter){e.Handled=true;await FindLocal(request?.B("compare")==true);}};
        Paragraph(header,"「查资料」用空格分隔关键词。「按问题对照」找出相关原文，尽量保留上下句，比较常见单位。只查本机已批准资料，不计入经历，不交给云端。",12,"Dim",13);
        if(request?.B("compare")==true){
            Paragraph(header,$"本次对照   ·   {request.I("sources")} 个来源，{request.A("results").Count} 条原文。来源名不同不等于相互独立。",10,"Accent",13);
            if(request.B("hints")){
                bool any=request.A("results").OfType<JsonObject>().Any(v=>v.B("weak"));
                Paragraph(header,any?"「可能相关」只凭部分字词或近义词找到，可能偏题，不参与数值比较。请核对原句。":"没有找到其他字词线索。试试资料里的原名。",7,"#995D38",13);
            }
            string Units(string field)=>string.Join("、",request.A(field).Select(v=>v!.GetValue<string>()));
            if(request.A("units").Count>0||request.A("converted").Count>0){
                var lines=new List<string>();
                if(request.A("units").Count>0)lines.Add("同单位数值有差异（"+Units("units")+"）");
                if(request.A("converted").Count>0)lines.Add("换算后数值有差异（"+Units("converted")+"）");
                Paragraph(header,string.Join("；",lines)+"。请核对对象、日期和口径，数值有差异不一定矛盾。",8,"#995D38",13);
            }
            if(request.A("equivalent").Count>0)
                Paragraph(header,"有些数值在换算后相同（"+Units("equivalent")+"），仍需核对适用对象。",6,"Dim",13);
            if(request.A("results").Count<4||request.B("hints")){
                bool hints=request.B("hints");
                var more=Btn(hints?"只看原词匹配":"再查近义词和字词线索",async(_,_)=>await FindLocal(true,!hints));
                more.HorizontalAlignment=HorizontalAlignment.Left;more.Margin=new Thickness(0,10,0,0);
                more.IsEnabled=!state.O("body").B("asleep");Add(header,more);
            }
        }
        Add(WorldPanel,Card(header));
        if(request==null)return;
        foreach(var hit in request.A("results").OfType<JsonObject>()){
            var result=new StackPanel();
            Add(result,Txt($"#{hit.I("id")}    ·    "+hit.S("source"),13,"Accent",true));
            Paragraph(result,hit.S("title"),7,"Ink",17);
            if(request.B("compare")){
                var weak=hit.B("weak");
                var label=weak?"可能相关  ·  字词线索 ":"原文匹配 ";
                Paragraph(result,"接入时间  "+LocalTime(hit.N("created"))+"   ·   "+label+string.Join("、",hit.A("match").Select(x=>x!.GetValue<string>())),6,weak?"#995D38":"Dim",12);
            }
            var preview=Add(result,CopyText(hit.S("excerpt"),14));
            preview.Margin=new Thickness(0,12,0,8);
            if(hit.S("full").Length>0){
                var more=Add(result,new Expander{Header="展开完整摘录  ·  核对上下文和数字",FontSize=13,
                    Margin=new Thickness(0,3,0,10),Foreground=ColorOf("#236550")});
                var original=CopyText(hit.S("full"),14);
                original.Margin=new Thickness(0,9,0,0);more.Content=original;
                more.Expanded+=(_,_)=>{
                    preview.Visibility=Visibility.Collapsed;
                    more.Header="收起完整摘录  ·  返回节选";
                    more.Margin=new Thickness(0,12,0,10);
                };
                more.Collapsed+=(_,_)=>{
                    preview.Visibility=Visibility.Visible;
                    more.Header="展开完整摘录  ·  核对上下文和数字";
                    more.Margin=new Thickness(0,3,0,10);
                };
            }
            if(!string.IsNullOrEmpty(hit.S("url")))Add(result,CopyText(hit.S("url"),12,"Dim"));
            Add(WorldPanel,Card(result));
        }
        if(request.A("results").Count==0)
            Add(WorldPanel,Card(Txt("没有找到匹配的已批准资料。试试文中的名称和关键词，或先到「待审核」确认来源。",14,"Dim")));
    }
    private Task FindLocal(bool compare=false,bool hints=false)=>Run(async()=>{
        string query=lookupTerm!.Text.Trim();
        if(query.Length==0){Alert("先输入一句问题或几个关键词。",true);return;}
        var answer=await engine.Ask(new{op="inbox",action=compare?"compare":"lookup",query,hints});
        answer["query"]=query;
        RenderReferences(answer);
    });

    private void ShowEntry(){
        bool sleeping=state.O("body").B("asleep");
        if(sleeping){Add(WorldPanel,Card(Txt("正在休息。请先叫醒，再接入新资料。",15,"Dim")));return;}
        var local=new StackPanel();
        var web=new StackPanel();
        var titleRow=Add(local,new DockPanel());
        var jump=Btn("去公开来源  ↓",(_,_)=>web.BringIntoView());
        DockPanel.SetDock(jump,Dock.Right);jump.Margin=new Thickness(8,0,0,0);Add(titleRow,jump);
        var file=Btn("打开文稿或字幕",PickLocalText);
        file.ToolTip="本地 UTF-8：TXT、MD、SRT、VTT、JSON、JSONL";
        DockPanel.SetDock(file,Dock.Right);Add(titleRow,file);
        Add(titleRow,Txt("摘录一段文字",18,"Ink",true));
        Paragraph(local,"TXT、MD、SRT、VTT、JSON 和 JSONL 先在本机预览。QQ 和抖音仅接收手工摘录，不登录账号。请先去掉姓名、联系方式和私密对话。",7,"Dim",13);
        var first=Add(local,Split(1,1.5));
        var kind=Add(first,new StackPanel());
        Hint(kind,"类别");
        if(entryKind==null){
            entryKind=new ComboBox();
            AutomationProperties.SetName(entryKind,"资料类别");
            foreach(var (k,label) in new[]{("manual","手工摘录"),("file","本地文稿"),("qq","QQ · 手工摘录"),("douyin","抖音 · 手工摘录")})
                entryKind.Items.Add(new ComboBoxItem{Content=label,Tag=k});
            entryKind.SelectedIndex=0;
        }
        var source=Add(first,new StackPanel());Grid.SetColumn(source,2);
        Hint(source,"来源名（可选）");
        entrySource??=Field("来源名，不含账号、地址或路径",64);
        entryTitle??=Field("摘录标题",100);
        entryBody??=Field("摘录正文，最多 12000 字",12000);
        entryBody.MinHeight=112;entryBody.MaxHeight=215;
        entryBody.AcceptsReturn=true;entryBody.TextWrapping=TextWrapping.Wrap;
        entryBody.VerticalContentAlignment=VerticalAlignment.Top;entryBody.VerticalScrollBarVisibility=ScrollBarVisibility.Auto;
        static void Attach(Panel p,FrameworkElement child){
            if(child.Parent is Panel old)old.Children.Remove(child);
            Add(p,child);
        }
        Attach(kind,entryKind);Attach(source,entrySource);
        Hint(local,"标题（可选）");Attach(local,entryTitle);
        Hint(local,"正文  ·  最多 12,000 字，长文自动分段");Attach(local,entryBody);
        var submit=Add(local,Btn("提交筛选",async(_,_)=>await SubmitEntry(),"Primary"));
        submit.Margin=new Thickness(0,15,0,0);submit.HorizontalAlignment=HorizontalAlignment.Left;
        Add(WorldPanel,Card(local));
        Add(web,Txt("读取公开来源",18,"Ink",true));
        Paragraph(web,"仅点击时联网一次。公开站点会收到本次读取请求，不发送聊天、档案或账号。文章先进入待审区。",7,"Dim",13);
        var opts=Add(web,new WrapPanel{Margin=new Thickness(0,15,0,0)});
        foreach(var option in presets){
            var one=Add(opts,Btn(option.label,async(_,_)=>await FetchPublic(option.key)));
            one.ToolTip=option.origin;one.Margin=new Thickness(0,0,9,7);
        }
        Hint(web,"或输入公开 HTTPS 地址  ·  RSS、Atom、JSON Feed 或单篇网页",10);
        var row=Add(web,new DockPanel());
        var pull=Btn("读取一次",async(_,_)=>await FetchPublic(""));
        pull.Margin=new Thickness(8,0,0,0);DockPanel.SetDock(pull,Dock.Right);Add(row,pull);
        entryUrl??=Field("公开 HTTPS 地址",512);Attach(row,entryUrl);
        Paragraph(web,"不接收私有链接、查询参数、重定向或本机服务。部分代理网络不支持自填地址，可用上面的固定来源或手工摘录。",10,"Dim",13);
        Add(WorldPanel,Card(web));
    }
    private async void PickLocalText(object sender,RoutedEventArgs e){
        var dialog=new OpenFileDialog{Filter="本地文稿与字幕|*.txt;*.md;*.srt;*.vtt;*.json;*.jsonl|纯文本 / Markdown|*.txt;*.md|字幕|*.srt;*.vtt|结构化摘录|*.json;*.jsonl",CheckFileExists=true,Multiselect=false};
        if(dialog.ShowDialog(this)!=true)return;
        await Run(async()=>{
            if(HasLocalEntryDraft&&MessageBox.Show(this,"要用文件内容替换还没提交的正文、标题和来源名吗？","预览本地文稿",
                 MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
            await PreviewText(dialog.FileName);
        });
    }
    private async Task PreviewText(string path){
        string raw,fmt;
        try{
            var info=new FileInfo(path);
            fmt=info.Extension.ToLowerInvariant();
            if(info.FullName.StartsWith(@"\\")||info.FullName.IndexOf(':',2)>=0||
               new DriveInfo(Path.GetPathRoot(info.FullName)!).DriveType==DriveType.Network||
               fmt is not (".md" or ".txt" or ".srt" or ".vtt" or ".json" or ".jsonl"))
                throw new InvalidDataException();
            var parents=new Stack<DirectoryInfo>();
            for(var p=info.Directory;p!=null;p=p.Parent)parents.Push(p);
            foreach(var parent in parents)
                if((parent.Attributes&FileAttributes.ReparsePoint)!=0)throw new InvalidDataException();
            if((info.Attributes&FileAttributes.ReparsePoint)!=0||info.Length>48003)throw new InvalidDataException();
            using var stream=info.OpenRead();
            if(stream.Length>48003)throw new InvalidDataException();
            var data=new byte[checked((int)stream.Length)];
            await stream.ReadExactlyAsync(data);
            raw=new UTF8Encoding(false,true).GetString(data).TrimStart('\ufeff');
            if(raw.Length>12000||string.IsNullOrWhiteSpace(raw)||raw.IndexOf('\0')>=0)throw new InvalidDataException();
        }catch(Exception ex)when(ex is IOException or UnauthorizedAccessException or InvalidDataException or ArgumentException){
            throw new OperationException("请选择本地 UTF-8 文稿或字幕，最多 12,000 字、48 KB。");
        }
        if(fmt is not (".md" or ".txt")){
            var result=await engine.Ask(new{op="preview",format=fmt[1..],text=raw});
            raw=result.S("preview");
            if(raw.Length>12000||string.IsNullOrWhiteSpace(raw))throw new OperationException("转换后的正文不适合预览。");
        }
        ForgetText(entryBody!,raw);entryKind!.SelectedIndex=1;
        ForgetText(entryTitle!);ForgetText(entrySource!);
        Alert("仅在本机预览。核对后点「提交筛选」，不会附带文件名或路径。");
    }
    private Task SubmitEntry()=>Run(async()=>{
        var kind=(string)((ComboBoxItem)entryKind!.SelectedItem).Tag;
        var result=await engine.Ask(new{op="inbox",action="add",kind,source=entrySource!.Text,title=entryTitle!.Text,text=entryBody!.Text});
        RenderShelf(result,"pending");
        var stats=shelf.O("stats");
        if(stats.I("accepted")>0&&stats.I("duplicate")==0&&stats.I("blocked")==0&&stats.I("limited")==0){
            ForgetText(entryBody!);ForgetText(entryTitle!);ForgetText(entrySource!);
        }else{
            // The report gives aggregate counts, not an exact map to source paragraphs.
            Alert(result.S("notice")+"原稿保留在「接入资料」。请核对后只补交未收录的段落。");
        }
    });
    private void CompletePublicRead(string key,string url){
        if(key.Length==0 && entryUrl is { } draft && draft.Text.Trim()==url)ForgetText(draft);
    }
    private Task FetchPublic(string key)=>Run(async()=>{
        string url=key==""?entryUrl!.Text.Trim():presets.Single(x=>x.key==key).origin;
        if(verify!=null)throw new InvalidOperationException("验证窗口不访问网络。");
        if(MessageBox.Show(this,"只读取以下公开来源一次，不发送聊天或账号资料。确认联网？\n\n"+url,
             "读取公开来源",MessageBoxButton.YesNo,MessageBoxImage.Question)!=MessageBoxResult.Yes)return;
        Bring.Content="正在读取…";
        try{
            var answer=key==""?await engine.Ask(new{op="inbox",action="fetch",url}):
                                await engine.Ask(new{op="inbox",action="preset",key});
            CompletePublicRead(key,url);
            RenderShelf(answer,"pending");
        }finally{ShelfNavigation();}
    });
}
