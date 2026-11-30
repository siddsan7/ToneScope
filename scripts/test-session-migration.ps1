# Legacy session migration through the real embedded UI (hardware-free).
# Launches ToneScope --web-ui-test --session <file> three times:
#   legacy-fast      schema 1, attack 0.1 / release 10 ms -> clamped to 7.5 / 25, notice shown
#   legacy-in-range  schema 1, attack 10 / release 150 ms -> unchanged, notice explains new meaning
#   current-invalid  schema 2, attack 0.1 ms             -> rejected, no notice, defaults kept
# Also checks that the app's own session writer saves schema 2 after migration.
param([string]$BuildRoot='build/windows-dev', [string]$Executable, [int]$Port=9341,
      [string]$Output='artifacts/session-migration')
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
Set-Location $root
$app=if($Executable){(Resolve-Path -LiteralPath $Executable).Path}else{(Resolve-Path (Join-Path $BuildRoot 'ToneScope_artefacts/Release/ToneScope.exe')).Path}
if(Test-Path -LiteralPath $Output){throw "Output already exists: $Output"}
$out=(New-Item -ItemType Directory -Force $Output).FullName
$source=Join-Path $out 'source.wav'
python -c "import math,sys; sys.path.insert(0,'evals'); from oracles import write_float_wav; write_float_wav(sys.argv[1], [[.4*math.sin(2*math.pi*220*n/48000) for n in range(48000)]]*2)" $source
if($LASTEXITCODE){throw 'Cannot write the session fixture'}
$digest=(Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
$cases=[ordered]@{
    'legacy-fast'=@{schema_version=1;parameters=@{compressor=$true;attackMs=0.1;releaseMs=10}}
    'legacy-in-range'=@{schema_version=1;parameters=@{compressor=$true;attackMs=10;releaseMs=150}}
    'current-invalid'=@{schema_version=2;parameters=@{compressor=$true;attackMs=0.1}}
}
$saved=@{}
foreach($name in 'TONESCOPE_WEB_DEBUG_PORT','TONESCOPE_SESSION_CASE','TONESCOPE_RECOVERY_SESSION','TONESCOPE_SESSION_TEST_OUTPUT','TONESCOPE_ASSISTANT_DATA_DIR'){$saved[$name]=[Environment]::GetEnvironmentVariable($name)}
try {
    foreach($case in $cases.Keys){
        $document=$cases[$case];$document.source=$source;$document.source_sha256=$digest
        $session=Join-Path $out "$case.session.json"
        $document | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $session -Encoding utf8
        $probe=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,$Port);$probe.ExclusiveAddressUse=$true
        try{$probe.Start()}catch{throw "UI test port $Port is already in use"}finally{$probe.Stop()}
        $id=[guid]::NewGuid().ToString('N')
        $recovery=Join-Path ([Environment]::GetFolderPath('ApplicationData')) "ToneScope/ui-tests/$id"
        $env:TONESCOPE_WEB_DEBUG_PORT="$Port";$env:TONESCOPE_SESSION_CASE=$case
        $env:TONESCOPE_RECOVERY_SESSION=Join-Path $recovery 'recovery/session.json';$env:TONESCOPE_SESSION_TEST_OUTPUT=$out
        $env:TONESCOPE_ASSISTANT_DATA_DIR=Join-Path $out "private-$id"
        $child=Start-Process -FilePath $app -ArgumentList @('--web-ui-test','--web-debug-port',"$Port",'--ui-test-instance',$id,'--session',('"'+$session+'"')) -WindowStyle Hidden -PassThru
        try {
            node tests/ui/session-migration-native.mjs *> (Join-Path $out "$case.log")
            if($LASTEXITCODE){throw "Session migration probe '$case' failed; see $out/$case.log"}
        } finally {
            if(!$child.HasExited -and $child.Path -eq $app){$null=$child.CloseMainWindow();if(!$child.WaitForExit(5000)){Stop-Process -Id $child.Id}}
            if(Test-Path -LiteralPath $recovery){Remove-Item -LiteralPath $recovery -Recurse -Force}
        }
        Write-Output "$case passed"
    }
} finally {
    foreach($name in $saved.Keys){[Environment]::SetEnvironmentVariable($name,$saved[$name])}
}
