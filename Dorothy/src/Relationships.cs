using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Automation;
using System.Windows.Media;

namespace Dorothy;

public partial class MainWindow
{
    private TextBox Field(string label,int limit=80){
        var t=new TextBox{MaxLength=limit,ToolTip=label};
        AutomationProperties.SetName(t,label);
        return t;
    }
    private TextBlock Hint(Panel host,string label,int top=12){
        var t=Add(host,Txt(label,13,"Dim",true));
        t.Margin=new Thickness(0,top,0,8);return t;
    }
    private static Grid Split(double left=1,double right=1){
        var g=new Grid();
        g.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(left,GridUnitType.Star)});
        g.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(16)});
        g.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(right,GridUnitType.Star)});
        return g;
    }
    private Border Side(Grid g,StackPanel p,int index){
        var card=Add(g,Card(p));Grid.SetColumn(card,index*2);return card;
    }
    private TextBox? contactName;
    private ComboBox? switchTo;
    private JsonObject? trace;
    private static string QuestionText(string key)=>key switch{
        "moment"=>"你现在心情怎么样？",
        "bond"=>"你觉得我们是什么关系？",
        _=>throw new ArgumentException("未知的相处问题")
    };
    private async Task DraftQuestion(string key){
        if(page!=5||!loaded||busy||closing)return;
        if(state.O("body").B("asleep")){Alert("请先叫醒 Dorothy。");return;}
        if(!string.IsNullOrEmpty(contactName?.Text)){
            Alert("上方有尚未确认的对象代号。请先完成或清空，再提问。");return;
        }
        if(Input.Text.Length>0){
            Alert("「相处」里有未发送的草稿，未替换。可以先点「回到相处」核对。");return;
        }
        var owner=current;
        var speaker=peer;
        await Navigate(0);
        if(!loaded||closing||page!=0||current!=owner||peer!=speaker||Input.Text.Length>0||
           state.O("body").B("asleep"))return;
        Input.Text=QuestionText(key);
        Input.CaretIndex=Input.Text.Length;
        Input.Focus();
        Alert("已填入问题，尚未发送。原句由本地回顾；改写后按当前模型设置处理。");
    }
    private Task ChangeContact(string kind,int id=0)=>Run(async()=>{
        string name=contactName?.Text.Trim()??"";
        if(kind!="rename"&&HasDraft&&verify==null&&
           MessageBox.Show(this,"切换对话对象会清空尚未提交的对话和资料草稿，并关闭语言协作。继续吗？","切换对话对象",
               MessageBoxButton.YesNo,MessageBoxImage.Question)!=MessageBoxResult.Yes)return;
        Render(await engine.Ask(new{op="contact",kind,name,id}));
        await ShowRelationships(false);
        Relations.ScrollToTop();
    });
    private static string LocalTime(double seconds)=>
        DateTimeOffset.FromUnixTimeSeconds((long)seconds).LocalDateTime.ToString("MM-dd  HH:mm");
    private async Task ShowRelationships(bool reset){
        JsonObject record=(await engine.Ask(new{op="trace"})).O("trace");
        trace=record;
        var host=RelationsPanel;
        host.Children.Clear();
        if(reset)Relations.ScrollToTop();
        bool sleeping=state.O("body").B("asleep");
        var profile=new StackPanel();
        var top=Add(profile,new DockPanel());
        var talk=Btn("回到相处  →",async(_,_)=>await Navigate(0));
        DockPanel.SetDock(talk,Dock.Right);Add(top,talk);
        Add(top,Txt("此刻在和谁相处？",18,"Ink",true));
        var entry=Add(profile,Split(1,1.15));
        var current=Add(entry,new StackPanel());
        Hint(current,"当前对话对象");
        var row=Add(current,new DockPanel());
        var choose=Btn("切换",async(_,_)=>{
            if(switchTo?.SelectedItem is ComboBoxItem pick)await ChangeContact("select",(int)pick.Tag);
        });
        choose.Margin=new Thickness(9,0,0,0);
        DockPanel.SetDock(choose,Dock.Right);Add(row,choose);
        switchTo=Add(row,new ComboBox());
        AutomationProperties.SetName(switchTo,"选择对话对象");
        foreach(var v in state.A("contacts").OfType<JsonObject>()){
            var line=new ComboBoxItem{Content=v.S("name"),Tag=v.I("id")};
            switchTo.Items.Add(line);
            if(v.B("active"))switchTo.SelectedItem=line;
        }
        choose.IsEnabled=false;
        switchTo.SelectionChanged+=(_,_)=>choose.IsEnabled=!sleeping
             &&switchTo?.SelectedItem is ComboBoxItem pick&&(int)pick.Tag!=peer;
        var extra=Add(entry,new StackPanel());
        Grid.SetColumn(extra,2);
        Hint(extra,"用一个本地代号，新建对象或为当前对象改名");
        var buttons=Add(extra,new DockPanel());
        var rename=Btn("改名",async(_,_)=>await ChangeContact("rename"));
        rename.IsEnabled=!sleeping;
        rename.Margin=new Thickness(8,0,0,0);
        DockPanel.SetDock(rename,Dock.Right);Add(buttons,rename);
        var create=Btn("新建",async(_,_)=>await ChangeContact("add"));
        create.IsEnabled=!sleeping;
        create.Margin=new Thickness(8,0,0,0);
        DockPanel.SetDock(create,Dock.Right);Add(buttons,create);
        contactName=Add(buttons,Field("对话对象代号，不是关系标签",24));
        contactName.IsEnabled=!sleeping;
        Paragraph(profile,sleeping?"Dorothy 在睡觉。请先叫醒，再切换对话对象。":
            "同一个 Dorothy，身体和成长连续。不同对象的原话、收藏和相处预测分开保存。切换会关闭语言协作。这里不识别真人身份。",13,"Dim",13);
        Add(host,Card(profile));
        var a=Add(host,Split());
        for(int i=0;i<2;i++){
            string key=i==0?"moment":"bond";
            var info=new StackPanel();
            var header=Add(info,new DockPanel());
            var ask=Btn("问问她  →",async(_,_)=>await DraftQuestion(key));
            ask.IsEnabled=!sleeping;
            ask.ToolTip=sleeping?"请先叫醒 Dorothy":"填入「"+QuestionText(key)+"」，不自动发送";
            AutomationProperties.SetName(ask,"在相处中填写问题："+QuestionText(key));
            DockPanel.SetDock(ask,Dock.Right);Add(header,ask);
            var heading=Add(header,Txt(i==0?"当时的感受":"相处的变化",17,"Ink",true));
            heading.VerticalAlignment=VerticalAlignment.Center;
            var words=record.O("matches").A(key).OfType<JsonObject>().ToArray();
            var near=record.O("similar").A(key);
            string main=words.Length>0?string.Join("  /  ",words.Select(x=>x.S("name"))):
                near.Count>0?$"找到 {near.Count} 段相似经历":"还没有可比的记录";
            var emphasis=Add(info,Txt(main,20,i==0?"#237862":"#98633C",true));
            emphasis.Margin=new Thickness(0,13,0,0);
            Paragraph(info,i==0?"对比身体读数、预测和预期之外的变化，不把单一压力值当成情绪。":
                "对比与这个对象相处时的长短期预期，不把次数当作亲密程度。",9,"Dim",13);
            foreach(var w in words)
                Paragraph(info,w.S("name")+"  ·  来源 "+string.Join("、",w.A("ids").Select(v=>"#"+v)),8,"Ink",13);
            if(near.Count>0)AddExperienceLinks(info,near);
            var card=Side(a,info,i);
            card.Background=ColorOf(i==0?"#EDF6ED":"#FBF3E7");
        }
        var c=new StackPanel();
        var line2=Add(c,new DockPanel());
        var nameIt=Btn("在经历里描述",async(_,_)=>await Navigate(1));
        DockPanel.SetDock(nameIt,Dock.Right);Add(line2,nameIt);
        Add(line2,Txt("这些词从哪里来？",16,"Ink",true));
        Paragraph(c,"可以在「经历」中给同一刻留下几个词，也可以不命名。同一个词至少出现在两段相似经历里，而且比在其他经历中更常见，这里才引用。它们是你留下的描述，不会指定她的感受或关系。",9,"Dim",13);
        Add(host,Card(c));
        ShowPatterns(host,record);
        var last=record.O("recent");
        if(last.Count==0){
            Add(host,Card(Txt("目前没有可回顾的相处记录。下次真正接上话之后，才能比较预测和实际变化。",14,"Dim")));
            return;
        }
        var summary=new StackPanel();
        var s=last.O("social");
        Add(summary,Txt($"相处预测   /   第 {record.I("current")} 号经历",17,"Ink",true));
        Paragraph(summary,$"和这个对象已有 {s.I("contacts")} 次回执、{s.I("count")} 次可以验证的后续接触。只在收到下一次实际输入后，才验证上一次的判断。");
        if(s.I("count")>0){
            string[] labels={"精力变化","负荷变化","内容重合","回访间隔¹","连续接触","输入量变化"};
            var t=Add(summary,new Grid{Margin=new Thickness(0,17,0,0)});
            for(int j=0;j<5;j++)t.ColumnDefinitions.Add(new ColumnDefinition());
            void Cell(int i,int j,string value,bool heading=false){
                var label=Add(t,Txt(value,13,j==0?"Ink":j==3?"Accent":"Dim",heading||j==3));
                label.Margin=new Thickness(2,6,0,6);
                Grid.SetRow(label,i);Grid.SetColumn(label,j);
            }
            t.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
            string[] heads={"观测量","刚刚实测","短期预测","合并预测","长期预测"};
            for(int k=0;k<5;k++)Cell(0,k,heads[k],true);
            for(int j=0;j<6;j++){
                t.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
                Cell(j+1,0,labels[j]);
                string[] channels={"observed","recent","expected","long"};
                for(int k=0;k<4;k++){
                    double v=s.A(channels[k])[j]!.GetValue<double>();
                    string value=j is 0 or 1 or 5?v.ToString("+0.000;-0.000;0.000"):Pct(v);
                    Cell(j+1,k+1,value);
                }
            }
            Paragraph(summary,"¹ 间隔按 秒数 ÷（秒数 + 3600）显示，50% 对应 1 小时。短期、长期与合并列预测下一次接触，实测列记录刚刚发生的变化。",10,"Dim",12);
            if(s.A("expertWeights").Count==6){
                Paragraph(summary,"合并预测不是两列的均值。每项观测各自比较六种方法，只用已发生的后续接触来更新权重。",10,"Dim",13);
                string[] readers={"个人长短期","校正参考","近期均值","近期加权","相似后续","相似身体状态"};
                var byMethod=s.A("expertWeights").Select((r,i)=>(name:readers[i],
                       share:r!.AsArray().Average(v=>v!.GetValue<double>()))).OrderByDescending(a=>a.share);
                Paragraph(summary,"本次平均占比    "+string.Join("   ·   ",byMethod.Select(x=>x.name+" "+Pct(x.share))),6,"Accent",12);
                double shared=s.A("sharedWeight").Select(x=>x!.GetValue<double>()).DefaultIfEmpty().Average();
                Paragraph(summary,"同一档案的匿名汇总包括不同对象的数值，不带原话或名字。这项参考在本次混合中的平均占比为 "+Pct(shared)+"。",6,"Dim",12);
            }
            var window=last.O("horizon");
            var motif=last.O("motif");
            if(motif.A("weights").Count==4){
                var active=Enumerable.Range(0,4).Where(i=>motif.A("weights")[i]!.GetValue<double>()>0).ToList();
                int available=motif.I("count");
                Add(summary,Txt("相似的话，后来发生了什么？",15,"Ink",true)).Margin=new Thickness(0,17,0,0);
                if(active.Count==0){
                    Paragraph(summary,available<motif.I("minimum")?
                        $"目前有 {available} 段同一对象的可比记录。至少积累 {motif.I("minimum")} 段后，才检验反复出现的字词是否有用。":
                        $"比较了 {available} 段相处记录。当前线索或预测改善不足，这次沿用原预测。",6,"Dim",13);
                }else{
                    Paragraph(summary,$"只看此人的原话和后来实际发生的变化。在后 {motif.I("holdout")} 个观测点，部分字词的预测比原方法和仅看时间顺序更准。以下修正只用于这次回应。",6,"Dim",13);
                    foreach(int dimension in active){
                        double before=s.A("expected")[2+dimension]!.GetValue<double>();
                        double after=motif.A("prediction")[dimension]!.GetValue<double>();
                        string Format(double x)=>dimension==3?x.ToString("+0.000;-0.000;0.000"):Pct(x);
                        Paragraph(summary,$"{labels[dimension+2]}    {Format(before)}   →   {Format(after)}",4,"Accent",13);
                    }
                    Paragraph(summary,"这是对字词和后续变化的关联，不代表理解了话外之意，也不会用词语给关系打分。",6,"Dim",12);
                }
            }
            if(window.A("changes").Count==2){
                Paragraph(summary,"对比自主选择后实际发生的变化。遇到持续变化时，旧经验会逐渐降低影响，但原记录仍然保留。",12,"Ink",13);
                Paragraph(summary,$"本次两种回应的近期片段权重：{Pct(window.A("changes")[0]!.GetValue<double>())}、{Pct(window.A("changes")[1]!.GetValue<double>())}。这是对历史的取舍，不是喜欢程度。",5,"Dim",12);
            }
        }
        Paragraph(summary,"这些数据是本地学习信号，不代表已拥有人的感受。",10,"Dim",12);
        Add(host,Card(summary));
    }

    private void AddExperienceLinks(Panel host,JsonArray numbers,string label=""){
        var buttons=Add(host,new WrapPanel{Margin=new Thickness(0,8,0,0)});
        if(label.Length>0)Add(buttons,Txt(label,13,"Dim")).Margin=new Thickness(0,7,9,0);
        foreach(var n in numbers){
            int id=n!.GetValue<int>();
            var b=Add(buttons,Btn("#"+id,async(_,_)=>await OpenExperience(id)));
            b.ToolTip="查看这一段经历"; b.Margin=new Thickness(0,0,6,4);
            AutomationProperties.SetName(b,"查看经历 "+id);
        }
    }
    private void ShowPatterns(Panel host,JsonObject record){
        var patterns=record.O("patterns");
        if(patterns.Count==0)return;
        var p=new StackPanel();
        Add(p,Txt("还没有名字的规律",17,"Ink",true));
        Paragraph(p,"只用这个对象的数值经历寻找反复出现的状态，不读取称呼或描述。先从较早的记录学习，再用后约三分之一的记录查验。联系消失时，不保留原来的判断。",8,"Dim",13);
        string[] senses={"精力变化","负荷变化","话题重合度","再见间隔","连续交谈比例","输入量变化"};
        foreach(string d in new[]{"moment","bond"}){
            var result=patterns.O(d);
            int total=result.I("pairs");
            var axes=result.A("axes").OfType<JsonObject>().ToList();
            string scale=d=="moment"?"当时的感受":"相处的变化";
            Add(p,Txt(scale+$"   ·   {total} 段前后可比的经历",14,"Ink",true)).Margin=new Thickness(0,15,0,0);
            if(axes.Count==0){
                Paragraph(p,total<result.I("minimum")?$"至少有 {result.I("minimum")} 段连续观测才作比较，暂不归类。":
                    "还没有跨时间反复出现、能在后续记录中得到验证的规律。",5,"Dim",13);
                continue;
            }
            foreach(var axis in axes){
                string feature=senses[axis.I("feature")];
                string side=axis.I("sign")>0?"偏高":"偏低";
                Paragraph(p,$"过去出现过相似的状态。几项变化合在一起看，最明显的线索是「{feature}」{side}。",8,"Accent",14);
                Paragraph(p,$"在后 {axis.I("holdout")} 段上，组合变化的预测误差较早期均值低 {axis.N("gain"):P0}。",4,"Dim",12);
                AddExperienceLinks(p,axis.A("examples"),"相似");
                AddExperienceLinks(p,axis.A("contrast"),"对照");
            }
        }
        Paragraph(p,"不同规律可以同时出现。这里只显示近 96 条未排除经历中的关联，不推断原因或关系身份。",12,"Dim",12);
        Add(host,Card(p));
    }

    private void CaptionEditor(Panel block,JsonObject row,Panel actions){
        var panel=new StackPanel{Visibility=Visibility.Collapsed};
        var tags=Add(panel,new WrapPanel{Margin=new Thickness(0,9,0,0)});
        int id=row.I("id");
        var labels=row.A("labels");
        foreach(var word in labels.OfType<JsonObject>()){
            string kind=word.S("domain"),text=word.S("name");
            var del=Add(tags,Btn((kind=="moment"?"感受  ":"关系  ")+text+"   ×",async(_,_)=>await TagEvent(id,kind,text,true)));
            del.Margin=new Thickness(0,4,7,0);del.ToolTip="移除这条描述";
        }
        var field=Add(panel,new DockPanel{Margin=new Thickness(0,12,0,0)});
        var type=new ComboBox{Width=108,Margin=new Thickness(0,0,8,0)};
        AutomationProperties.SetName(type,"描述的是感受还是关系");
        type.Items.Add("感受");type.Items.Add("关系");type.SelectedIndex=0;
        DockPanel.SetDock(type,Dock.Left);Add(field,type);
        var input=Field("你的描述，最多十八个字",18);
        var submit=Btn("留下描述",async(_,_)=>await TagEvent(id,type.SelectedIndex==0?"moment":"bond",input.Text,false));
        submit.Margin=new Thickness(8,0,0,0);DockPanel.SetDock(submit,Dock.Right);Add(field,submit);
        Add(field,input);
        Paragraph(panel,"只是给这段经历留下你的说法。多个词可以并存，命名不改变已学到的反应。",6,"Dim",12);
        var toggle=Add(actions,Btn(labels.Count==0?"描述":$"描述 · {labels.Count}",(_,_)=>{
            panel.Visibility=panel.IsVisible?Visibility.Collapsed:Visibility.Visible;
            if(panel.IsVisible)input.Focus();
        }));
        toggle.Margin=new Thickness(0,0,8,0);
        Add(block,panel);
    }

    private Task TagEvent(int id,string domain,string name,bool remove)=>Run(async()=>{
        double offset=TimelineScroll.VerticalOffset;
        Render(await engine.Ask(new{op="label",id,domain,name,remove}));
        await ReloadTimeline(offset);
    });
}
