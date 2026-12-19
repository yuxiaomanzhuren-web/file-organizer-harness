# Refresh the inherited variable for this Python child only.
param(
    [ValidateSet('practice', 'plan', 'web')]
    [string]$Action = 'practice'
)

$ErrorActionPreference = 'Stop'
$launch = New-Object System.Diagnostics.ProcessStartInfo
$launch.FileName = (Get-Command -Name py.exe -CommandType Application).Source
$launch.WorkingDirectory = $PSScriptRoot
$launch.Arguments = "-3.14 -B -X utf8 gate2.py $Action"
if ($Action -eq 'web') {
    $launch.Arguments = '-3.14 -B -X utf8 server.py'
}
$launch.UseShellExecute = $false
$userKey = [Environment]::GetEnvironmentVariable('GENERATION_API_KEY', 'User')
if (-not [string]::IsNullOrWhiteSpace($userKey)) {
    $launch.EnvironmentVariables['GENERATION_API_KEY'] = $userKey
}
$child = [System.Diagnostics.Process]::Start($launch)
try {
    $child.WaitForExit()
    exit $child.ExitCode
}
finally {
    $child.Dispose()
}
