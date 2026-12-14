param([ValidateSet('log','report')][string]$Mode,[string]$Data,[string]$Preview)
$ErrorActionPreference='Stop'
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class ArkDisplayDpi { [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr v); }'
try{[void][ArkDisplayDpi]::SetThreadDpiAwarenessContext([IntPtr](-4))}catch{}
Add-Type -AssemblyName PresentationFramework,PresentationCore,WindowsBase
$dark='#20282B'; $paper='#F1F1ED'; $ink='#131819'; $yellow='#F6C928'
$live=$Mode -eq 'log'
function Label([string]$s,[double]$size,[string]$color,[bool]$bold=$false){
    $t=[Windows.Controls.TextBlock]::new(); $t.Text=$s; $t.FontSize=$size
    $t.Foreground=$color; if($bold){$t.FontWeight='Bold'}; $t.TextWrapping='Wrap'; return $t
}
function Button([string]$s,[string]$bg,[string]$fg){
    $b=[Windows.Controls.Button]::new();$b.Content=$s;$b.Background=$bg;$b.Foreground=$fg
    $b.BorderThickness='0';$b.Padding='16,7';$b.Margin='4,0';$b.Cursor='Hand';$b.FontWeight='SemiBold'
    $b.Template=[Windows.Markup.XamlReader]::Parse('<ControlTemplate xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" TargetType="Button"><Border x:Name="tile" Background="{TemplateBinding Background}" Padding="{TemplateBinding Padding}"><ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/></Border><ControlTemplate.Triggers><Trigger Property="IsMouseOver" Value="True"><Setter TargetName="tile" Property="Opacity" Value="0.82"/></Trigger><Trigger Property="IsKeyboardFocused" Value="True"><Setter TargetName="tile" Property="BorderBrush" Value="#B09228"/><Setter TargetName="tile" Property="BorderThickness" Value="1"/></Trigger></ControlTemplate.Triggers></ControlTemplate>')
    return $b
}
function Band($parent,$content,[string]$bg,[string]$pad,[string]$dock){
    $b=[Windows.Controls.Border]::new();$b.Child=$content;$b.Background=$bg;$b.Padding=$pad
    [Windows.Controls.DockPanel]::SetDock($b,$dock);[void]$parent.Children.Add($b)
}
$pipeReplay=$Preview -and $live -and $Data -eq 'stdin-replay'
$payload=if($Data -and !$pipeReplay){Get-Content -LiteralPath $Data -Raw -Encoding UTF8|ConvertFrom-Json}
$w=[Windows.Window]::new(); $w.Topmost=$false;$w.ShowActivated=$false;$w.ShowInTaskbar=$true;$w.WindowStartupLocation='CenterScreen'
$w.FontFamily='Microsoft YaHei UI'; $w.FontSize=14
$w.Title=if($live){$env:ARKNIGHTS_LOG_TITLE}else{$payload.title}
if(!$w.Title){$w.Title=if($live){'明日方舟自动化运行日志'}else{'明日方舟自动化结果'}}
$wa=[Windows.SystemParameters]::WorkArea
$w.Width=[Math]::Min($(if($live){590}else{850}),$wa.Width-16)
$rowCount=0;foreach($s in $payload.sections){$rowCount+=@($s[1]).Count}
$targetHeight=if($live){765}else{[Math]::Min(810,[Math]::Max(350,175+$rowCount*30+@($payload.sections).Count*30+$(if($payload.update_notice){48}else{0})))}
$w.Height=[Math]::Min($targetHeight,$wa.Height-24);$w.MinWidth=[Math]::Min(370,$w.Width)
$w.MinHeight=[Math]::Min(320,$w.Height)
$w.WindowStartupLocation='Manual';$w.ShowInTaskbar=$true
# Primary work area in WPF units. CenterScreen can select the unused monitor.
$w.Left=if($live){$wa.Left+12}else{$wa.Left+($wa.Width-$w.Width)/2}
$w.Top=if($live){$wa.Top+12}else{$wa.Top+($wa.Height-$w.Height)/2}
$w.Background=if($live){$dark}else{$paper}
$outer=[Windows.Controls.Grid]::new();$outer.Background=$w.Background;$w.Content=$outer
[Windows.Media.TextOptions]::SetTextFormattingMode($outer,'Display')
$rail=[Windows.Controls.Border]::new();$rail.Width=11;$rail.HorizontalAlignment='Left';$rail.Background='#D1D5D2'
[void]$outer.Children.Add($rail)
$cuts=[Windows.Controls.Canvas]::new();$rail.Child=$cuts
foreach($y in 62,83,104){$slash=[Windows.Shapes.Polygon]::new();$slash.Points='0,10 11,0 11,9 0,19';$slash.Fill=$dark;[Windows.Controls.Canvas]::SetTop($slash,$y);[void]$cuts.Children.Add($slash)}
$root=[Windows.Controls.DockPanel]::new();$root.Margin='11,0,0,0';[void]$outer.Children.Add($root)
$head=[Windows.Controls.DockPanel]::new()
# Use our real header as the title bar (native resizing + system keyboard/menu shortcuts).
$chrome=[Windows.Shell.WindowChrome]::new();$chrome.CaptionHeight=46;$chrome.GlassFrameThickness='0'
$chrome.CornerRadius='0';$chrome.ResizeBorderThickness='5';$chrome.UseAeroCaptionButtons=$false
[Windows.Shell.WindowChrome]::SetWindowChrome($w,$chrome)
$controls=[Windows.Controls.StackPanel]::new();$controls.Orientation='Horizontal';$controls.Margin='12,0,0,0'
[Windows.Controls.DockPanel]::SetDock($controls,'Right')
$mini=Button '−' $dark '#CFD8D8';$mini.Padding='6,3';$mini.ToolTip='最小化';$mini.Add_Click({$w.WindowState='Minimized'})
$cross=Button '×' $dark '#FFFFFF';$cross.Padding='6,3';$cross.ToolTip='关闭窗口';$cross.Add_Click({$w.Close()})
foreach($ctrl in $mini,$cross){$ctrl.FontSize=20;[Windows.Shell.WindowChrome]::SetIsHitTestVisibleInChrome($ctrl,$true);[void]$controls.Children.Add($ctrl)}
[void]$head.Children.Add($controls)
$date=Label $(if($payload.report_date){$payload.report_date}elseif($payload.generated_at){([string]$payload.generated_at).Split('T')[0]}else{Get-Date -Format 'yyyy.MM.dd'}) 18 '#E2E6E5'
[Windows.Controls.DockPanel]::SetDock($date,'Right');$date.VerticalAlignment='Center';[void]$head.Children.Add($date)
$name=if($live){'执行日志'}else{'执行结果'}
if($live){$lamp=Label '■  运行中' 13 $yellow $true;$lamp.Margin='0,0,18,0';$lamp.VerticalAlignment='Center'
    [Windows.Controls.DockPanel]::SetDock($lamp,'Right');[void]$head.Children.Add($lamp)}
