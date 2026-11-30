param(
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$Destination
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$storageFile = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$profile = [Windows.Media.MediaProperties.MediaEncodingProfile,Windows.Media.MediaProperties,ContentType=WindowsRuntime]
$transcoder = [Windows.Media.Transcoding.MediaTranscoder,Windows.Media.Transcoding,ContentType=WindowsRuntime]
$preparedType = [Windows.Media.Transcoding.PrepareTranscodeResult,Windows.Media.Transcoding,ContentType=WindowsRuntime]
$extensions = [System.WindowsRuntimeSystemExtensions]
$asTask = $extensions.GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
    $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

$asProgressTask = $extensions.GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
    $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncActionWithProgress`1'
} | Select-Object -First 1

function Wait-Operation($operation, [Type]$resultType) {
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}

try {
    $inputFile = Wait-Operation ($storageFile::GetFileFromPathAsync($Source)) $storageFile
    $outputFile = Wait-Operation ($storageFile::GetFileFromPathAsync($Destination)) $storageFile
    $engine = $transcoder::new()
    $wav = $profile::CreateWav([Windows.Media.MediaProperties.AudioEncodingQuality]::High)
    $prepared = Wait-Operation ($engine.PrepareFileTranscodeAsync($inputFile, $outputFile, $wav)) $preparedType
    if (-not $prepared.CanTranscode) {
        throw "Windows could not decode the audio: $($prepared.FailureReason)"
    }
    $task = $asProgressTask.MakeGenericMethod([double]).Invoke($null, @($prepared.TranscodeAsync()))
    $task.GetAwaiter().GetResult() | Out-Null
} catch {
    [Console]::Error.WriteLine($_.Exception.GetBaseException().Message)
    exit 1
}
