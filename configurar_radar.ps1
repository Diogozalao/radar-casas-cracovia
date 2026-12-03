# Configuração do Radar de casas em Cracóvia (nuvem GitHub + Telegram + sincronização no PC)
$ErrorActionPreference = 'Continue'
$pasta = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $pasta
$REPO = 'radar-casas-cracovia'

function Titulo($t) { Write-Host ''; Write-Host "=== $t ===" -ForegroundColor Cyan }
function Ok($t) { Write-Host "  OK  $t" -ForegroundColor Green }
function Aviso($t) { Write-Host "  !!  $t" -ForegroundColor Yellow }
function Erro($t) { Write-Host "  XX  $t" -ForegroundColor Red }
function Atualizar-Path { $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User') }
function Tem($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

Titulo 'Radar de casas em Cracóvia – configuração'
Write-Host "Pasta: $pasta"

# ---------------------------------------------------------------- 0. Excel principal
$excel = Get-ChildItem -Path $pasta -Filter 'Orcamento_Alojamento*.xlsx' -ErrorAction SilentlyContinue | Where-Object { $_.Name -notlike '~*' }
if (-not $excel) {
    Aviso 'O teu Excel "Orcamento_Alojamento_Erasmus_Cracovia.xlsx" não está nesta pasta.'
    Write-Host '      Move-o para aqui (é esse ficheiro que o radar atualiza) e carrega Enter.'
    Read-Host '      Enter para continuar'
} else { Ok "Excel principal: $($excel[0].Name)" }

# ---------------------------------------------------------------- 1. programas
Titulo '1/5  Programas necessários (Python, Git, GitHub CLI)'
function Encontrar-Python {
    foreach ($t in @(@('py', @('-3', '-c', 'import sys;print(sys.executable)')), @('python', @('-c', 'import sys;print(sys.executable)')))) {
        if (Tem $t[0]) {
            $out = & $t[0] @($t[1]) 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { $p = ($out | Select-Object -Last 1).Trim(); if (Test-Path $p) { return $p } }
        }
    }
    $l = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending
    if ($l) { return $l[0].FullName }
    return $null
}
$python = Encontrar-Python
if (-not $python) {
    Aviso 'A instalar o Python...'
    winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    Atualizar-Path; $python = Encontrar-Python
}
if (-not $python) { Erro 'Instala o Python em https://www.python.org/downloads/ (marca "Add to PATH") e volta a correr.'; Read-Host 'Enter'; exit 1 }
Ok "Python: $python"
if (-not (Tem 'git')) { Aviso 'A instalar o Git...'; winget install -e --id Git.Git --silent --accept-package-agreements --accept-source-agreements; Atualizar-Path }
if (-not (Tem 'git')) { Erro 'Instala o Git em https://git-scm.com/download/win e volta a correr.'; Read-Host 'Enter'; exit 1 }
Ok 'Git'
if (-not (Tem 'gh')) { Aviso 'A instalar o GitHub CLI...'; winget install -e --id GitHub.cli --silent --accept-package-agreements --accept-source-agreements; Atualizar-Path }
if (-not (Tem 'gh')) { Erro 'Instala o GitHub CLI em https://cli.github.com/ e volta a correr.'; Read-Host 'Enter'; exit 1 }
Ok 'GitHub CLI'
& $python -m pip install --user --upgrade --quiet -r (Join-Path $pasta 'requirements.txt')
if ($LASTEXITCODE -ne 0) { Erro 'O pip falhou (vê a mensagem acima).'; Read-Host 'Enter'; exit 1 }
Ok 'Bibliotecas Python'

# ---------------------------------------------------------------- 2. Telegram
Titulo '2/5  Telegram (avisos no telemóvel)'
$cfgPath = Join-Path $pasta 'config_local.json'
$cfg = $null
if (Test-Path $cfgPath) { $cfg = Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json }
$valido = $false
if ($cfg -and $cfg.telegram_token -and $cfg.telegram_chat_id) {
    try { $valido = (Invoke-RestMethod "https://api.telegram.org/bot$($cfg.telegram_token)/getMe" -TimeoutSec 20).ok } catch { $valido = $false }
}
if ($valido) {
    Ok 'Telegram já configurado.'
    $token = $cfg.telegram_token; $chat = $cfg.telegram_chat_id
} else {
    if ($cfg) { Aviso 'O token guardado já não é válido (foi revogado?). Vamos configurar de novo.' }
    Write-Host '  1) No Telegram, abre uma conversa com @BotFather e envia: /newbot'
    Write-Host '  2) Dá-lhe um nome (ex.: Radar Casas Diogo) e um username acabado em "bot" (ex.: radar_casas_diogo_bot).'
    Write-Host '  3) O BotFather responde com um TOKEN (ex.: 123456789:AA...). Copia-o.'
    do {
        $token = (Read-Host '  Cola aqui o token').Trim()
        try { $me = Invoke-RestMethod "https://api.telegram.org/bot$token/getMe" -TimeoutSec 20 } catch { $me = $null }
        if (-not $me.ok) { Erro 'Token inválido, tenta outra vez.' }
    } while (-not $me.ok)
    Ok "Bot: @$($me.result.username)"
    Write-Host "  4) Agora abre https://t.me/$($me.result.username) no telemóvel, carrega em INICIAR e envia 'olá'."
    $chat = $null
    for ($i = 0; $i -lt 90 -and -not $chat; $i++) {
        Start-Sleep -Seconds 3
        try { $up = Invoke-RestMethod "https://api.telegram.org/bot$token/getUpdates" -TimeoutSec 20 } catch { continue }
        $msg = $up.result | Where-Object { $_.message } | Select-Object -Last 1
        if ($msg) { $chat = [string]$msg.message.chat.id }
    }
    if (-not $chat) { Erro 'Não recebi a tua mensagem. Volta a correr o configurar.bat.'; Read-Host 'Enter'; exit 1 }
    $json = @{ telegram_token = $token; telegram_chat_id = $chat } | ConvertTo-Json
    [IO.File]::WriteAllText($cfgPath, $json, (New-Object System.Text.UTF8Encoding $false))
    Ok "Conversa encontrada ($chat)."
}
& $python (Join-Path $pasta 'radar_core.py') --teste-telegram
if ($LASTEXITCODE -eq 0) { Ok 'Mensagem de teste enviada – vê o telemóvel.' } else { Aviso 'A mensagem de teste falhou.' }

# ---------------------------------------------------------------- 3. GitHub
Titulo '3/5  GitHub (pesquisa na nuvem de 2 em 2 horas, mesmo com o PC desligado)'
gh auth status *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host '  Vai aparecer um código de 8 letras (ex.: ABCD-1234):'
    Write-Host '    - se perguntar "Authenticate Git with your GitHub credentials?" escreve Y e Enter;'
    Write-Host '    - copia o código, carrega Enter para abrir o browser, entra na tua conta GitHub'
    Write-Host '      (ou cria uma grátis), cola o código e carrega em "Authorize".'
    Write-Host '  ATENÇÃO: não coles aqui o token do Telegram.' -ForegroundColor Yellow
    gh auth login --hostname github.com --git-protocol https --web
}
gh auth status *> $null
if ($LASTEXITCODE -ne 0) { Erro 'Não ficaste autenticado no GitHub.'; Read-Host 'Enter'; exit 1 }
gh auth setup-git *> $null
$login = (gh api user --jq .login).Trim()
Ok "Conta GitHub: $login"
if (-not (Test-Path (Join-Path $pasta '.git'))) {
    git init -b main *> $null
}
if (-not (git config user.email)) { git config user.email "$login@users.noreply.github.com"; git config user.name $login }
git add -A *> $null
git commit -m 'Radar de casas: configuração' *> $null
gh repo view "$login/$REPO" *> $null
if ($LASTEXITCODE -ne 0) {
    gh repo create $REPO --private --source . --remote origin --push
} else {
    if (-not (git remote 2>$null | Select-String -Quiet 'origin')) { git remote add origin "https://github.com/$login/$REPO.git" }
    git pull --rebase origin main *> $null
    git push -u origin main
}
if ($LASTEXITCODE -ne 0) { Erro 'Não consegui enviar o código para o GitHub.'; Read-Host 'Enter'; exit 1 }
Ok "Repositório privado: https://github.com/$login/$REPO"
gh secret set TELEGRAM_TOKEN --repo "$login/$REPO" --body $token *> $null
gh secret set TELEGRAM_CHAT_ID --repo "$login/$REPO" --body $chat *> $null
Ok 'Segredos do Telegram guardados no GitHub (ninguém os vê).'
$iniciado = $false
for ($i = 0; $i -lt 10 -and -not $iniciado; $i++) {
    Start-Sleep -Seconds 6
    gh workflow run radar.yml --repo "$login/$REPO" *> $null
    if ($LASTEXITCODE -eq 0) { $iniciado = $true }
}
if ($iniciado) { Ok 'Primeira pesquisa na nuvem iniciada (demora 15-25 min; recebes "Radar ligado" no Telegram).' }
else { Aviso "Não consegui iniciar já a pesquisa; ela começa sozinha na próxima hora par. Vê em https://github.com/$login/$REPO/actions" }

# ---------------------------------------------------------------- 4. tarefa no PC
Titulo '4/5  Sincronização automática no PC (Excel)'
foreach ($velha in @('Radar Casas Cracovia')) { Unregister-ScheduledTask -TaskName $velha -Confirm:$false -ErrorAction SilentlyContinue }
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'; if (-not (Test-Path $pythonw)) { $pythonw = $python }
$utilizador = "$env:USERDOMAIN\$env:USERNAME"
$acao = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$(Join-Path $pasta 'pc_sync.py')`"" -WorkingDirectory $pasta
$rep = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(30) -RepetitionInterval (New-TimeSpan -Hours 2)
$login_t = New-ScheduledTaskTrigger -AtLogOn -User $utilizador; $login_t.Delay = 'PT3M'
$defs = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 50) -MultipleInstances IgnoreNew
$quem = New-ScheduledTaskPrincipal -UserId $utilizador -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'Radar Casas Cracovia - Excel' -Action $acao -Trigger @($rep, $login_t) -Settings $defs `
    -Principal $quem -Description 'Traz os resultados do radar (GitHub) e atualiza os Excel.' -Force | Out-Null
Ok 'Tarefa "Radar Casas Cracovia - Excel" criada (ao iniciar sessão e de 2 em 2 horas).'

# ---------------------------------------------------------------- 5. fim
Titulo '5/5  Pronto'
Write-Host '  - Daqui a ~20 min recebes no Telegram o resumo "Radar ligado" com os melhores quartos.'
Write-Host '  - Depois disso, corre sincronizar_agora.bat para criar o Radar_Casas_Cracovia.xlsx nesta pasta.'
Write-Host '  - Pinta as casas no Radar_Casas_Cracovia.xlsx com as tuas cores; elas passam para o teu Excel.'
Write-Host "  - Ver as pesquisas na nuvem: https://github.com/$login/$REPO/actions"
Read-Host 'Enter para fechar'
