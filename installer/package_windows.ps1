# All Windows CI builds use a private, runner-installed signing client. It accepts one
# file path and target type, signs in place, and returns nonzero on failure.
param([string]$Version, [string]$FrozenDir, [string]$InstallerName,
      [ValidateSet('x64','x86')][string]$Architecture, [string]$SignFile,
      [switch]$Store)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Assert-Signature([string]$Path) {
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne 'Valid' -or !$signature.TimeStamperCertificate -or
        !$env:OPENSHOT_SIGN_SUBJECT -or $signature.SignerCertificate.Subject -ne $env:OPENSHOT_SIGN_SUBJECT) {
        throw "Expected a trusted, timestamped OpenShot signature on $Path ($($signature.Status))"
    }
    Write-Output "Verified timestamped signature on $([IO.Path]::GetFileName($Path)) from $($signature.SignerCertificate.GetNameInfo('SimpleName', $false)) ($($signature.SignerCertificate.Thumbprint))"
}

function Invoke-BinarySigning([string]$Path, [string]$Target) {
    & $env:OPENSHOT_SIGN_CLIENT $Path $Target
    if ($LASTEXITCODE -ne 0) { throw "Signing failed for $Path" }
    Assert-Signature $Path
}

# State Manager installs the client on each new autoscaled runner.
$deadline = [DateTime]::UtcNow.AddMinutes(5)
do {
    $env:OPENSHOT_SIGN_CLIENT = [Environment]::GetEnvironmentVariable('OPENSHOT_SIGN_CLIENT', 'Machine')
    $env:OPENSHOT_SIGN_SUBJECT = [Environment]::GetEnvironmentVariable('OPENSHOT_SIGN_SUBJECT', 'Machine')
    if ($env:OPENSHOT_SIGN_CLIENT -and $env:OPENSHOT_SIGN_SUBJECT) { break }
    if ([DateTime]::UtcNow -ge $deadline) { throw "Signing client configuration missing" }
    Start-Sleep -Seconds 5
} while ($true)
if (! [IO.Path]::IsPathFullyQualified($env:OPENSHOT_SIGN_CLIENT) -or
    !(Test-Path -LiteralPath $env:OPENSHOT_SIGN_CLIENT -PathType Leaf)) {
    throw "Invalid signing client path"
}

# ISCC invokes this script again for Setup and its uninstaller.
if ($SignFile) {
    Invoke-BinarySigning $SignFile setup
    exit 0
}

$root = Join-Path (Get-Location) "build\$FrozenDir"
$payload = @(Get-ChildItem -LiteralPath $root -File -Recurse | Where-Object {
    $_.Name -in @('openshot-qt.exe','libopenshot.dll','libopenshot-audio.dll') -or
    $_.Name -like '_openshot*.pyd'
})
foreach ($pattern in @('openshot-qt.exe','libopenshot.dll','libopenshot-audio.dll','_openshot*.pyd')) {
    if (!($payload.Name -like $pattern)) { throw "Missing frozen binary $pattern" }
}
$bits = if ($Architecture -eq 'x64') { 'x64' } else { '' }
$compilerArgs = @('/Q', "/DVERSION=$Version", "/DPY_EXE_DIR=$FrozenDir", "/DONLY_64_BIT=$bits")
$scriptPath = $PSCommandPath

function Build-Installer([string]$Variant) {
    $output = Join-Path (Get-Location) "build\$Variant"
    New-Item -ItemType Directory -Path $output -Force | Out-Null
    $options = $compilerArgs + @("/O$output", "/F$([IO.Path]::GetFileNameWithoutExtension($InstallerName))")
    if ($Variant -eq 'unsigned') {
        $options += '/DSTORE_UNSIGNED'
    } else {
        $options += '/DSIGN_BUILD'
        $options += '/SOpenShotSigner=pwsh.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $q' + $scriptPath + '$q -SignFile $f'
    }
    & iscc.exe @options 'installer\windows-installer.iss'
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed for $Variant" }
    $exe = Join-Path $output $InstallerName
    if ($Variant -eq 'signed') {
        Assert-Signature $exe
    } elseif ((Get-AuthenticodeSignature -LiteralPath $exe).Status -ne 'NotSigned') {
        throw "Store installer must be unsigned"
    }

    # Check the actual compressed payload, including the Store copy before signing.
    $dest = Join-Path $scratch $Variant
    $process = Start-Process -FilePath $exe -PassThru -Wait -ArgumentList @(
        '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/SP-','/CURRENTUSER','/NOICONS','/TASKS=','/PORTABLE=1',('/DIR="' + $dest + '"'))
    if ($process.ExitCode -ne 0) { throw "Portable extraction failed for $Variant" }
    foreach ($file in $payload) {
        $relative = $file.FullName.Substring($root.Length + 1)
        $actual = Join-Path $dest $relative
        if ($Variant -eq 'signed') { Assert-Signature $actual }
        if ((Get-FileHash -LiteralPath $actual).Hash -ne (Get-FileHash -LiteralPath $file.FullName).Hash) {
            throw "Unexpected packaged file $relative"
        }
        Write-Output "Verified $Variant payload $relative"
    }
}

$scratch = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $scratch | Out-Null
try {
    foreach ($file in $payload) {
        if ((Get-AuthenticodeSignature -LiteralPath $file.FullName).SignerCertificate) {
            throw "Expected unsigned input $($file.Name)"
        }
    }
    if ($Store) { Build-Installer 'unsigned' }
    foreach ($file in $payload) {
        $target = switch -Wildcard ($file.Name) {
            'openshot-qt.exe' { 'launcher' }
            'libopenshot.dll' { 'engine' }
            'libopenshot-audio.dll' { 'audio' }
            '_openshot*.pyd' { 'binding' }
            default { throw "Unexpected signing target $($file.Name)" }
        }
        Invoke-BinarySigning $file.FullName $target
    }
    Build-Installer 'signed'
    $installer = Join-Path (Get-Location) "build\signed\$InstallerName"
    Assert-Signature $installer
    (Get-FileHash -LiteralPath $installer).Hash | Set-Content -LiteralPath "$installer.verified" -Encoding ascii
} finally {
    Remove-Item -LiteralPath $scratch -Recurse -Force
}