$plate=[Windows.Controls.Grid]::new();$plate.HorizontalAlignment='Left'
if($live){
    $poly=[Windows.Shapes.Polygon]::new();$poly.Points='0,0 103,0 115,12 115,49 0,49';$poly.Fill='#E7EBE7'
    [void]$plate.Children.Add($poly);$color=$ink
}else{
    $icon=[Windows.Shapes.Path]::new();$icon.Data='M3,13 L3,40 L29,40 M10,7 L10,34 L36,34 L36,7 Z M16,15 L30,15 M16,21 L28,21'
    $icon.Stroke='White';$icon.StrokeThickness=2;$icon.HorizontalAlignment='Left';$icon.VerticalAlignment='Center'
    [void]$plate.Children.Add($icon);$color='White'
}
$caps=[Windows.Controls.StackPanel]::new();$caps.Margin=if($live){'9,1,10,1'}else{'49,0,0,0'}
[void]$caps.Children.Add((Label $name 23 $color $true));$english=if($live){'LIVE LOG'}else{'RUN REPORT'}
[void]$caps.Children.Add((Label $english 11 $(if($live){'#354144'}else{'#DEE4E2'}) $true))
[void]$plate.Children.Add($caps);[void]$head.Children.Add($plate);Band $root $head $dark '20,8' 'Top'
$bar=[Windows.Controls.DockPanel]::new();Band $root $bar $(if($live){'#273135'}else{'#E4E7E5'}) '12,9' 'Bottom'

