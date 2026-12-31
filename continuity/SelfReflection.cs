using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;

namespace Dorothy;

public partial class MainWindow
{
    // One bounded, source-linked projection of the current pair. No local UI
    // history, timer, hidden agent, or alternative write path.
    private void SelfPanel(JsonObject data, bool sleeping){
        var m=data.O("mirror");var net=data.O("network");var study=data.O("study");
        if(m.Count==0||net.Count==0||study.Count==0)return;
        var inner=new StackPanel();
        var shell=Add(Insights,Card(inner,22));
        shell.Tag="self-and-goals";
        AutomationProperties.SetName(shell,"自我与目标");
        bool enabled=data.B("enabled")&&!data.B("paused")&&!sleeping;
        var header=Add(inner,new DockPanel());
        string phase=sleeping?"休眠中":!enabled?"已暂停":m.I("open")>0?"等话题再出现":
            study.O("active").Count>0?"正在核对":m.I("total")>0?"有反馈":"积累经历中";
        var tag=new Border{Child=Txt(phase,12,"#22644F",true),Padding=new Thickness(12,5,12,5),
            Background=ColorOf("#E6F2E9"),CornerRadius=new CornerRadius(14)};
        DockPanel.SetDock(tag,Dock.Right);Add(header,tag);
        Add(header,Txt("自我与目标",19,"Ink",true)).VerticalAlignment=VerticalAlignment.Center;
        Paragraph(inner,enabled?"只看我和 "+ContactLabel.Text+" 的相处。可以直接问我「你怎么看自己？」或「你现在有什么目标？」。":
            "这里只展示已有证据。"+(sleeping?"叫醒后才能继续。":"适配暂停时，不学习新反馈，也不尝试目标。"),5,"Dim",13);

        var cells=Add(inner,new UniformGrid{Columns=2,Margin=new Thickness(-5,12,-5,1)});
        StackPanel Cell(string title,string fill,string color){
            var content=new StackPanel();
            Add(content,Txt(title,13,color,true));
            Add(cells,new Border{CornerRadius=new CornerRadius(12),Background=ColorOf(fill),
                Margin=new Thickness(5,0,5,0),Padding=new Thickness(16,14,16,13),Child=content});
            return content;
        }
        var a=Cell("明确反馈","#EFF6F0","#276049");
        var b=Cell("对话目标","#FBF4E9","#895A35");
        int n=m.I("total"),ok=m.I("totalMatched"),open=m.I("open");
        string learned=m.N("shift")>0?"倾听得到更多确认":m.N("shift")<0?"给出思路得到更多确认":
            n>0?"还没有稳定倾向":"暂不下结论";
        Add(a,Txt(learned,17,"Ink",true)).Margin=new Thickness(0,7,0,0);
        if(n==0){
            Paragraph(a,"只有紧接着实际回应的明确确认或纠偏，才算一次反馈。沉默不算否定。",6,"Dim",13);
        }else{
            Paragraph(a,$"最近 {n} 次中，{ok} 次确认、{n-ok} 次纠偏。其中 {m.I("n")} 次可用于比较两种回应。",6,"Ink",13);
            AddExperienceLinks(a,m.A("latest"),"最近");
        }
        var past=m.A("past").OfType<JsonObject>().FirstOrDefault();
        var currentGoal=m.A("goals").OfType<JsonObject>().FirstOrDefault()??past;
        if(currentGoal==null){
            Add(b,Txt("还没有待核对的事",17,"Ink",true)).Margin=new Thickness(0,7,0,0);
            Paragraph(b,"发现自己理解有偏差时，我会留下线索。重提相关话题才有机会核对。",6,"Dim",13);
        }else{
            var (heading,explain)=currentGoal.S("state") switch {
                "open"=>("核对上次的理解","你再提起相关内容时，我会试着弄清上次偏在哪里。"),
                "tried"=>("已尝试核对","还没有收到明确的反馈。我不把沉默当成答案，也不会反复追问。"),
                "confirmed"=>("核对已有结果","这次得到了你的确认。这个目标到这里结束。"),
                "revised"=>("原理解被修正","这次仍有偏差，旧的核对办法不再沿用。"),
                "elapsed"=>("已自然搁置","超过两周没有合适的机会，没有判定成功或失败。"),
                "rest"=>("先暂停核对","连续核对也没能弄清，我先不继续追问。"),
                "deferred"=>("已按你的意思放下","不再跟进这件事。没有把暂停当成对我回应的评价。"),
                _=>("暂时没有结论","核对之后没有明确结果，保留这段经历，不重复追问。")
            };
            Add(b,Txt(heading,17,"Ink",true)).Margin=new Thickness(0,7,0,0);
            Paragraph(b,explain,6,"Ink",13);
            AddExperienceLinks(b,currentGoal.A("evidence"),"依据");
        }
        var active=study.O("active");var last=study.O("latest");
        if(active.Count>0){
            string side=active.N("offset")>0?"高":"低";
            Paragraph(inner,$"自我核验   /   我的{active.S("axis")}变化常比预想的{side}，这个差异还会持续吗？　{active.I("observed")} / {active.I("required")}",12,"Accent",14);
            var track=Add(inner,new UniformGrid{Rows=1,Margin=new Thickness(-2,6,-2,0)});
            for(int j=0;j<active.I("required");j++)
                Add(track,new Border{Background=ColorOf(j<active.I("observed")?"#41856F":"#E4EDE6"),
                    Height=5,Margin=new Thickness(2,0,2,0),CornerRadius=new CornerRadius(3)});
        }else if(last.Count>0){
            Paragraph(inner,$"自我核验   /   最近一次对{last.S("axis")}预期的检查："+(last.B("supported")?
                "后续记录支持当时的判断。":"后续记录没有支持当时的判断。"),11,"Accent",13);
        }
        var details=new StackPanel();
        var more=Add(inner,new Expander{Header="查看判断依据与个人网络",Content=details,
            Margin=new Thickness(0,13,0,0),FontSize=13,Foreground=Ink("Accent")});
        AutomationProperties.SetAutomationId(more,"SelfEvidence");
        AutomationProperties.SetName(more,"查看判断依据与个人网络");
        void Subhead(string text)=>Add(details,Txt(text,14,"Ink",true)).Margin=new Thickness(0,14,0,0);
        Subhead("哪些回应得到了明确反馈");
        string Ratio(int k)=>m.A("matched")[k]!.GetValue<int>()+" / "+m.A("counts")[k]!.GetValue<int>();
        Paragraph(details,$"确认次数 / 有效反馈　倾听 {Ratio(0)}　给出思路 {Ratio(1)}　跨 {m.I("days")} 天。",5,"Ink",13);
        Paragraph(details,"这里的总体倾向只采纳桌面明确反馈。最近最多 96 条中，每日最多 4 条可区分回应进入比较，取最近 24 条。至少 12 条、跨 3 天，前后两段方向一致且后段预测更准，才小幅调整。共同措辞和目标核对不记给某种方式。",4,"Dim",13);
        Paragraph(details,$"最近 {m.I("compared")} 次可核对的选择中，明确反馈影响了 {m.I("applied")} 次概率，其中 {m.I("flips")} 次改变了实际选择。",4,"Accent",13);
        if(open>0||past!=null){
            Subhead($"待核对 {open} 项　·　已尝试 {m.I("checked")} 项　·　得到确认 {m.I("completed")} 项");
            foreach(var item in m.A("goals").OfType<JsonObject>().Skip(1))
                AddExperienceLinks(details,item.A("evidence"),"待核对");
            foreach(var item in m.A("past").OfType<JsonObject>().Take(3)){
                string label=item.S("state") switch{
                    "confirmed"=>"得到确认","tried"=>"等待反馈","revised"=>"已修正",
                    "unresolved"=>"未确认","rest"=>"暂停核对","deferred"=>"主动放下",_=>"已搁置"};
                AddExperienceLinks(details,item.A("evidence"),label);
            }
            Paragraph(details,"证据按发生顺序排列。打开原经历可以排除或更正；没有原始依据的目标会随之撤回。",4,"Dim",13);
        }
        Subhead("检验我自己的预期");
        Paragraph(details,$"从跨日的 {study.I("required")} 对变化中找出反复出现的偏差，再用之后的 4 对检验，既不改写身体也不推断你的情绪。已完成 {study.I("finished")} 次，{study.I("supported")} 次得到支持。",5,"Dim",13);
        if(active.Count>0)AddExperienceLinks(details,active.A("sources"),"观察起止");
        if(last.Count>0){
            Paragraph(details,$"最近一次  ·  {last.S("axis")}偏差 {Sign(last.N("offset"))}，4 次中 {last.I("wins")} 次更接近实测。原误差 {last.N("baselineMse"):G4}，假设误差 {last.N("trialMse"):G4}。",4,"Ink",13);
            AddExperienceLinks(details,last.A("tested"),"后续实测");
        }
        Subhead($"个人网络   /   {net.I("parameters"):N0} 个可训练参数");
        string trial=net.B("active")?$"当前融合 {Pct(net.N("strength"))}":"暂只对照，不改变预判";
        Paragraph(details,$"已学习 {net.I("pairs")} 对。{trial}。最近 {m.I("compared")} 次选择中，{m.I("networkUses")} 次采用，{m.I("forecastChanges")} 次改变预测。",5,"Ink",13);
        Paragraph(details,$"最近 {net.I("window")} / {net.I("minPairs")} 对，跨 {net.I("windowDays")} / {net.I("minDays")} 天。两种回应各需至少 {net.I("minArm")} 对，还要持续优于原预测和原个人层。",5,"Dim",13);
        if(net.I("window")>0){
            Paragraph(details,$"按时间重放的均方误差，越小越好。未修正 {net.N("baselineMse"):G4}，原个人层 {net.N("referenceMse"):G4}，新网络 {net.N("candidateMse"):G4}。这不代表聊天质量。",4,"Dim",13);
        }
        if(data.I("outOfOrder")>0)Paragraph(details,$"排队或缺少可靠接收时间的 {data.I("outOfOrder")} 对私信未用于个人网络。",5,"Dim",13);
    }

