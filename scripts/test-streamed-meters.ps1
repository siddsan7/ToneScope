# Desktop streamed-selection meter accuracy on a level-stepped 121 s source.
# Runs the existing long-file probe against the real app, then compares the
# selection summary RMS/peak with references read from the fixture samples.
# Hardware-free: --web-ui-test, no playback or audio-device controls.
param([string]$BuildRoot='build/windows-dev', [string]$Executable, [int]$Port=9339,
      [string]$Output='artifacts/streamed-meters')
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
Set-Location $root
if($Port -lt 1024 -or $Port -gt 65535){throw 'Invalid loopback test port'}
$app=if($Executable){(Resolve-Path -LiteralPath $Executable).Path}else{(Resolve-Path (Join-Path $BuildRoot 'ToneScope_artefacts/Release/ToneScope.exe')).Path}
if(Test-Path -LiteralPath $Output){throw "Output already exists: $Output"}
$out=(New-Item -ItemType Directory -Force $Output).FullName
$source=Join-Path $out 'stepped-long-source.wav'
python evals/streamed_meters.py fixture $source
if($LASTEXITCODE){throw 'Cannot write the streamed meter fixture'}
$probe=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,$Port)
$probe.ExclusiveAddressUse=$true
try{$probe.Start()}catch{throw "UI test port $Port is already in use"}finally{$probe.Stop()}
$id=[guid]::NewGuid().ToString('N')
$saved=@{}
foreach($name in 'TONESCOPE_WEB_DEBUG_PORT','TONESCOPE_LONG_TEST_OUTPUT','TONESCOPE_ASSISTANT_DATA_DIR'){$saved[$name]=[Environment]::GetEnvironmentVariable($name)}
$env:TONESCOPE_WEB_DEBUG_PORT="$Port"
$env:TONESCOPE_LONG_TEST_OUTPUT=Join-Path $out 'long-file'
$env:TONESCOPE_ASSISTANT_DATA_DIR=Join-Path $out "private-$id"
$child=Start-Process -FilePath $app -ArgumentList @('--web-ui-test','--web-debug-port',"$Port",'--ui-test-instance',$id,'--source',('"'+$source+'"')) -WindowStyle Hidden -PassThru
try {
    node tests/ui/long-file-native.mjs *> (Join-Path $out 'long-file.log')
    if($LASTEXITCODE){throw "Long-file probe failed; see $out/long-file.log"}
} finally {
    if(!$child.HasExited -and $child.Path -eq $app){
        $null=$child.CloseMainWindow()
        if(!$child.WaitForExit(5000)){Stop-Process -Id $child.Id}
    }
    foreach($name in $saved.Keys){[Environment]::SetEnvironmentVariable($name,$saved[$name])}
}
python evals/streamed_meters.py check (Join-Path $out 'long-file/probe.json') $source --output (Join-Path $out 'metrics.json')
if($LASTEXITCODE){throw 'Streamed meter readings failed'}
