# Puts Owedlight on Fly.io Sprites. Run `fly auth login` first.
#
#   .\deploy\setup.ps1 -Org your-org -What home       your own private Sprite
#   .\deploy\setup.ps1 -Org your-org -What showroom   the public sample for visitors
#   add -Update to send new code to a Sprite that is already set up

param(
    [Parameter(Mandatory = $true)][ValidatePattern('^[a-z0-9-]+$')][string]$Org,
    [Parameter(Mandatory = $true)][ValidateSet('home', 'showroom')][string]$What,
    [ValidatePattern('^[A-Za-z_]+(/[A-Za-z_]+)*$')][string]$Zone = 'Africa/Lagos',
    [ValidateRange(1, 50)][int]$Dollars = 2,
    [switch]$Update
)

$name = "owedlight-$What"
$root = Split-Path -Parent $PSScriptRoot
$app = '/home/sprite/app'
$data = '/home/sprite/data'

function Invoke-Fly([string]$Doing, [string[]]$Words) {
    Write-Host "`n$Doing" -ForegroundColor Yellow
    & $fly @Words
    if ($LASTEXITCODE -ne 0) {
        Write-Host "`nThis step did not work: $Doing" -ForegroundColor Red
        Write-Host 'Nothing after it was done. Read the message above.'
        exit 1
    }
}

$fly = @('fly', 'flyctl', "$HOME\.fly\bin\flyctl.exe") | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
if (-not $fly) {
    Write-Host 'The fly command is not installed. See https://fly.io/docs/flyctl/install/' -ForegroundColor Red
    exit 1
}

$pack = Join-Path ([IO.Path]::GetTempPath()) 'owedlight.tar'
& "$env:SystemRoot\System32\tar.exe" -cf $pack --exclude '__pycache__' --exclude 'data' -C $root owedlight
if ($LASTEXITCODE -ne 0) { Write-Host 'The code could not be packed.' -ForegroundColor Red; exit 1 }

if (-not $Update) {
    Invoke-Fly "Making the Sprite $name" @('sprites', 'create', '-o', $Org, $name, '--skip-console')
}
Invoke-Fly 'Sending the code' @('sprites', 'file', 'push', '-o', $Org, '-s', $name, $pack, '/tmp/owedlight.tar')
Invoke-Fly 'Unpacking it' @('sprites', 'exec', '-o', $Org, '-s', $name, '--', 'sh', '-c',
    "rm -rf $app/new && mkdir -p $app/new $data && tar xf /tmp/owedlight.tar -C $app/new --no-same-owner && rm -rf $app/owedlight && mv $app/new/owedlight $app/owedlight && rmdir $app/new")
Remove-Item -LiteralPath $pack -Confirm:$false

if ($Update) {
    Invoke-Fly 'Restarting' @('sprites', 'services', 'restart', '-y', '-o', $Org, $name, 'http')
    if ($What -eq 'home') { Invoke-Fly 'Restarting the door' @('sprites', 'services', 'restart', '-y', '-o', $Org, $name, 'door') }
    Write-Host "`nUpdated." -ForegroundColor Green
    exit 0
}

$common = @('sprites', 'services', 'register', '-o', $Org, '-s', $name)
$where = @('--cwd', $app, '--env', "OWEDLIGHT_DATA=$data", '--')
Invoke-Fly 'Starting the main page' ($common + @('http', '--port', '8080') + $where + @('python3', '-m', 'owedlight', $What, '--port', '8080'))

if ($What -eq 'home') {
    Invoke-Fly 'Starting the door for the phone' ($common + @('door', '--port', '8081') + $where + @('python3', '-m', 'owedlight', 'door', '--port', '8081'))
    Invoke-Fly 'Opening the door, and only the door' @('sprites', 'config', 'update', '-o', $Org, $name, '--public-service', 'door')
    Invoke-Fly 'Setting the 9 pm count' @('sprites', 'automations', 'create', '-o', $Org, $name, 'evening',
        '--cron', '0 21 * * *', '--timezone', $Zone, '--exec', '--after', 'sleep_if_woken', '--timeout', '10m',
        '--', '/bin/sh', '-c', "cd $app && OWEDLIGHT_DATA=$data python3 -m owedlight evening")
} else {
    Invoke-Fly 'Opening it to visitors' @('sprites', 'config', 'update', '-o', $Org, $name, '--url-auth', 'public')
}
Invoke-Fly "Setting a limit of `$$Dollars a month" @('sprites', 'spend-limit', 'set', '-o', $Org, $name, "$Dollars")
Invoke-Fly 'Checking it' @('sprites', 'exec', '-o', $Org, '-s', $name, '--', 'sh', '-c', "cd $app && OWEDLIGHT_DATA=$data python3 -m owedlight doctor")

Write-Host "`nReady. Fly.io says:" -ForegroundColor Green
& $fly sprites info -o $Org $name
if ($What -eq 'home') {
    $services = (& $fly sprites services list -o $Org $name --json | Out-String | ConvertFrom-Json).services
    Write-Host "Your private page:    $($services.http.public_url)/"
    Write-Host "Open on the phone:    $($services.door.public_url)/"
} else {
    $address = (& $fly sprites url -o $Org $name --json | Out-String | ConvertFrom-Json).url
    Write-Host "For visitors:         $address/"
}
