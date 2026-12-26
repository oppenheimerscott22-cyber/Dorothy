using System.Text;
using System.IO;
using System.Text.Json.Nodes;
using System.Security.Cryptography;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Controls;
using System.Windows.Threading;
using System.Windows.Data;
using System.Globalization;

namespace Dorothy;

public partial class MainWindow
{
    private int cursor;
    private static string Digest(string s)=>Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(s))).ToLowerInvariant();

    private void ScrollEnd(){
        Dispatcher.InvokeAsync(()=>ChatScroll.ScrollToEnd(),DispatcherPriority.Loaded);
    }
    private TextBox CopyText(string value,double size,string color="Ink")=>new(){
        Text=value,IsReadOnly=true,TextWrapping=TextWrapping.Wrap,BorderThickness=new Thickness(0),Background=Brushes.Transparent,
        Padding=new Thickness(0),FontSize=size,Foreground=color.StartsWith('#')?ColorOf(color):Ink(color),IsTabStop=false,
        HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Disabled,
        CaretBrush=Brushes.Transparent,IsUndoEnabled=false
    };
    private TextBox Bubble(string text,bool mine,string suffix="",Panel? host=null){
        var row=Add(host??ChatItems,new Grid{Margin=new Thickness(0,4,0,9)});
        var side=mine?HorizontalAlignment.Right:HorizontalAlignment.Left;
        var group=Add(row,new StackPanel{HorizontalAlignment=side});
        if(!mine){
            bool assisted=suffix.Length>0&&!suffix.StartsWith("本地",StringComparison.Ordinal);
            var label=Add(group,Txt("Dorothy"+(suffix.Length>0?"   ·   "+(assisted?"协作表达 / ":"")+suffix:""),12,"Dim"));
            label.Margin=new Thickness(4,0,0,6);
        }
        var msg=CopyText(text,15,mine?"#FFFFFF":"Ink");
        var bubble=Add(group,new Border{
            Background=mine?ColorOf("#226D5D"):Brushes.White,
            CornerRadius=mine?new CornerRadius(16,5,16,16):new CornerRadius(5,16,16,16),
            HorizontalAlignment=side,Padding=new Thickness(16,12,16,12),Child=msg
        });
        bubble.SetBinding(MaxWidthProperty,new Binding("ActualWidth"){Source=row,Converter=SizeRatio.Instance});
        return msg;
    }
    private sealed class SizeRatio:IValueConverter
    {
        public static readonly SizeRatio Instance=new();
        public object Convert(object value,Type target,object p,CultureInfo c)=>value is double w?Math.Max(190,w*.84):450d;
        public object ConvertBack(object value,Type target,object p,CultureInfo c)=>throw new NotSupportedException();
    }
    private void EventLabel(string label,Panel host){
        var time=Add(host,Txt(label,12,"Dim"));
        time.HorizontalAlignment=HorizontalAlignment.Center;
        time.TextAlignment=TextAlignment.Center;
        time.Margin=new Thickness(0,8,0,12);
    }
    private void RefreshChat(){
        var rows=state.A("history").OfType<JsonObject>().Reverse().ToArray();
        Welcome.Visibility=rows.Length==0?Visibility.Visible:Visibility.Collapsed;
        int pos=0;
        if(rows.Length>=38){
            if(ChatItems.Children.Count==0||ChatItems.Children[0] is not Button){
                var old=Btn("到「经历」查看更早记录",async(_,_)=>await Navigate(1));
                old.HorizontalAlignment=HorizontalAlignment.Center;
                ChatItems.Children.Insert(0,old);
            }
            pos=1;
        }
        if(rows.Length>0)
            while(pos<ChatItems.Children.Count&&ChatItems.Children[pos] is StackPanel leading
                  &&leading.Tag is int id&&id<rows[0].I("id"))ChatItems.Children.RemoveAt(pos);
        string? stamp=null;
        foreach(var row in rows){
            bool showTime=row.S("kind")=="turn"&&stamp!=row.S("stamp");
            if(showTime)stamp=row.S("stamp");
            int id=row.I("id");
            string signature=$"{row.B("pinned")}:{row.B("excluded")}:{showTime}";
            if(pos<ChatItems.Children.Count && ChatItems.Children[pos] is StackPanel group
                &&Equals(group.Tag,id)&&group.Uid==signature){
                pos++;continue;
            }
            if(pos<ChatItems.Children.Count)ChatItems.Children.RemoveAt(pos);
            var item=new StackPanel{Tag=id,Uid=signature};
            ChatItems.Children.Insert(pos++,item);
            if(row.S("kind")!="turn"){
                EventLabel(row.S("stamp")+"   ·   "+row.S("reply"),item);
                continue;
            }
            if(showTime)EventLabel(stamp!,item);
            Bubble(row.S("text"),true,host:item);
            var tag=row.S("via")+(row.B("pinned")?"  /  已收藏":"")+(row.B("excluded")?"  /  不再回忆":"");
            Bubble(row.S("reply"),false,tag,item);
        }
        if(ChatItems.Children.Count>pos)ChatItems.Children.RemoveRange(pos,ChatItems.Children.Count-pos);
        ScrollEnd();
    }
    private void InputChanged(object sender,TextChangedEventArgs e){
        if(Input==null||Placeholder==null||Send==null)return;
        Placeholder.Visibility=Input.Text.Length>0?Visibility.Collapsed:Visibility.Visible;
        FirstLines.IsEnabled=Input.Text.Length==0;
        Send.IsEnabled=!busy&&!string.IsNullOrWhiteSpace(Input.Text);
        RefreshScope(state.O("body").B("asleep"));
    }
    private static string ScopeOf(string input){
        var s=input.TrimStart();
        if(s.Length<3 || s[0] is not ('/' or '／'))return "";
        return s[1..3] is "感受" or "关系"?s[1..3]:"";
    }
    private void HintResized(object sender,SizeChangedEventArgs e)=>RefreshScope(state.O("body").B("asleep"));
    private void RefreshScope(bool sleeping){
        if(Input==null || InputHint==null || AskMoment==null || AskBond==null)return;
        string which=ScopeOf(Input.Text);
        foreach(Button b in new[]{AskMoment,AskBond}){
            string name=(string)b.Tag;
            b.Content=which==name?name+" ×":"问"+name;
            b.Background=which==name?Ink("Soft"):Brushes.White;
            b.IsEnabled=!sleeping;
        }
        InputHint.Text=sleeping?"请先叫醒":which.Length!=0?"本轮本地 · 再点取消":
            InputHint.ActualWidth<195?"Enter 发送":"Enter 发送   ·   Shift + Enter 换行";
    }
    private void ScopeClick(object sender,RoutedEventArgs e){
        if(busy||!loaded||state.O("body").B("asleep"))return;
        string name=(string)((Button)sender).Tag;
        string raw=Input.Text, currentScope=ScopeOf(raw);
        int offset=currentScope==""?0:raw.Length-raw.TrimStart().Length;
        int n=currentScope==""?0:3;
        if(n>0 && raw.Length>offset+n && raw[offset+n]==' ')n++;
        string prefix=currentScope==name?"":"/"+name+" ";
        if(raw.Length-n+prefix.Length>Input.MaxLength){
            Alert("草稿快满了。请先为本地问法留出 4 个字符，原文没改。",true);
            return;
        }
        Input.Select(offset,n);
        Input.SelectedText=prefix;
        Input.CaretIndex=Input.Text.Length;
        Input.Focus();
    }
    private async void InputKey(object sender,KeyEventArgs e){
        if(e.Key==Key.Return&&Keyboard.Modifiers==ModifierKeys.None){
            e.Handled=true;
            if(!e.IsRepeat)await SendTurn();
        }
    }
    private void PromptClick(object sender,RoutedEventArgs e){
        if(busy||Input.Text.Length!=0)return;
        Input.Text=(string)((Button)sender).Tag;
        Input.Focus();Input.CaretIndex=Input.Text.Length;
    }
    private async void SendClick(object _,RoutedEventArgs e)=>await SendTurn();
    private sealed record DisplayReceipt(string Owner,int Peer,string Token,string Hash,string Text);
    private DisplayReceipt? uncertain;
    private async Task ResolveLastDisplay(){
        if(uncertain is not { } receipt)return;
        if(receipt.Owner!=current || receipt.Peer!=peer){
            uncertain=null;
            Alert("当前对象已变化。请到原档案核对最后一条经历，没有重新发送。",true);
            return;
        }
        var status=await engine.Ask(new{op="receipt_status",uid=current,peer,token=receipt.Token,digest=receipt.Hash});
        if(status["settled"]==null)throw new InvalidDataException("未收到回执核对结果。");
        if(status.B("settled")){
            ForgetText(Input);
            Alert("已核对：上一条已保存，没有重新发送。");
        }else{
            Input.Text=receipt.Text;Input.CaretIndex=Input.Text.Length;
            Alert("上一条未写入经历，已恢复草稿。外部语言服务可能已处理过它；尚未重发。",true);
        }
        uncertain=null;
    }
    private async Task SendTurn(){
        string text=Input.Text.Trim();
        if(text.Length==0||busy||!loaded)return;
        bool blocked=false;
        await Run(async()=>{
            Send.Content="回应中…";
            string? token=null;
            bool submitted=false;
            try{
                if(!state.O("body").B("asleep")){
                    Welcome.Visibility=Visibility.Collapsed;
                    Bubble(text,true);
                    progress.Foreground=Ink("Dim");
                    progress.Text=ScopeOf(text)!=""?"正在本地回顾相处记录…":
                        state.B("cloud")?"正在理解和组织表达…":"正在读取这次经历…";
                    progress.Margin=new Thickness(5,6,5,9);
                    Add(ChatItems,progress);
                    ScrollEnd();
                }
                var answer=await engine.Ask(new{op="begin",text});
                if(closing)return;
                if(answer["reference"] is JsonObject reference){
                    ForgetText(Input);
                    RefreshChat();
                    SetView(6);
                    await ShowReferences(reference);
                    return;
                }
                if(answer["draft"] is JsonObject draft){
                    token=draft.S("token");
                    string body=draft.S("reply");
                    if(token.Length==0||body.Length==0)throw new InvalidOperationException("显示数据不完整。");
                    ChatItems.Children.Remove(progress);
                    var displayed=Bubble(body,false,draft.S("via"));
                    ForgetText(Input);
                    ChatItems.UpdateLayout();
                    ChatScroll.ScrollToEnd();
                    // Acknowledge only after WPF has measured and rendered this text.
                    await Dispatcher.InvokeAsync(()=>{},DispatcherPriority.ContextIdle);
                    if(closing)return;
                    string actual=displayed.Text.Replace("\r\n","\n").Replace("\r","\n");
                    if(actual!=body || !displayed.IsLoaded || displayed.ActualHeight<=0)
                        throw new InvalidOperationException("消息尚未完整显示，已取消本次结算。");
                    string digest=Digest(actual);
                    uncertain=new DisplayReceipt(current,peer,token,digest,text);
                    answer=await engine.Ask(new{op="confirm",token,digest});
                    submitted=true;
                }
                if(closing)return;
                blocked=state.O("body").B("asleep")&&answer.O("state").O("body").B("asleep");
                if(!blocked&&!answer.B("retainDraft"))ForgetText(Input);
                Render(answer);
                uncertain=null;
            }catch{
                if(!closing){
                    if(uncertain!=null){
                        ForgetText(Input);
                        throw;
                    }
                    if(token!=null&&!submitted&&engine.Running){
                        try{await engine.Ask(new{op="cancel",token});}catch(Exception){}
                    }
                    if(!submitted)Input.Text=text;
                    RefreshChat();
                }
                throw;
            }
        });
        if(!closing&&loaded&&page==0){
            Input.Focus();
            if(blocked){
                Input.SelectAll();
                Alert("正在睡觉，原文未发送。点「叫醒」可保留草稿；直接输入「醒醒」会替换选中文字。");
            }else Input.CaretIndex=Input.Text.Length;
        }
    }
    private async void CareClick(object sender,RoutedEventArgs e)=>await Care((string)((Button)sender).Tag);
    private Task Care(string kind)=>Run(async()=>{
        var old=state.O("body").B("asleep");
        Render(await engine.Ask(new{op="care",kind}));
        if(old&&!state.O("body").B("asleep")){
            if(Input.Text.Trim() is "醒醒" or "起床" or "叫醒")ForgetText(Input);
            else Input.CaretIndex=Input.Text.Length;
        }
    });

    private void SearchChanged(object sender,TextChangedEventArgs e){
        if(SearchHint!=null)SearchHint.Visibility=Search.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
    }
    private async void SearchKey(object sender,KeyEventArgs e){
        if(e.Key==Key.Return){e.Handled=true;await Run(()=>LoadHistory(false));}
    }
    private async void FilterChanged(object sender,SelectionChangedEventArgs e){
        if(loaded&&page==1&&!busy)await Run(()=>LoadHistory(false));
    }
    private async void SearchClick(object sender,RoutedEventArgs e)=>await Run(()=>LoadHistory(false));
    private Button? moreButton;
    private string lastSearch="",lastFilter="";
    private async Task OpenExperience(int id){
        if(busy||page==1||id<=0)return;
        Filter.SelectedIndex=0;
        Search.Text="#"+id.ToString(CultureInfo.InvariantCulture);
        await Navigate(1);
    }
    private async Task LoadHistory(bool more){
        string filter=(string)((ComboBoxItem)Filter.SelectedItem).Tag;
        string query=Search.Text.Trim();
        if(query!=lastSearch || lastFilter!=filter)more=false;
        int number=0;
        bool jump=query.StartsWith('#')&&int.TryParse(query.AsSpan(1),NumberStyles.None,CultureInfo.InvariantCulture,out number)&&number>0;
        if(jump)more=false;
        var rows=await engine.Ask(new{op="history",query=jump?"":query,filter,before=jump?number+1L:more?cursor:0});
        lastSearch=query;lastFilter=filter;
        if(!more){
            cursor=0;Timeline.Children.Clear();TimelineScroll.ScrollToHome();
            var tip=Add(Timeline,Txt("「收藏原话」不改称呼。「不再回忆」排除原话和回复并移除描述，不撤销已结算的学习或身体变化。",13,"Dim"));
            tip.Margin=new Thickness(1,0,0,16);
        }
        if(moreButton!=null)Timeline.Children.Remove(moreButton);
        foreach(var row in rows.A("items").OfType<JsonObject>()){
            if(jump&&row.I("id")!=number)continue;
            cursor=row.I("id");
            bool chat=row.S("kind")=="turn";
            var block=new StackPanel();
            var header=Add(block,new DockPanel());
            if(chat){
                var actions=new StackPanel{Orientation=Orientation.Horizontal};
                var id=cursor;
                bool excluded=row.B("excluded");
                bool pinned=row.B("pinned");
                if(!excluded){
                    CaptionEditor(block,row,actions);
                    var pin=Add(actions,Btn(pinned?"取消收藏":"收藏原话",async(_,_)=>await EditMemory(id,pinned?"unpin":"pin")));
                    pin.Margin=new Thickness(0,0,8,0);
                }
                Add(actions,Btn(excluded?"恢复回忆":"不再回忆",async(_,_)=>await EditMemory(id,excluded?"include":"exclude")));
                DockPanel.SetDock(actions,Dock.Right);Add(header,actions);
            }
            Add(header,Txt($"#{cursor}   ·   "+row.S("stamp")+"   ·   "+(chat?row.S("via"):"照料")+(row.I("cycles")>0?"   ·   已复盘":""),13,"Dim"));
            if(chat){
                var q=Add(block,CopyText(row.S("text"),16));q.Margin=new Thickness(0,14,0,12);
                if(row.B("parked"))
                    Add(block,Txt("已改称呼，旧描述随原话暂存。恢复回忆可找回描述，不会改回旧称呼。",13,"Dim")).Margin=new Thickness(0,0,0,8);
                var response=CopyText(row.S("reply"),14,"Dim");
                Add(block,new Border{Padding=new Thickness(14,11,14,11),Background=ColorOf("#F2F6F1"),CornerRadius=new CornerRadius(10),Child=response});
            }else Add(block,Txt(row.S("reply"),14,"Accent")).Margin=new Thickness(0,9,0,0);
            var card=Add(Timeline,Card(block,19));
            if(row.B("pinned"))card.BorderBrush=ColorOf("#8FB9A3");
        }
        if(cursor==0)Add(Timeline,Card(Txt(query.Length==0?"还没有这类经历。":"没找到包含这些字的记录。",15,"Dim")));
        if(rows.B("more")&&!jump){
            moreButton=Add(Timeline,Btn("加载更早经历",async(_,_)=>await Run(()=>LoadHistory(true))));
            moreButton.HorizontalAlignment=HorizontalAlignment.Center;
        }
    }
    private Task EditMemory(int id,string kind)=>Run(async()=>{
        double offset=TimelineScroll.VerticalOffset;
        Render(await engine.Ask(new{op="edit",id,kind}));
        await ReloadTimeline(offset);
    });
    private async Task ReloadTimeline(double offset){
        int oldest=cursor;
        await LoadHistory(false);
        while(cursor>oldest && moreButton!=null && Timeline.Children.Contains(moreButton)){
            var prev=cursor;
            await LoadHistory(true);
            if(cursor==0||cursor>=prev)break;
        }
        TimelineScroll.UpdateLayout();TimelineScroll.ScrollToVerticalOffset(offset);
    }
}
