# Puts Owedlight on one Fly.io Sprite. Run `fly auth login` first.
#
#   .\deploy\setup.ps1 -Org your-org            makes the Sprite and starts the site
#   .\deploy\setup.ps1 -Org your-org -Update    sends new code to it later

param(
    [Parameter(Mandatory = $true)][ValidatePattern('^[a-z0-9-]+$')][string]$Org,
    [ValidatePattern('^[a-z0-9-]+$')][string]$Name = 'owedlight-home',
    [ValidatePattern('^[A-Za-z_]+(/[A-Za-z_]+)*$')][string]$Zone = 'Africa/Lagos',
    [ValidateRange(1, 50)][int]$Dollars = 2,
    [switch]$Update
)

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
    Invoke-Fly "Making the Sprite $Name" @('sprites', 'create', '-o', $Org, $Name, '--skip-console')
}
Invoke-Fly 'Sending the code' @('sprites', 'file', 'push', '-o', $Org, '-s', $Name, $pack, '/tmp/owedlight.tar')
Invoke-Fly 'Unpacking it' @('sprites', 'exec', '-o', $Org, '-s', $Name, '--', 'sh', '-c',
    # A folder that is read-only on Windows would be read-only there too, so that is undone first.
    "mkdir -p $app/new $data && chmod -R u+rwX $app && rm -rf $app/new && mkdir $app/new && tar xf /tmp/owedlight.tar -C $app/new --no-same-owner --delay-directory-restore && chmod -R u+rwX $app/new && rm -rf $app/owedlight && mv $app/new/owedlight $app/owedlight && rmdir $app/new")
Remove-Item -LiteralPath $pack -Confirm:$false

if ($Update) {
    Invoke-Fly 'Restarting' @('sprites', 'services', 'restart', '-y', '-o', $Org, $Name, 'http')
    Write-Host "`nUpdated." -ForegroundColor Green
    exit 0
}

# The sign-in address is private before anything listens on it.
Invoke-Fly 'Adding the private address for your sign-in' @('sprites', 'services', 'register', '-o', $Org, '-s', $Name, 'owner', '--port', '8081')
Invoke-Fly 'Locking it' @('sprites', 'config', 'update', '-o', $Org, $Name, '--private-service', 'owner')
$site = (& $fly sprites url -o $Org $Name --json | Out-String | ConvertFrom-Json).url
$owner = ((& $fly sprites services list -o $Org $Name --json | Out-String | ConvertFrom-Json).services).owner.public_url
if (-not $site -or -not $owner) { Write-Host 'Fly.io did not give the two addresses. Run this again.' -ForegroundColor Red; exit 1 }

Invoke-Fly 'Starting the site' @('sprites', 'services', 'register', '-o', $Org, '-s', $Name, 'http', '--port', '8080', '--cwd', $app,
    '--env', "OWEDLIGHT_DATA=$data", '--env', "OWEDLIGHT_SITE=$site/", '--env', "OWEDLIGHT_OWNER=$owner/",
    '--', 'python3', '-m', 'owedlight', '--port', '8080', '--owner-port', '8081')
Invoke-Fly 'Opening the site to everyone' @('sprites', 'config', 'update', '-o', $Org, $Name, '--url-auth', 'public')
Invoke-Fly 'Setting the 9 pm count' @('sprites', 'automations', 'create', '-o', $Org, $Name, 'evening',
    '--cron', '0 21 * * *', '--timezone', $Zone, '--exec', '--after', 'sleep_if_woken', '--timeout', '10m',
    '--', '/bin/sh', '-c', "cd $app && OWEDLIGHT_DATA=$data python3 -m owedlight evening")
Invoke-Fly "Setting a limit of `$$Dollars a month" @('sprites', 'spend-limit', 'set', '-o', $Org, $Name, "$Dollars")
Invoke-Fly 'Checking it' @('sprites', 'exec', '-o', $Org, '-s', $Name, '--', 'sh', '-c', "cd $app && OWEDLIGHT_DATA=$data python3 -m owedlight doctor")

# A stranger must be sent to Fly.io to sign in, and never get a pass.
$answer = & "$env:SystemRoot\System32\curl.exe" -s -m 30 -o NUL -w '%{http_code} %{redirect_url}' "$owner/"
if ($answer -match '/home/in\?pass=') {
    & $fly sprites config update -o $Org $Name --url-auth sprite
    Write-Host "`nThe sign-in address was open to everyone, so the site has been closed again. Do not use it like this." -ForegroundColor Red
    exit 1
}
Write-Host "`nReady: $site/" -ForegroundColor Green
Write-Host "Your own pages: press Sign in there. On the phone: $site/phone"
