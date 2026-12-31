using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;

namespace Dorothy;

public partial class MainWindow
{
    // Render the current contact's projection. Opening this view never
    // counts as a wake, a feedback receipt, or a training observation.
    private void ContextPanel(JsonObject data, bool sleeping){
        var c=data.O("context");var s=data.O("consolidation");
        if(c.Count==0||s.Count==0)return;
        var panel=new StackPanel();
        var card=Add(Insights,Card(panel,22));
        card.Tag="context-growth";
        AutomationProperties.SetName(card,"情境与巩固");
        bool paused=!data.B("enabled")||data.B("paused");
        var head=Add(panel,new DockPanel());
        var phase=sleeping?"等待叫醒":paused?"已暂停":"只看当前对象";
        var tag=new Border{Child=Txt(phase,12,"#425677",true),Padding=new Thickness(12,5,12,5),
            Background=ColorOf("#ECF1F8"),CornerRadius=new CornerRadius(14)};
        DockPanel.SetDock(tag,Dock.Right);Add(head,tag);
        Add(head,Txt("情境与巩固",19,"Ink",true)).VerticalAlignment=VerticalAlignment.Center;
        Paragraph(panel,sleeping?"她还在睡。叫醒后才会整理已有的回访，空睡一觉不会增加证据。":
            paused?"以下是已有记录。个人适配已暂停，这些判断暂不参与回应。":
            "你可以问「你在不同情况下会怎么回应？」或「你睡醒后学到了什么？」",6,"Dim",13);
        var pair=Add(panel,new UniformGrid{Columns=2,Margin=new Thickness(-5,12,-5,1)});
        StackPanel Pane(string title,string fill,string accent){
            var content=new StackPanel();
            Add(content,Txt(title,13,accent,true));
            Add(pair,new Border{Child=content,Background=ColorOf(fill),CornerRadius=new CornerRadius(12),
                Margin=new Thickness(5,0,5,0),Padding=new Thickness(16,14,16,13)});
            return content;
        }
        var a=Pane("话题与回应","#EFF6F0","#276049");
        var b=Pane("醒来后的回访","#F0F3F9","#425677");
        var last=c.O("latest");
        int n=c.I("window"),required=c.I("required");
        Add(a,Txt(last.Count>0?$"最近区分了 {c.I("matches")} 次":n>=required?"还没有采用区分":$"{n} / {required} 条反馈",
            17,"Ink",true)).Margin=new Thickness(0,7,0,0);
        if(last.Count>0){
            Paragraph(a,$"上次比较了 {last.I("inside")} 条相关反馈和 {last.I("outside")} 条其他反馈，覆盖 {last.I("days")} 个共同记录日。",5,"Dim",13);
            AddExperienceLinks(a,new JsonArray(last.I("id")),"上次回应");
        }else{
            Paragraph(a,n>=required?"同样的回应在两组话题中要得到稳定且相反的反馈，才会作区分。":
                "先积累两组可区分的反馈。没有明确的确认或纠偏，就不猜测哪种回应更合适。",5,"Dim",13);
        }
        bool candidate=s.I("born")>0;
        string status=s.B("active")?(paused||sleeping?"已核实，暂不应用":"已通过核对"):s.B("veto")?"已停用旧修正":
            candidate?"正在用新回访核对":s.I("pending")>0?$"待整理 {s.I("pending")} 对":"还在积累";
        Add(b,Txt(status,17,"Ink",true)).Margin=new Thickness(0,7,0,0);
        Paragraph(b,$"{s.I("cycles")} 次醒来，共整理 {s.I("consolidated")} 对回访，跨 {s.I("days")} 个记录日。"+
            (candidate?$"后续核对 {s.I("effective")} / {s.I("required")} 对，跨 {s.I("testDays")} / {s.I("requiredDays")} 天。":
             "只检查精力和负荷的预测，不改变实际身体状态。"),5,"Dim",13);

        var view=data.O("longitudinal");
        var goal=view.O("active");
        var previous=view.A("past").OfType<JsonObject>().FirstOrDefault();
        string Method(JsonObject item)=>item.I("motor")==0?"倾听":"给出思路";
        string Result(JsonObject item)=>item.S("state") switch{
            "supported"=>"后续仍然如此","reversed"=>"后续方向相反",
            "elapsed"=>"已搁置，未作判断",_=>"后续没有稳定方向"};
        if(view.I("total")>0){
            string line=goal.Count>0?
                $"核对中：{Method(goal)}是否仍得到更多确认？后续反馈 {goal.I("observed")} / {goal.I("required")}。":
                previous!=null?$"上次核对的是「{Method(previous)}得到更多确认」：{Result(previous)}。":
                "暂时没有足够稳定的差别，不急着下结论。";
            Paragraph(panel,$"相处变化   /   {line}",11,"Accent",13);
        }
        var detail=new StackPanel();
        var more=Add(panel,new Expander{Header="查看适用条件与预测对照",Content=detail,Margin=new Thickness(0,13,0,0),
            FontSize=13,Foreground=Ink("Accent")});
        AutomationProperties.SetAutomationId(more,"ContextEvidence");
        AutomationProperties.SetName(more,"查看适用条件与预测对照");
        void Title(string text)=>Add(detail,Txt(text,14,"Ink",true)).Margin=new Thickness(0,14,0,0);
        Title("相处变化   /   只用可核对的桌面反馈");
        Paragraph(detail,$"累计 {view.I("total")} 条，跨 {view.I("days")} 个记录日。可以问「我们相处久了有什么变化？」。没有反馈的日子不算负面评价。",5,"Dim",13);
        if(view.I("total")>0){
            var cells=Add(detail,new UniformGrid{Columns=4,Margin=new Thickness(-3,8,-3,0)});
            int j=0;
            foreach(var chunk in view.A("windows").OfType<JsonObject>()){
                var cell=new StackPanel();
                int span=view.I("windowDays");
                Add(cell,Txt(j==0?$"近 {span} 天":$"前 {span*j+1}–{span*(j+1)} 天",12,"Dim"));
                Add(cell,Txt($"{chunk.I("count")} 条 · {chunk.I("days")} 天",13,"Ink",true)).Margin=new Thickness(0,4,0,0);
                Add(cells,new Border{Child=cell,Background=ColorOf("#F1F6F2"),CornerRadius=new CornerRadius(9),
                    Padding=new Thickness(10,9,10,9),Margin=new Thickness(3,0,3,0)});
                j++;
            }
            Paragraph(detail,$"已核对 {view.I("finished")} 次：{view.I("supported")} 次得到支持、{view.I("reversed")} 次方向反转；另有 {view.I("elapsed")} 次到期搁置。每次只看提出判断之后的新证据。",6,"Ink",13);
            if(goal.Count>0)AddExperienceLinks(detail,goal.A("sources"),"当前依据起止");
            if(previous!=null){
                AddExperienceLinks(detail,previous.A("sources"),"上次依据起止");
                if(previous.A("tested").Count>0)AddExperienceLinks(detail,previous.A("tested"),"后续反馈");
            }
        }
        Title("什么时候区分话题");
        Paragraph(detail,$"当前有 {n} 条可比较反馈。每组至少 {required/2} 条，至少有 3 天能在同一渠道、相近时段比较相同回应。话题不明确就沿用原判断；找到区别时，替代总体倾向，不重复加权。",5,"Ink",13);
        Paragraph(detail,$"最近 {c.I("compared")} 次可核对的回应中，按情境区分 {c.I("matches")} 次，其中 {c.I("shared")} 次用到了经授权的私信反馈。专号默认不参与这项比较，可在「专号与创作」分别开启。",4,"Dim",13);
        Title("怎样检验睡醒后的修正");
        Paragraph(detail,$"至少 {s.I("minPairs")} 对回访、{s.I("minDays")} 个记录日和 {s.I("minCycles")} 次有效整理，才提出修正。再用后续不同日期的回访核对，持续优于原预测和个人预测才采用。",5,"Ink",13);
        if(s.I("days")>0){
            string Drift(string key){
                var v=s.A(key);
                return $"精力 {Sign(v[0]!.GetValue<double>())}　负荷 {Sign(v[1]!.GetValue<double>())}";
            }
            Paragraph(detail,$"实测减去清醒时预测，正数表示低估。\n近 7 个记录日　 {Drift("fast")}\n近 56 个记录日　{Drift("slow")}",5,"Dim",13);
        }
        if(s.A("sources").Count>0)AddExperienceLinks(detail,s.A("sources"),"候选依据起止");
        if(s.I("tested")>0){
            Paragraph(detail,$"后续 {s.I("tested")} 对的均方误差（越小越好）　共享 {s.N("sharedMse"):G4}，个人 {s.N("baselineMse"):G4}，巩固 {s.N("candidateMse"):G4}。",6,"Ink",13);
        }
        Paragraph(detail,$"最近 {c.I("compared")} 次可核对的回应中，{c.I("sleepUses")} 次用了睡醒修正。这些记录不代表关系好坏。",5,"Dim",13);
    }

