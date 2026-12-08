$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.Encoding]::UTF8
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
function Say($s) { [Console]::Out.WriteLine($s); [Console]::Out.Flush() }
try {
  Add-Type -AssemblyName System.Speech
  $phrases = @([Console]::In.ReadLine() -split "`t" | Where-Object { $_ })
  $ci = New-Object System.Globalization.CultureInfo('en-US')
  $eng = New-Object System.Speech.Recognition.SpeechRecognitionEngine($ci)
  $wav = $env:CHECKLIST_SPEECH_WAV
  if ($wav) { $eng.SetInputToWaveFile($wav) } else { $eng.SetInputToDefaultAudioDevice() }
  $gb = New-Object System.Speech.Recognition.GrammarBuilder
  $gb.Culture = $ci
  $gb.Append((New-Object System.Speech.Recognition.Choices -ArgumentList (,[string[]]$phrases)))
  $g = New-Object System.Speech.Recognition.Grammar($gb)
  $g.Name = 'items'; $g.Priority = 10
  $eng.LoadGrammar($g)
  $d = New-Object System.Speech.Recognition.DictationGrammar
  $d.Name = 'dict'
  $eng.LoadGrammar($d)
  Say 'READY'
  $misses = 0
  while ($true) {
    try { $r = $eng.Recognize([TimeSpan]::FromSeconds(4)) } catch { if ($wav) { break } else { throw } }
    if ($r) { $misses = 0; Say ('HEARD|{0}|{1}|{2}' -f $r.Grammar.Name, [int]($r.Confidence * 100), $r.Text) }
    elseif ($wav) { $misses++; if ($misses -ge 2) { break } }
  }
  Say 'END'
} catch { Say ('ERR|' + $_.Exception.Message) }