if($live){
    $auto=[Windows.Controls.CheckBox]::new();$auto.Content='自动滚动';$auto.Foreground='#E4EBEA';$auto.IsChecked=$true
    $auto.VerticalAlignment='Center';[void]$bar.Children.Add($auto)
    $open=Button '完整日志  ›' '#394548' 'White';$open.HorizontalAlignment='Right'
    $open.Add_Click({if([IO.File]::Exists($env:ARKNIGHTS_LOG_FILE)){Start-Process -FilePath notepad.exe -ArgumentList ('"'+$env:ARKNIGHTS_LOG_FILE+'"')}})
    [void]$bar.Children.Add($open)
    $status=Label '当前阶段　运行中' 17 $yellow $true; Band $root $status '#263033' '18,9' 'Top'
    $list=[Windows.Controls.ListBox]::new();$list.Background=$dark;$list.Foreground='#E3EBEA';$list.BorderThickness='0'
    $list.Padding='8,4';$list.HorizontalContentAlignment='Stretch'
    [Windows.Controls.ScrollViewer]::SetHorizontalScrollBarVisibility($list,'Disabled')
    [Windows.Controls.VirtualizingPanel]::SetVirtualizationMode($list,'Recycling')
    $list.ItemTemplate=[Windows.Markup.XamlReader]::Parse(@'
<DataTemplate xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation">
 <Grid Margin="1,3"><Grid.ColumnDefinitions><ColumnDefinition Width="8"/><ColumnDefinition Width="92"/><ColumnDefinition/></Grid.ColumnDefinitions>
 <Border Width="3" HorizontalAlignment="Left" Background="{Binding Marker}"/>
 <TextBlock Grid.Column="1" Text="{Binding Stamp}" Foreground="#BECCCD" FontFamily="Consolas" FontSize="17" Margin="0,2,6,0"/>
 <TextBlock Grid.Column="2" Text="{Binding Body}" TextWrapping="Wrap" Foreground="{Binding Color}" FontSize="17"/>
 </Grid></DataTemplate>
'@)
    [void]$root.Children.Add($list)
    $list.Add_PreviewMouseWheel({if($_.Delta -gt 0){$auto.IsChecked=$false}})
    function AppendBatch($batch){
        if($batch.status){$status.Text='当前阶段　'+$batch.status}
        if($batch.lines.Count -and $list.Items.Count){
            $idx=$list.Items.Count-1;$last=$list.Items[$idx]
            $list.Items[$idx]=[pscustomobject]@{Stamp=$last.Stamp;Body=$last.Body;Color=$last.Color;Marker='Transparent'}
        }
        $i=0
        foreach($row in $batch.lines){
            $i++
            $color=if($row[1] -eq 'ERROR'){'#FFA58D'}elseif($row[1] -eq 'WARN'){'#F4CD43'}else{'#E3EBEA'}
            $marker=if($i -eq $batch.lines.Count){$yellow}else{'Transparent'}
            [void]$list.Items.Add([pscustomobject]@{Stamp=[string]$row[0];Body=[string]$row[2];Color=$color;Marker=$marker})
        }
        $limit=if($env:ARKNIGHTS_LOG_VIEWER_MAX_LINES){[Math]::Max(500,[int]$env:ARKNIGHTS_LOG_VIEWER_MAX_LINES)}else{3000}
        while($list.Items.Count -gt $limit){$list.Items.RemoveAt(0)}
        if($auto.IsChecked -and $list.Items.Count -and $batch.lines.Count){$list.ScrollIntoView($list.Items[$list.Items.Count-1])}
    }
    if($Preview -and !$pipeReplay){AppendBatch $payload}else{
        $reader=[IO.StreamReader]::new([Console]::OpenStandardInput(),[Text.Encoding]::UTF8)
        $script:line=$reader.ReadLineAsync()
        $timer=[Windows.Threading.DispatcherTimer]::new();$timer.Interval=[TimeSpan]::FromMilliseconds(300)
        $timer.Add_Tick({
            if($script:line.IsCompleted){
                $s=$script:line.GetAwaiter().GetResult()
                if($null -eq $s){$timer.Stop();if($pipeReplay){$frame.Continue=$false}else{$w.Close()};return}
                AppendBatch ($s|ConvertFrom-Json)
                $script:line=$reader.ReadLineAsync()
            }
        });$timer.Start()
    }
}else{
    $verdict=([string]$payload.title -replace '^明日方舟(?:自动化)?[：: ]*','').Trim()
    if($payload.headline){$verdict=$payload.headline}
    if(!$verdict){$verdict='运行结果'}
    $top=[Windows.Controls.WrapPanel]::new();[void]$top.Children.Add((Label $verdict 39 $ink $true))
    if($payload.badge){
        $badge=[Windows.Controls.Border]::new();$badge.Background='#FFDC53';$badge.BorderBrush='#93791C';$badge.BorderThickness='1';$badge.Padding='10,3';$badge.Margin='15,4,0,0'
        $badge.VerticalAlignment='Center';$badge.Child=Label $payload.badge 17 $ink $true;[void]$top.Children.Add($badge)
    }
    Band $root $top $paper '21,13,12,2' 'Top'
    if($payload.update_notice){
        $u=[Windows.Controls.DockPanel]::new();$u.LastChildFill=$true
        $release=[string]$payload.update_notice.url
        if($release -cmatch '^https://github\.com/EagleRanger/maa-arknights-ai-automation/releases/tag/v?\d+\.\d+\.\d+$'){
            $more=Button '更新说明  ↗' '#E1E7E5' $ink;$more.ToolTip='在浏览器中查看正式发布说明；不会安装更新'
            $more.Add_Click({[Diagnostics.Process]::Start([Diagnostics.ProcessStartInfo]@{FileName=$release;UseShellExecute=$true})|Out-Null})
            [Windows.Controls.DockPanel]::SetDock($more,'Right');[void]$u.Children.Add($more)
        }
        $info=Label ("Skill 有新版　"+$payload.update_notice.installed+"  →  "+$payload.update_notice.version) 16 '#253C3B' $true
        $info.VerticalAlignment='Center';$info.ToolTip='如需更新，请告诉你的 AI；不会自动下载或覆盖文件。'
        $updateLine=[Windows.Controls.WrapPanel]::new();$updateLine.VerticalAlignment='Center'
        [void]$updateLine.Children.Add($info)
        $hint=Label '想更新时，告诉你的 AI 即可' 13 '#4C6060';$hint.VerticalAlignment='Center';$hint.Margin='12,0,0,0'
        [void]$updateLine.Children.Add($hint);[void]$u.Children.Add($updateLine);Band $root $u '#E4EBE8' '21,6' 'Bottom'
    }
    $scroll=[Windows.Controls.ScrollViewer]::new();$scroll.Background=$paper;$scroll.VerticalScrollBarVisibility='Auto'
    $body=[Windows.Controls.StackPanel]::new();$body.Margin='21,0,20,8';$scroll.Content=$body
    foreach($section in $payload.sections){
        $group=[string]$section[0];$cap=[Windows.Controls.Border]::new()
        $cap.BorderBrush=$yellow;$cap.BorderThickness='6,0,0,0';$cap.Padding='9,0';$cap.Margin='0,10,0,4'
        $cap.Child=Label $group 21 $ink $true;[void]$body.Children.Add($cap)
        $rule=[Windows.Controls.Border]::new();$rule.Height=1;$rule.Background='#566063';[void]$body.Children.Add($rule)
        $pairs=$group -in @('日常清单','基建与收尾')
        $tiles=$null
        foreach($line in $section[1]){
            $b=[Windows.Controls.Border]::new();$b.BorderBrush='#CCD1D0';$b.BorderThickness='0,0,0,1'
            $b.Padding='8,4';if($group -eq '后续跟进'){$b.Background=if($line -match '仍在训练'){'#DFE9E9'}else{'#FCE6A3'}}
            $parts=([string]$line) -split '[：　]',2
            $half=$pairs -and $parts.Count -eq 2 -and $parts[1].Trim() -eq '已完成'
            if($parts.Count -eq 2 -and $parts[0].Length -le 12 -and $parts[1].Trim()){
                $g=[Windows.Controls.Grid]::new()
                $c=[Windows.Controls.ColumnDefinition]::new();$c.Width=[Windows.GridLength]::new($(if($half){128}else{154}));[void]$g.ColumnDefinitions.Add($c)
                [void]$g.ColumnDefinitions.Add([Windows.Controls.ColumnDefinition]::new())
                $key=Label $parts[0] 18 $ink $true;$val=Label ($parts[1].Trim()) 18 $ink
                if($parts[0] -eq '理智消耗'){$val.ToolTip='已核实消耗 / 当天上线时持有的理智（不是理智上限）'}
                [Windows.Controls.Grid]::SetColumn($val,1);[void]$g.Children.Add($key);[void]$g.Children.Add($val);$b.Child=$g
            }else{$b.Child=Label ([string]$line) 17 $ink}
            if($half){
                if(!$tiles -or $tiles.Children.Count -eq 2){$tiles=[Windows.Controls.Primitives.UniformGrid]::new();$tiles.Columns=2;[void]$body.Children.Add($tiles)}
                [void]$tiles.Children.Add($b)
            }else{$tiles=$null;[void]$body.Children.Add($b)}
        }
    }
    [void]$root.Children.Add($scroll)
    $close=Button '关闭' $dark 'White';$close.MinWidth=85;[Windows.Controls.DockPanel]::SetDock($close,'Right');$close.Add_Click({$w.Close()})
    [void]$bar.Children.Add($close)
    $detail=Button '查看详情' '#E4E7E5' $ink;$detail.HorizontalAlignment='Right';[Windows.Controls.DockPanel]::SetDock($detail,'Right');[void]$bar.Children.Add($detail)
    $foot=Label ([string]$payload.footer_status) 14 '#364044';$foot.VerticalAlignment='Center';[void]$bar.Children.Add($foot)
    $detailView=[Windows.Controls.StackPanel]::new();$detailView.Margin='21,12'
    foreach($section in $payload.detail_groups){
        $heading=Label ([string]$section[0]) 19 $ink $true;$heading.Margin='0,10,0,3'
        [void]$detailView.Children.Add($heading)
        foreach($line in $section[1]){
            $entry=Label ([string]$line) 16 $ink;$entry.Margin='6,2'
            [void]$detailView.Children.Add($entry)
        }
    }
    $original=[Windows.Controls.Expander]::new();$original.Header='原始回执（含历史关卡明细）'
    $original.Margin='0,16,0,8';$original.IsExpanded=!$payload.detail_groups
    $raw=Label ([string]$payload.details) 14 $ink;$raw.Margin='8,8';$original.Content=$raw
    [void]$detailView.Children.Add($original)
    $detail.Add_Click({if($scroll.Content -eq $body){$scroll.Content=$detailView;$detail.Content='返回清单'}else{$scroll.Content=$body;$detail.Content='查看详情'};$scroll.ScrollToTop()})
    $w.Add_KeyDown({if($_.Key -eq 'Escape'){$w.Close()}})
}
if($Preview){
    if($pipeReplay){
        $frame=[Windows.Threading.DispatcherFrame]::new();[Windows.Threading.Dispatcher]::PushFrame($frame)
        Write-Output ("replay rows="+$list.Items.Count+" status="+$status.Text)
    }
    # Render the actual widget tree without showing a window or taking focus.
    $size=[Windows.Size]::new($w.Width,$w.Height);$outer.Measure($size);$outer.Arrange([Windows.Rect]::new($size));$outer.UpdateLayout()
    $bitmap=[Windows.Media.Imaging.RenderTargetBitmap]::new([int]($size.Width*2),[int]($size.Height*2),192,192,[Windows.Media.PixelFormats]::Pbgra32)
    $outer.Background=$w.Background;$bitmap.Render($outer)
    $png=[Windows.Media.Imaging.PngBitmapEncoder]::new();$png.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
    $f=[IO.File]::Open($Preview,'Create');try{$png.Save($f)}finally{$f.Dispose()}
}else{
    # A normal modeless window: no modal activation or always-on-top behaviour.
    $w.Add_Closed({$w.Dispatcher.BeginInvokeShutdown([Windows.Threading.DispatcherPriority]::Background)})
    $w.Show();[Windows.Threading.Dispatcher]::Run()
}