    private async Task VerifySelfReflection(){
        if(verify==null)throw new InvalidOperationException();
        Width=1260;Height=850;
        await Run(async()=>Render(await engine.Ask(new{op="create",name="日常示例"})));
        JsonObject Self()=>state.O("adaptation").O("mirror");
        Border CardView()=>Insights.Children.OfType<Border>().Single(x=>x.Tag as string=="self-and-goals");
        async Task Talk(string text){await Navigate(0);Input.Text=text;await SendTurn();}
        await Navigate(2);
        Expect(Self().I("open")==0&&Self().I("total")==0&&!state.B("cloud"),"no invented goals or personal feedback");
        Expect(state.O("adaptation").O("network").I("parameters")==1826,"nonlinear personal network is connected");
        await Talk("我想把海边灯塔的外墙画成深蓝色。");
        await Talk("你刚才理解错了，我是说灯塔的画法。");
        await Navigate(2);
        Expect(Self().I("open")==1&&Self().I("total")==1,"confirmed correction opens one scoped goal");
        await Snapshot("33-self-open");
        await Talk("你现在的目标是什么？");
        Expect(state.A("history")[0]!.S("reply").Contains("核对"),"goal question uses local evidence");
        await Talk("我在院子里发现了一朵紫色的花。");
        await Navigate(2);
        Expect(Self().I("open")==1&&Self().I("checked")==0,"other topic does not spend goal");
        await Talk("傍晚我又拿出了那幅海边灯塔的底稿。");
        await Navigate(2);
        Expect(Self().I("checked")==1&&Self().I("open")==0,"topic returns and goal changes local wording once");
        await Talk("你这次理解对了。");
        await Navigate(2);
        Expect(Self().I("completed")==1&&Self().I("total")==2,"only returned confirmation closes goal");
        await Snapshot("34-self");
        var more=((StackPanel)CardView().Child).Children.OfType<Expander>().Single();
        more.IsExpanded=true;
        Width=980;Height=650;Growth.ScrollToVerticalOffset(160);
        await Snapshot("35-self-compact");
        Expect(Growth.ScrollableWidth<1&&more.ActualWidth>535,"self evidence fits compact window");
        int owner=peer;
        await OpenExperience(2);
        Expect(cursor==2&&page==1,"goal provenance opens the actual feedback");
        await Run(async()=>Render(await engine.Ask(new{op="edit",uid=current,peer=owner,id=2,kind="exclude"})));
        await Navigate(2);
        Expect(Self().I("open")==0&&Self().I("total")==0&&Self().I("completed")==0,"retraction removes trial and its confirmation");
        await Run(async()=>Render(await engine.Ask(new{op="edit",uid=current,peer=owner,id=2,kind="include"})));
        Expect(Self().I("completed")==1,"reinclusion replays the same chain");
        await ChangeLearning("restart");
        Expect(Self().I("total")==0&&Self().I("open")==0&&state.I("turns")==6,"fresh origin retains history without inherited goals");
    }
}
