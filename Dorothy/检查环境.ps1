# Read-only local environment and release verification. No account or package install.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$checker = Join-Path $PSScriptRoot 'tools\check.py'
$use = $env:DOROTHY_PYTHON
if ([string]::IsNullOrWhiteSpace($use)) {
    $use = Join-Path $env:LOCALAPPDATA 'Python\pythoncore-3.14-64\python.exe'
}
if ([IO.Path]::IsPathRooted($use) -and (Test-Path -LiteralPath $use -PathType Leaf)) {
    & $use -I -B -X utf8 $checker
} else {
    & py.exe -3.14 -I -B -X utf8 $checker
}
if ($LASTEXITCODE) { throw 'Dorothy self-check failed.' }