    private async Task VerifyContextGrowth(){
        if(verify==null)throw new InvalidOperationException();
        Width=1240;Height=850;
        await Run(async()=>Render(await engine.Ask(new{op="create",name="复盘示例"})));
        JsonObject Rest()=>state.O("adaptation").O("consolidation");
        JsonObject Scene()=>state.O("adaptation").O("context");
        Border View()=>Insights.Children.OfType<Border>().Single(x=>x.Tag as string=="context-growth");
        async Task Talk(string text){await Navigate(0);Input.Text=text;await SendTurn();}
        async Task FocusCard(){
            await Navigate(2);
            Growth.UpdateLayout();
            Growth.ScrollToVerticalOffset(Growth.VerticalOffset+View().TranslatePoint(new Point(),Growth).Y-10);
        }
        await FocusCard();
        Expect(Rest().I("pairs")==0&&Scene().I("window")==0&&!Rest().B("active")&&View().ActualWidth>550,"blank profile starts with no conditional or wake prior");
        await Talk("清晨，远处的山坡上开满了白花。");
        await Talk("傍晚我沿河堤走到了那座石桥。");
        await Talk("窗边有一株刚长出叶子的小树。");
        await FocusCard();
        int observed=Rest().I("pending");
        Expect(observed>0&&Rest().I("cycles")==0,"unsealed paired observations before sleep");
        await Navigate(0);await Care("sleep");await FocusCard();
        Expect(state.O("body").B("asleep")&&Rest().I("pending")==observed,"sleep is not a wake");
        await Navigate(0);await Care("wake");await FocusCard();
        Expect(Rest().I("consolidated")==observed&&Rest().I("pending")==0&&Rest().I("cycles")==1&&!Rest().B("active"),"one wake seals measured pairs but cannot approve a correction");
        await Snapshot("36-context");
        var more=((StackPanel)View().Child).Children.OfType<Expander>().Single();
        more.IsExpanded=true;Width=980;Height=650;
        await Snapshot("37-context-compact");
        Expect(Growth.ScrollableWidth<1&&more.ActualWidth>535,"context evidence fits compact window");
        await Navigate(0);await Care("sleep");await Care("wake");await FocusCard();
        Expect(Rest().I("cycles")==1&&Rest().I("pairs")==observed,"empty wake never multiplies the evidence");
        await Talk("你睡醒后学到了什么？");
        Expect(state.A("history")[0]!.S("reply").Contains("整理了")&&state.A("history")[0]!.S("via")=="本地技能","sleep self-report stays local");
        await Talk("你在不同情况下会怎么回应？");
        Expect(state.A("history")[0]!.S("reply").Contains("条反馈")&&state.A("history")[0]!.S("via")=="本地技能","conditional self-report stays local");
        await Talk("我们相处久了有什么变化？");
        Expect(state.A("history")[0]!.S("reply").Contains("逐次核对")&&state.A("history")[0]!.S("via")=="本地技能","longitudinal self-report makes no score on an empty history");
        await FocusCard();
        Expect(Rest().I("pairs")==observed&&Scene().I("window")==0,"self-reports cannot be their own evidence");
        await ChangeLearning("restart");
        Expect(Rest().I("cycles")==0&&Rest().I("pairs")==0&&state.I("turns")==6,"reset provenance without deleting history");
        await Talk("我想把海边灯塔的外墙画成深蓝色。");
        await Talk("你把我的意思听反了。");
        await FocusCard();
        var span=state.O("adaptation").O("longitudinal");
        Expect(span.I("total")==1&&span.I("days")==1&&!span.O("active").Any()&&Scene().I("window")==1,"one confirmed correction is not a long-term conclusion");
        var history=((StackPanel)View().Child).Children.OfType<Expander>().Single();
        history.IsExpanded=true;
        await Snapshot("38-periods-compact");
        Expect(Growth.ScrollableWidth<1&&history.ActualWidth>535,"four time periods fit compact mode");
        Width=1280;Height=860;
        UpdateLayout();
        Growth.ScrollToVerticalOffset(Growth.VerticalOffset+View().TranslatePoint(new Point(),Growth).Y-10);
        await Snapshot("39-long-view");
        await Navigate(0);
    }
}
