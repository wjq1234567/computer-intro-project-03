# Use offline Windows voices. The JSON file contains text only, never commands.
param([string]$List)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$synth = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]::new()
$voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices |
    Where-Object { $_.Language -eq 'zh-CN' } | Select-Object -First 1
if (!$voice) { throw "No zh-CN voice installed." }
$synth.Voice = $voice
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and
    $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
} | Select-Object -First 1
$awaitStream = $asTask.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
foreach ($entry in (Get-Content -Raw -LiteralPath $List -Encoding UTF8 | ConvertFrom-Json)) {
    $task = $awaitStream.Invoke($null, @($synth.SynthesizeTextToStreamAsync($entry.text)))
    $result = $task.GetAwaiter().GetResult()
    $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($result)
    $file = [System.IO.File]::Create($entry.path)
    try { $stream.CopyTo($file) }
    finally { $file.Dispose(); $stream.Dispose(); $result.Dispose() }
    Write-Output $voice.DisplayName
}
$synth.Dispose()
