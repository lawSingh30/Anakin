$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
function Get-RecognitionResult($recognizer) {
    $source = 'AnakinRecognitionComplete'
    Register-ObjectEvent -InputObject $recognizer -EventName RecognizeCompleted -SourceIdentifier $source | Out-Null
    try {
        $recognizer.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Single)
        $event = Wait-Event -SourceIdentifier $source -Timeout 8
        if ($null -eq $event) {
            $recognizer.RecognizeAsyncCancel()
            throw 'Recording timed out'
        }
        if ($event.SourceEventArgs.Error) { throw $event.SourceEventArgs.Error }
        return $event.SourceEventArgs.Result
    } finally {
        Unregister-Event -SourceIdentifier $source -ErrorAction SilentlyContinue
        Get-Event -SourceIdentifier $source -ErrorAction SilentlyContinue | Remove-Event
    }
}
try {
    Add-Type -AssemblyName System.Speech
    $request = [Console]::ReadLine() | ConvertFrom-Json
    $result = @{}
    switch ($request.operation) {
        'audit' {
            $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
            try {
                $result.voices = @($synth.GetInstalledVoices() | Where-Object Enabled | ForEach-Object { $_.VoiceInfo.Name })
                $result.recognizers = @([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | ForEach-Object { $_.Id })
            } finally { $synth.Dispose() }
        }
        'listen' {
            $recognizer = New-Object System.Speech.Recognition.SpeechRecognitionEngine($request.recognizer)
            try {
                $recognizer.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
                $recognizer.InitialSilenceTimeout = [TimeSpan]::FromSeconds(4)
                $recognizer.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(700)
                $recognizer.SetInputToDefaultAudioDevice()
                $speech = Get-RecognitionResult $recognizer
                if ($null -eq $speech) { throw 'No speech recognized' }
                $result.text = $speech.Text
            } finally { $recognizer.Dispose() }
        }
        'speak' {
            $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
            try {
                $synth.SetOutputToDefaultAudioDevice()
                $synth.Speak([string]$request.text)
                $result.ok = $true
            } finally { $synth.Dispose() }
        }
        'fixture' {
            $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
            try {
                $synth.SetOutputToWaveFile([string]$request.path)
                $synth.Speak('The blue garden is quiet.')
                $synth.SetOutputToNull()
                $result.ok = $true
            } finally { $synth.Dispose() }
        }
        'transcribe_fixture' {
            $recognizer = New-Object System.Speech.Recognition.SpeechRecognitionEngine($request.recognizer)
            try {
                $recognizer.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
                $recognizer.SetInputToWaveFile([string]$request.path)
                $speech = Get-RecognitionResult $recognizer
                if ($null -eq $speech) { throw 'No speech recognized' }
                $result.text = $speech.Text
            } finally { $recognizer.Dispose() }
        }
        default { throw 'Unknown speech operation' }
    }
    $result | ConvertTo-Json -Compress -Depth 4
} catch {
    @{ error = $_.Exception.Message } | ConvertTo-Json -Compress
    exit 1
}
