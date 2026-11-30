param(
    [Parameter(Mandatory)][string]$Executable,
    [string]$Bundle,
    [switch]$Probe,
    [ValidateRange(1024,65535)][int]$Port=9519
)
$ErrorActionPreference='Stop'
$app=(Resolve-Path -LiteralPath $Executable).Path
$missingNode=Join-Path ([IO.Path]::GetTempPath()) "tonescope-study-$([guid]::NewGuid().ToString('N'))/node.exe"
if(Test-Path -LiteralPath $missingNode){throw 'Expected an absent Node executable'}
$old=@{}
foreach($key in @('TONESCOPE_NODE_PATH','TONESCOPE_ASSISTANT_DATA_DIR','TONESCOPE_WEB_DEBUG_PORT','TONESCOPE_STUDY_BUNDLE','TONESCOPE_STUDY_PID')){
    $old[$key]=[Environment]::GetEnvironmentVariable($key,'Process')
}
$child=$null
try {
    $env:TONESCOPE_NODE_PATH=$missingNode
    $env:TONESCOPE_ASSISTANT_DATA_DIR=Join-Path (Split-Path $missingNode) 'assistant-data'
    if(!$Probe){
        Start-Process -FilePath $app
        return
    }
    if(!$Bundle){throw '-Probe requires a generated -Bundle'}
    $bundlePath=(Resolve-Path -LiteralPath $Bundle).Path
    $socket=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,$Port)
    $socket.ExclusiveAddressUse=$true
    try{$socket.Start()}finally{$socket.Stop()}
    $env:TONESCOPE_WEB_DEBUG_PORT="$Port"
    $env:TONESCOPE_STUDY_BUNDLE=$bundlePath
    $instance=[guid]::NewGuid().ToString('N')
    $child=Start-Process -FilePath $app -ArgumentList @('--web-ui-test','--ui-test-instance',$instance,'--web-debug-port',"$Port",'--demo') -WindowStyle Hidden -PassThru
    $env:TONESCOPE_STUDY_PID="$($child.Id)"
    Push-Location (Join-Path $PSScriptRoot '../..')
    try {
        node tests/ui/embedded-native.mjs
        if($LASTEXITCODE){throw 'Usability embedded probe failed'}
    } finally { Pop-Location }
    if(Test-Path -LiteralPath $env:TONESCOPE_ASSISTANT_DATA_DIR){throw 'An assistant data directory appeared under the disabled host'}
    [ordered]@{
        executable_sha256=(Get-FileHash -LiteralPath $app -Algorithm SHA256).Hash.ToLowerInvariant()
        manifest_sha256=(Get-FileHash -LiteralPath (Join-Path $bundlePath 'manifest.json') -Algorithm SHA256).Hash.ToLowerInvariant()
        assistant_data_created=$false
        hardware_opened=$false
    } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $bundlePath 'private-review/desktop-identity.json')
} finally {
    if($child -and !$child.HasExited -and $child.Path -eq $app){
        $null=$child.CloseMainWindow()
        if(!$child.WaitForExit(5000)){Stop-Process -Id $child.Id}
    }
    foreach($key in $old.Keys){[Environment]::SetEnvironmentVariable($key,$old[$key],'Process')}
}
