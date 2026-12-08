# Agendador de Tarefas do Windows para o AI Trading Research Lab. Chamado por agendar_pesquisa_diaria.bat.
# Tarefas do usuario atual (sem senha e sem administrador): rodam quando o usuario esta conectado.
param(
    [ValidateSet('instalar', 'remover', 'status')][string]$Acao = 'instalar',
    [ValidateSet('programa', 'ia')][string]$Tipo = 'programa',
    [string]$Hora = '21:00',
    [ValidateSet('economico', 'padrao', 'aprofundado')][string]$Modo = 'economico'
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$lab = Join-Path $root '.venv\Scripts\lab.exe'
if ($Tipo -eq 'programa') {
    $nome = 'AI Trading Research Lab - programa 7 dias'
    $argsLab = 'program run-due'
    $log = Join-Path $root 'research\PROGRAM_7D\logs\scheduler.log'
} else {
    $nome = 'AI Trading Research Lab - rotina diaria IA'
    $argsLab = "daily run --scheduled --actor system:schedule --mode $Modo"
    $log = Join-Path $root 'data\logs\daily\scheduled.log'
}

if ($Acao -eq 'remover') {
    Unregister-ScheduledTask -TaskName $nome -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Tarefa removida (se existia): $nome"
    exit 0
}
if ($Acao -eq 'status') {
    $t = Get-ScheduledTask -TaskName $nome -ErrorAction SilentlyContinue
    if (-not $t) { Write-Host "Tarefa nao instalada: $nome"; exit 1 }
    $t | Select-Object TaskName, State | Format-List
    $t | Get-ScheduledTaskInfo | Select-Object LastRunTime, LastTaskResult, NextRunTime | Format-List
    exit 0
}

if (-not (Test-Path $lab)) { throw "Nao encontrei $lab. Rode setup_windows.bat primeiro." }
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null
$hh, $mm = $Hora.Split(':')
$inicio = (Get-Date).Date.AddHours([int]$hh).AddMinutes([int]$mm)
$cmd = "/c set PYTHONUTF8=1&& cd /d `"$root`" && `"$lab`" $argsLab >> `"$log`" 2>&1"
$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument $cmd -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At $inicio
if ($Tipo -eq 'programa') {
    # a partir das 21:00, a cada 15 min por 8 h: "lab program run-due" decide (um dia por noite, retomada de falhas)
    $rep = New-ScheduledTaskTrigger -Once -At $inicio -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Hours 8)
    $trigger.Repetition = $rep.Repetition
}
$settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 8)
$desc = 'AI Trading Research Lab: somente pesquisa e simulacao. Nenhuma ordem real.'
Register-ScheduledTask -TaskName $nome -Action $action -Trigger $trigger -Settings $settings -Description $desc -Force | Out-Null
Write-Host "Tarefa instalada: $nome"
Write-Host "  Inicio diario: $Hora (hora local do Windows)  Comando: lab $argsLab"
Write-Host "  Log: $log"
if ($Tipo -eq 'ia') { Write-Host '  ATENCAO: a rotina com IA usa o Claude Code e pode gerar custo (veja docs\MANUAL_WINDOWS.md).' }
