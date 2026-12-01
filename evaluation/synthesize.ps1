param([Parameter(Mandatory)][string]$TextFile, [Parameter(Mandatory)][string]$WaveFile)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $speaker.SelectVoice('Microsoft Zira Desktop')
    $speaker.SetOutputToWaveFile($WaveFile)
    $speaker.Speak([System.IO.File]::ReadAllText($TextFile))
} finally {
    $speaker.Dispose()
}
