param(
    [string]$Lnk,
    [string]$Target,
    [string]$Launcher,
    [string]$Workdir,
    [string]$Icon
)
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($Lnk)
$s.TargetPath = $Target
$s.Arguments = '"' + $Launcher + '"'
$s.WorkingDirectory = $Workdir
if (Test-Path $Icon) { $s.IconLocation = $Icon }
$s.Description = "Chip4 AI desktop assistant"
$s.Save()
