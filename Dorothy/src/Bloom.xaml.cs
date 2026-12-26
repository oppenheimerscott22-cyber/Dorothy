using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;

namespace Dorothy;

public partial class Bloom:UserControl
{
    private bool? resting;
    public Bloom(){
        InitializeComponent();
        IsVisibleChanged+=(_,_)=>Animate();
    }
    internal void Sleep(bool value){
        if(value==resting)return;
        resting=value;
        ClosedEyes.Visibility=value?Visibility.Visible:Visibility.Collapsed;
        OpenEyes.Visibility=value?Visibility.Collapsed:Visibility.Visible;
        Animate();
    }
    private void Animate(){
        if(!IsVisible || !SystemParameters.ClientAreaAnimation || !IsLoaded && resting==null){
            Float.BeginAnimation(TranslateTransform.YProperty,null);
            return;
        }
        bool asleep=resting??false;
        var animation=new DoubleAnimation(0,asleep?-2:-5,TimeSpan.FromSeconds(asleep?3.5:2.4)){
            EasingFunction=new SineEase{EasingMode=EasingMode.EaseInOut},AutoReverse=true,RepeatBehavior=RepeatBehavior.Forever
        };
        Float.BeginAnimation(TranslateTransform.YProperty,animation);
    }
}
