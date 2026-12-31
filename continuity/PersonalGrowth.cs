using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;

namespace Dorothy;

public partial class MainWindow
{
    private Task ChangeLearning(string action)=>Run(async()=>{
        var version=state.I("version");
        int owner=peer;
        string profile=current;
        bool confirmed=action=="restart";
        if(confirmed && verify==null &&
           MessageBox.Show(this,"从下一条新经历重新积累当前对象的个人适配？\n\n个人网络、情境反馈、睡醒巩固和当前目标将重新开始。旧对话、记忆星图、原有七层状态和其他对象都保留。此操作不能直接撤销，可先到「档案」备份。","重新积累 · "+ContactLabel.Text,
               MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        var offset=Growth.VerticalOffset;
        Render(await engine.Ask(new{op="growth",action,uid=profile,peer=owner,version,confirmed}));
        Growth.ScrollToVerticalOffset(offset);
    });

    private void PersonalPanel(JsonObject data,bool asleep){
        var panel=new StackPanel();
        var shell=Add(Insights,Card(panel,22));
        shell.Tag="individual-learning";
        AutomationProperties.SetName(shell,"个人适配");
        if(data.Count==0){
            Paragraph(panel,"请重新打开成长记录，读取当前对象的适配进度。");
            return;
        }
        bool paused=data.B("paused"),enabled=data.B("enabled");
        int pairs=data.I("pairs"),days=data.I("days"),used=data.I("applied");
        int[] samples=data.A("samples").Select(n=>n!.GetValue<int>()).ToArray();
        var net=data.O("network");
        var rest=data.O("consolidation");
        var active=data.N("strength")>0||net.B("active")||rest.B("active");
        bool ready=pairs>=data.I("minPairs")&&days>=data.I("minDays")&&samples.Min()>=data.I("minArm");
        string status=(!enabled?"仅共享基线":paused?"已暂停":asleep?"休眠中":active?"参与预测":ready?"保留原预测":"积累中");
        var header=Add(panel,new DockPanel{LastChildFill=true});
        var chip=new Border{CornerRadius=new CornerRadius(11),Background=ColorOf(paused?"#F6EEE3":"#E8F3EB"),
            Padding=new Thickness(12,5,12,5),VerticalAlignment=VerticalAlignment.Center};
        chip.Child=Txt(status,12,paused?"#88532D":"#26644F",true);
        DockPanel.SetDock(chip,Dock.Right);Add(header,chip);
        Add(header,Txt("个人适配   /   我和 "+ContactLabel.Text,18,"Ink",true)).VerticalAlignment=VerticalAlignment.Center;
        Paragraph(panel,!enabled?"这份档案没有启用个人预测校准。":paused?
            "已暂停当前对象的个人预测、情境反馈、巩固应用和目标尝试。之前的权重保留，暂停期间的经历不会补学。":
            "只在真实回应得到确认、下次相遇也被记录后学习。先预测精力和负荷的变化，再用实测结果校正，不按聊天长短打分。",8,"Dim",13);
        var body=Add(panel,new UniformGrid{Columns=3,Margin=new Thickness(-4,14,-4,0)});
        void Metric(string label,string value,string detail){
            var s=new StackPanel();
            Add(s,Txt(label,12,"Dim"));
            Add(s,Txt(value,21,"Accent",true)).Margin=new Thickness(0,4,0,3);
            Add(s,Txt(detail,12,"Dim"));
            Add(body,new Border{Background=ColorOf("#F1F6F2"),CornerRadius=new CornerRadius(10),
                Padding=new Thickness(14,12,12,12),Child=s,Margin=new Thickness(4,0,4,0)});
        }
        Metric("有效回访",pairs.ToString("N0")+" 对",$"跨 {days} 个记录日");
        Metric("两种回应的样本",$"{samples[0]:N0}   /   {samples[1]:N0}","倾听   /   给出思路");
        Metric("同一次抽样的改选",$"{data.I("flips")}   /   {data.I("compared")}",$"近期 {used} 次用了适配");
        string note;
        if(!ready&&!active){
            var lacks=new List<string>();
            if(pairs<data.I("minPairs"))lacks.Add($"还差 {data.I("minPairs")-pairs} 对有效回访");
            if(days<data.I("minDays"))lacks.Add($"还差 {data.I("minDays")-days} 个记录日");
            if(samples.Min()<data.I("minArm"))lacks.Add($"两种回应各需至少 {data.I("minArm")} 对");
            note=string.Join("，",lacks)+"。达到样本门槛后，还要验证预测误差是否降低。";
        }else if(!active)note="近期的预测改善还不够稳定，这组个人权重暂不介入。";
        else note=$"原个人层修正强度 {Pct(data.N("strength"))}，个人网络融合比例 {Pct(net.N("strength"))}，睡醒巩固融合比例 {Pct(rest.N("strength"))}。这些比例不是感情分数。";
        if(enabled&&!paused)Paragraph(panel,note,12,"Accent",13);
        var latest=data.O("last");
        if(latest.Count!=0){
            string Chance(string k)=>latest.N(k).ToString("P2").Replace(" ","");
            string flip=latest.B("flipped")?"这次换了选择。":"这次选择不变。";
            Paragraph(panel,$"最近一次采用 · #{latest.I("id")}　倾听概率：未适配 {Chance("baseline")}  →  个人预测 {Chance("beforeLag")}  →  联结与反馈 {Chance("p")}。{flip}",9,"Ink",13);
        }
        var detail=new StackPanel();
        var more=Add(panel,new Expander{Header="查看学习证据与误差",Content=detail,Margin=new Thickness(0,11,0,0),
                                        FontSize=13,Foreground=Ink("Accent")});
        AutomationProperties.SetName(more,"查看学习证据与误差");
        var path=data.A("trace");
        if(path.Count>0){
            var bars=Add(detail,new UniformGrid{Rows=1,Height=38,Margin=new Thickness(0,10,0,0)});
            foreach(double v in path.Select(n=>n!.GetValue<double>())){
                var track=Add(bars,new Grid{Background=ColorOf("#F1F6F2"),Margin=new Thickness(1,0,1,0),ToolTip=Pct(v)});
                Add(track,new Border{Height=Math.Max(1.0,38*v),Background=ColorOf("#5F9682"),
                                     VerticalAlignment=VerticalAlignment.Bottom,CornerRadius=new CornerRadius(3,3,0,0)});
            }
            Paragraph(detail,$"从左到右是按当前可用证据重建的最近 {path.Count} 次修正强度。",3,"Dim",12);
            AddExperienceLinks(detail,data.A("latest"),"最近一对回访");
        }
        var mse=data.A("mse");
        if(mse.Count==2){
            var prev=mse[0]!.GetValue<double>();
            var currentError=mse[1]!.GetValue<double>();
            Paragraph(detail,$"最近 {data.I("evaluated")} 对已知结果 · 均方误差越小越好。原预测 {prev:G4}，实际采用 {currentError:G4}。包括两者相同的轮次。",8,"Ink",13);
        }
        if(data.N("strength")>0){
            var parts=data.A("representation").Select(v=>Pct(v!.GetValue<double>())).ToArray();
            Paragraph(detail,$"当前依据：联合输入 {parts[0]}，仅身体和上下文 {parts[1]}，仅神经激活 {parts[2]}。遇到连续相反的结果，近期路径从新经历重学，长期路径保留。已重学 {data.I("breaks")} 次。",6,"Dim",13);
        }
        Paragraph(detail,$"仅这位对象：{data.I("seen")} 条可见对话，{data.I("clean")} 条符合筛选。缺少原生激活的旧记录可重用 {data.I("legacy")} 对。原个人层 {data.I("coefficients")} 个预测系数，新增网络 {net.I("parameters")} 个参数；联结统计量另计。",6,"Dim",13);
        Paragraph(detail,$"近期改选只对照最近最多 64 次可核实的自由回应。保持个人预测不变，去掉回访联结和明确反馈时有 {data.I("lagFlips")} 次会换选择。排除或更正经历会重建个人权重，不改写历史回应。",5,"Dim",13);
        if(data.I("floor")>0)Paragraph(detail,$"当前从记录 #{data.I("floor")} 之后重新积累。",5,"Dim",12);
        var actions=Add(panel,new WrapPanel{Margin=new Thickness(0,13,0,0)});
        var toggle=Add(actions,Btn(paused?"恢复个人适配":"暂停个人适配",async(_,_)=>await ChangeLearning(paused?"resume":"pause")));
        var restart=Add(actions,Btn("重新积累",async(_,_)=>await ChangeLearning("restart")));
        restart.Margin=new Thickness(9,0,0,0);
        toggle.IsEnabled=enabled&&!asleep;
        restart.IsEnabled=enabled&&!asleep&&data.I("seen")>0;
        toggle.ToolTip=asleep?"请先叫醒 Dorothy":"只影响当前对象，不暂停对话、身体或原有七层学习";
        restart.ToolTip="从后续新经历重新学习；不删除对话。可先备份。";
        AutomationProperties.SetAutomationId(toggle,"PersonalToggle");
        AutomationProperties.SetAutomationId(restart,"PersonalRestart");
    }

    private async Task VerifyPersonalGrowth(){
        if(verify==null)throw new InvalidOperationException();
        Width=1280;Height=860;
        int turns=state.I("turns"),version=state.I("version");
        await Navigate(2);
        JsonObject Read()=>state.O("adaptation");
        Border Panel()=>Insights.Children.OfType<Border>().Single(x=>x.Tag as string=="individual-learning");
        Button Control(string id)=>((StackPanel)Panel().Child).Children.OfType<WrapPanel>().Single().Children.OfType<Button>()
            .Single(x=>AutomationProperties.GetAutomationId(x)==id);
        Expect(Read().B("enabled")&&!Read().B("paused")&&Read().I("coefficients")==444,"personal heads live in growth view");
        Expect(Read().I("pairs")>0&&Read().N("norm")>0&&Read().N("strength")==0,"real confirmed cold weights but no early bias");
        await Snapshot("31-personal");
        Expect(Panel().ActualWidth>550,"personal panel fits regular width");
        await ChangeLearning("pause");
        Expect(Read().B("paused")&&state.I("turns")==turns&&state.I("version")==version,"pause is not an extra turn");
        await Navigate(0);
        Input.Text="河堤的迎春花昨天开放了。";await SendTurn();
        Expect(state.O("trend").O("audit").O("v2").B("off"),"paused experience marked no training");
        await Navigate(2);await ChangeLearning("resume");
        Expect(!Read().B("paused")&&Read().I("pairs")>0,"resume without destroying earlier weights");
        var details=((StackPanel)Panel().Child).Children.OfType<Expander>().Single();
        details.IsExpanded=true;
        Width=980;Height=650;
        await Snapshot("32-personal-compact");
        Expect(details.ActualWidth>535&&Growth.ScrollableWidth<1,"personal evidence fits compact window");
        Width=1280;Height=860;
        await Navigate(0);await Care("sleep");await Navigate(2);
        Expect(!Control("PersonalToggle").IsEnabled&&!Control("PersonalRestart").IsEnabled,"asleep locks adaptation controls");
        await Navigate(0);await Care("wake");await Navigate(2);
        await ChangeLearning("restart");
        Expect(Read().I("pairs")==0&&Read().N("norm")==0&&state.I("turns")==turns+1,
               "new learning origin preserves the journal");
        await Navigate(0);
    }
}
