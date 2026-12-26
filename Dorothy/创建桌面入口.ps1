# Already built; no installation, network or elevation.
[CmdletBinding()]
param()
$ErrorActionPreference = "Stop"
$root = (Get-Item -LiteralPath $PSScriptRoot).FullName
$exe = Join-Path $root 'release\Dorothy.exe'
foreach($part in 'release\Dorothy.exe','release\Dorothy.dll','engine\ipc.py','engine\residual.npz','model\V4F\full.npz','model\SHA256SUMS'){
    if(-not (Test-Path -LiteralPath (Join-Path $root $part) -PathType Leaf)){
        throw "Missing application file: $part. Extract the entire archive first."
    }
}
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
if([string]::IsNullOrWhiteSpace($desktop) -or -not (Test-Path -LiteralPath $desktop -PathType Container)){throw 'Desktop not found'}
$link = Join-Path $desktop 'Dorothy.lnk'
$shell = New-Object -ComObject WScript.Shell
if(Test-Path -LiteralPath $link){
    $old=Get-Item -LiteralPath $link -Force
    if($old.PSIsContainer -or ($old.Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Unexpected desktop item.'}
    $prior=$shell.CreateShortcut($link)
    if($prior.TargetPath -ne $exe -or $prior.Arguments){throw 'A different Dorothy shortcut exists. Rename it before continuing.'}
}
$entry=$shell.CreateShortcut($link)
$entry.TargetPath=$exe
$entry.Arguments=''
$entry.WorkingDirectory=$root
$entry.IconLocation=$exe+',0'
$entry.Description='Dorothy | Desktop'
$entry.WindowStyle=1
$entry.Save()
$check=$shell.CreateShortcut($link)
if($check.TargetPath -ne $exe -or $check.Arguments -or $check.WorkingDirectory -ne $root){throw 'Shortcut verification failed'}
[PSCustomObject]@{Shortcut=$link;Target=$check.TargetPath;WorkingDirectory=$check.WorkingDirectory;Icon=$check.IconLocation}
