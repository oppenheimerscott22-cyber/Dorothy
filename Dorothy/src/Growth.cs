using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Shapes;

namespace Dorothy;

public partial class MainWindow
{
    static string Pct(double v)=>v.ToString("P0").Replace(" ","");
    static string Sign(double v)=>v.ToString("+0.0000;-0.0000;0.0000");
    private void Paragraph(Panel host,string text,int top=8,string color="Dim",int size=14){
        var t=Add(host,Txt(text,size,color));t.LineHeight=24;t.Margin=new Thickness(0,top,0,0);
    }
    private Border Stat(string title,string value,string about){
        var p=new StackPanel();
        Add(p,Txt(title,13,"Dim"));
        var v=Add(p,Txt(value,28,"Accent",true));
        v.Margin=new Thickness(0,5,0,3);
        Add(p,Txt(about,12,"Dim"));
        return Card(p,17);
    }
    private Task SetRhythm(bool enabled)=>Run(async()=>{
        var offset=Growth.VerticalOffset;
        Render(await engine.Ask(new{op="rhythm",uid=current,peer,enabled}));
        Growth.ScrollToVerticalOffset(offset);
    });
    private void RhythmPanel(JsonObject formSummary,bool sleeping){
        bool enabled=state.B("rhythm");
        var stack=new StackPanel();
        var title=Add(stack,new DockPanel());
        var toggle=Btn(enabled?"关闭调整":"开启试用",async(_,_)=>await SetRhythm(!enabled));
        toggle.IsEnabled=!sleeping;
        toggle.ToolTip=sleeping?"请先叫醒 Dorothy":"只改变这个对象的本地问句节奏";
        DockPanel.SetDock(toggle,Dock.Right);Add(title,toggle);
        var text=Add(title,Txt("问句节奏   /   "+(enabled?"试用中":"未启用"),17,"Ink",true));
        text.VerticalAlignment=VerticalAlignment.Center;
        Paragraph(stack,"同一种回应可以用问句，也可以不追问。开启后，Dorothy 只在本地参考和当前对象的相处记录，不改变这一轮先倾听还是给出思路的决定。");
        int available=formSummary.I("eligible"),used=formSummary.I("reads"),changed=formSummary.I("changes");
        Paragraph(stack,$"最近最多 64 轮：{available} 次有两种句式，{used} 次参考了经历，其中 {changed} 次改变了原句式。",8,"Accent");
        var last=formSummary.O("last");
        if(last.Count>0){
            string shape=last.B("asked")?"问句":"非问句";
            Paragraph(stack,$"上次有 {last.I("count")} 条可用的回访记录，其中 {last.I("held")} 条用于后段核对。最后用了{shape}。",5,"Dim",13);
        }
        Paragraph(stack,"至少要有 18 条同一回应方式的可用记录，还要通过后段核对。每次采用后暂停两次；共同作息也可能造成误判。关闭后保留对话，不再用这些规律调整；恢复副本默认关闭。",7,"Dim",13);
        var card=Add(Insights,Card(stack,22));card.Tag="rhythm";
    }
    private void Visualize(){
        Insights.Children.Clear();
        Growth.ScrollToTop();
        var b=state.O("body");
        var t=state.O("trend");
        var last=t.O("audit");
        int turns=last.Count==0?0:state.I("contactTurns");
        var grid=Add(Insights,new UniformGrid{Columns=4,Margin=new Thickness(-6,0,-6,0)});
        foreach(var tile in new[]{Stat("相处",state.I("turns").ToString("N0"),"本个体收到的全部回执"),
                                   Stat("学习",state.I("updates").ToString("N0"),"观测到下次变化"),
                                   Stat("巩固",state.I("blocks").ToString("N0"),"每 8 次同类观测一组"),
                                   Stat("复盘",b.I("reviewed").ToString("N0"),"上次醒来时已结算轮数")}){
            tile.Margin=new Thickness(6,0,6,14);
            Add(grid,tile);
        }
        var habit=new StackPanel();
        Add(habit,Txt("我和 "+ContactLabel.Text+" 相处时会怎样回应？",18,"Ink",true));
        var seq=t.A("recent").Select(x=>x!.GetValue<double>()).ToArray();
        if(seq.Length==0){
            Paragraph(habit,turns==0?"本对象暂无可回顾的共同经历。这不代表整份档案没有学习记录。":
                "近来的对话还没有可核对的自由选择。指令、技能、两种方式共用措辞或缺少备选时，不统计为自主选择。");
        }else{
            double p=seq.Average();
            var labels=Add(habit,new DockPanel{Margin=new Thickness(0,16,0,9)});
            var right=Txt("给出思路  "+Pct(1-p),14,"#995D38",true);
            DockPanel.SetDock(right,Dock.Right);Add(labels,right);
            Add(labels,Txt("倾听  "+Pct(p),14,"Accent",true));
            var track=Add(habit,new Grid{Height=10});
            track.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(p,GridUnitType.Star)});
            track.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1-p,GridUnitType.Star)});
            Add(track,new Border{Background=ColorOf("#428B75"),CornerRadius=new CornerRadius(6,0,0,6)});
            Grid.SetColumn(Add(track,new Border{Background=ColorOf("#E4A87D"),CornerRadius=new CornerRadius(0,6,6,0)}),1);
            Paragraph(habit,$"最近 {seq.Length} 次可区分的自由选择的平均概率。它不衡量感情深浅。",12);
            if(seq.Length>=3){
                var graph=Add(habit,new UniformGrid{Rows=1,Height=48,Margin=new Thickness(0,10,0,4)});
                foreach(double x in seq){
                    var strip=Add(graph,new Grid{Margin=new Thickness(1,0,1,0),Background=ColorOf("#EFF3ED"),ToolTip="倾听概率 "+Pct(x)});
                    Add(strip,new Border{VerticalAlignment=VerticalAlignment.Bottom,Background=ColorOf("#86BFA9"),Height=48*x,CornerRadius=new CornerRadius(3,3,0,0)});
                }
                Paragraph(habit,"从左到右是倾听概率随时间的变化。",0,"Dim",12);
            }
            Paragraph(habit,$"如果暂时不读已巩固的记忆，在同一次抽样下，最近 {t.I("possible")} 次中有 {t.I("changes")} 次会换一个选择。这里只比较当前读数，不重演整段人生。",9,"Ink");
            var free=t.O("free");
            if(free.Count>0){
                string Chance(string k)=>free.N(k).ToString("P2").Replace(" ","");
                var actual=free.I("chosen")==0?"先倾听":"给出思路";
                Paragraph(habit,$"最近一次自由回应：{actual}。当时倾听的概率是 {Chance("full_p0")}。",14,"Accent");
                Paragraph(habit,$"只关长期联结：{Chance("nearP0")}　 不读慢记忆：{Chance("erased_p0")}　 不读人际联结：{Chance("noPeerP0")}",4,"Dim",13);
                if(t.I("motifReads")>0){
                    Paragraph(habit,$"同一窗口内，相似话语在 {t.I("motifReads")} 次预测中被采用。在区分人物之前，这项修正改变了 {t.I("motifChanges")} 次选择。",9,"Ink",13);
                    if(free.O("motif").A("weights").Any(n=>n!.GetValue<double>()>0))
                        Paragraph(habit,$"最近一次不读话语和人物线索时，倾听概率为 {Chance("noMotifP0")}。这个对照不改变已发生的经历。",4,"Dim",13);
                }
                if(t.I("bindingSeen")>0){
                    Paragraph(habit,$"有 {t.I("bindingSeen")} 次识别到双人经历和本人的后续打算。区分「发生在谁身上」为 {t.I("bindingReads")} 次预测提供了额外线索，其中 {t.I("bindingChanges")} 次改变了选择。",9,"Ink",13);
                    var pairing=free.O("binding");
                    if(pairing.B("bound")&&pairing.A("weights").Any(n=>n!.GetValue<double>()>0))
                        Paragraph(habit,$"最近一次只去掉这项区分，倾听概率为 {Chance("noBindingP0")}。参考了 {pairing.I("count")} 条相关记录，不为故事里的人打分。",4,"Dim",13);
                    else if(t.I("bindingReads")==0)
                        Paragraph(habit,"名字被提到不等于已有决定。这项识别也会出错。后续经历够多，且比只看字词更准，才参考这条线索。",4,"Dim",13);
                }
            }
        }
        if(turns>0){
            var no=t.I("constrained")+t.I("same")+t.I("single");
            Paragraph(habit,$"最近 {no+t.I("possible")} 轮：{t.I("possible")} 轮有不同措辞可选。另有指定或技能 {t.I("constrained")} 轮、同文或共用句式 {t.I("same")} 轮、未核实 {t.I("single")} 轮，只保留经历，不作自主动作依据。",10,"Dim",13);
        }
        Add(Insights,Card(habit,22));
        var flow=new StackPanel();
        var header=Add(flow,new DockPanel());
        var sub=Txt(turns==0?"还没有可回顾的经历":$"最近可回顾的一轮   ·   {last.S("via")}",13,"Dim");
        DockPanel.SetDock(sub,Dock.Right);
        Add(header,sub);Add(header,Txt("七层怎样一起工作",18,"Ink",true));
        double Sensor(int i)=>last.A("sensors").ElementAtOrDefault(i)?.GetValue<double>()??0;
        var expected=last.A("expected").Select(q=>q!.GetValue<double>()).ToArray();
        var after=last.A("post").Select(q=>q!.GetValue<double>()).ToArray();
        var active=string.Join("、",last.A("active").Select(q=>(q!.GetValue<int>()+1).ToString()));
        var n=t.A("counts");
        var options=last.S("creditKind") switch {
            "fixed"=>"按明确请求或技能要求处理。",
            "same"=>"两种回应同文或共用一套措辞，不据此推断行为偏好。",
            "single"=>"只收到一份措辞，不推断存在备选。",
            "pair"=>last.B("verifiedPair")?"语言协作的两版分别有倾听和具体步骤的线索，本机只显示选中的一种。":"语言协作提供两版不同文字，但未证实是不同的回应方式，不计作自主选择。",
            "local"=>"同一状态下，两种本地措辞可以区分。",
            _=>"这条记录没有可核对的措辞对照。"
        };
        var descriptions=new(string,string)[]{
            ("身体调节",turns==0?"睡眠、精力、饱腹感与社交消耗在本机计算。":$"发言前精力 {Pct(Sensor(1))}、负荷 {Pct(Sensor(3))}；收到回执后分别为 {Pct(after[0])}、{Pct(after[1])}。"),
            ("理解与共情",turns==0?"有了共同经历，才会从原话中寻找线索；不猜测对方的内心。":$"最近一次文字重合度 {Pct(Sensor(4))}，检索到 {last.A("sources").Count} 条相关经历。文字相似不代表理解了对方的感受。"),
            ("本地反应",turns==0?"模型等待实际输入。没有预先指定哪位专家该负责哪类情绪。":$"调用专家 {active}。预测到下次相遇的精力变化 {Sign(expected[0])}、负荷变化 {Sign(expected[1])}。这是预测，不是情绪标签。"),
            ("注意与约束",turns==0?"按当时可用的精力调整篇幅。明确请求优先，睡眠时暂停回应。":$"当时的表达预算为 {(int)(Sensor(5)*2+1)} 档（共 3 档）。"+options),
            ("行为学习",turns==0?"没有实际送达的回应，就没有对应的动作经验。":$"最近的可区分选择中，倾听 {n[0]} 次，给出思路 {n[1]} 次。只从实际显示的动作及其身体后果学习。"),
            ("长期交互",$"保留 {state.I("pins")} 条收藏。最近 {t.I("possible")} 次自由选择里，不读人际联结会有 {t.I("peerChanges")} 次选得不同。"),
            ("自我与睡眠",$"已醒来 {b.I("nights")} 次。只回看已发生的事，不用睡眠制造新的训练标签。")
        };
        int j=0;
        foreach(var (k,desc) in descriptions){
            var row=Add(flow,new Grid{Margin=new Thickness(0,16,0,1)});
            row.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(142)});
            row.ColumnDefinitions.Add(new ColumnDefinition());
            var key=Add(row,Txt($"{++j:00}    "+k,14,"Accent",true));key.VerticalAlignment=VerticalAlignment.Top;
            key.Margin=new Thickness(0,2,0,0);
            var d=Add(row,Txt(desc,14,"Dim"));d.LineHeight=23;Grid.SetColumn(d,1);
        }
        Add(Insights,Card(flow,22));
        RhythmPanel(t.O("forms"),b.B("asleep"));
        var model=new StackPanel();
        Add(model,Txt("本地数值模型   /   "+state.I("seed"),16,"Ink",true));
        Paragraph(model,$"{state.I("parameters"):N0} 个共享参数。每次主路由激活 1 或 2 位专家。短期反应、慢记忆和动作证据由每个个体独立积累。");
        if(state.I("refinement")>0)
            Paragraph(model,"其中 3,100 个参数用于校准下一次精力和负荷变化。它们没有情绪标签，也不指定喜欢谁。",6,"Dim",13);
        Paragraph(model,state.B("personal")?"个人校准已参与预测。只有下一次确实测到变化后，才会更新这个个体的校准参数。":"个人校准只在后台记录预测误差，暂不改变正式输出。慢记忆与行为联结仍在学习。");
        if(turns>0){
            var w=last.A("mixture").Select(x=>x!.GetValue<double>() switch { >0 and <.0001=>"<0.01%", var v=>v.ToString("P2").Replace(" ","") }).ToArray();
            Paragraph(model,$"校准前的预测权重：七层预测 {w[0]}   ·   近期 {w[1]}   ·   巩固 {w[2]}   ·   线性估计 {w[3]}   ·   无变化 {w[4]}。长期经验另有一条影响回应选择的路径。");
        }
        Paragraph(model,"这些是模拟状态与统计变化，并不证明拥有主观情感、独立价值观或人类意识。",8,"Dim",13);
        Add(Insights,Card(model));
    }
}
