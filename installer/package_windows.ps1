# Production uses a private, runner-installed signing client. It accepts one
# file path and target type, signs in place, and returns nonzero on failure.
param([string]$Version, [string]$FrozenDir, [string]$InstallerName,
      [ValidateSet('x64','x86')][string]$Architecture, [string]$SignFile,
      [switch]$Production, [switch]$Store)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Initialize-TestCertificate {
    $rsa = [System.Security.Cryptography.RSA]::Create(2048)
    $store = [System.Security.Cryptography.X509Certificates.X509Store]::new('My', 'CurrentUser')
    try {
        $request = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new(
            'CN=OpenShot CI Test Only', $rsa, [System.Security.Cryptography.HashAlgorithmName]::SHA256,
            [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
        $usage = [System.Security.Cryptography.OidCollection]::new()
        [void]$usage.Add([System.Security.Cryptography.Oid]::new('1.3.6.1.5.5.7.3.3'))
        $request.CertificateExtensions.Add(
            [System.Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]::new($usage, $true))
        $now = [DateTimeOffset]::UtcNow
        $temporary = $request.CreateSelfSigned($now.AddMinutes(-5), $now.AddDays(1))
        # Share the key with ISCC child processes through the user store only.
        $cert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new(
            $temporary.Export([System.Security.Cryptography.X509Certificates.X509ContentType]::Pfx),
            [string]::Empty, [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::PersistKeySet)
        $store.Open('ReadWrite')
        $store.Add($cert)
        return $cert
    } finally {
        $store.Dispose()
        $rsa.Dispose()
    }
}

function Assert-Signature([string]$Path) {
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($Production) {
        if ($signature.Status -ne 'Valid' -or !$signature.TimeStamperCertificate -or
            !$env:OPENSHOT_SIGN_SUBJECT -or $signature.SignerCertificate.Subject -ne $env:OPENSHOT_SIGN_SUBJECT) {
            throw "Expected a trusted, timestamped OpenShot signature on $Path ($($signature.Status))"
        }
        Write-Output "Verified timestamped signature on $([IO.Path]::GetFileName($Path)) from $($signature.SignerCertificate.GetNameInfo('SimpleName', $false)) ($($signature.SignerCertificate.Thumbprint))"
        return
    }
    if (!$signature.SignerCertificate -or
        $signature.SignerCertificate.Thumbprint -ne $env:OPENSHOT_TEST_THUMBPRINT -or
        $signature.Status -notin @('Valid', 'NotTrusted', 'UnknownError')) {
        throw "Expected the disposable test signature on $Path ($($signature.Status))"
    }
}

function Invoke-BinarySigning([string]$Path, [string]$Target) {
    if ($Production) {
        & $env:OPENSHOT_SIGN_CLIENT $Path $Target
        if ($LASTEXITCODE -ne 0) { throw "Signing failed for $Path" }
        Assert-Signature $Path
        return
    }
    $cert = Get-Item -LiteralPath "Cert:\CurrentUser\My\$env:OPENSHOT_TEST_THUMBPRINT"
    if ($cert.Subject -ne 'CN=OpenShot CI Test Only') { throw "Unexpected signing certificate" }
    Set-AuthenticodeSignature -LiteralPath $Path -Certificate $cert -HashAlgorithm SHA256 | Out-Null
    Assert-Signature $Path
}

if ($Production) {
    # Read the runner configuration even when the runner service predates it.
    $env:OPENSHOT_SIGN_CLIENT = [Environment]::GetEnvironmentVariable('OPENSHOT_SIGN_CLIENT', 'Machine')
    $env:OPENSHOT_SIGN_SUBJECT = [Environment]::GetEnvironmentVariable('OPENSHOT_SIGN_SUBJECT', 'Machine')
}
if ($Production -and (!$env:OPENSHOT_SIGN_SUBJECT -or !$env:OPENSHOT_SIGN_CLIENT -or
    ![IO.Path]::IsPathFullyQualified($env:OPENSHOT_SIGN_CLIENT) -or
    !(Test-Path -LiteralPath $env:OPENSHOT_SIGN_CLIENT -PathType Leaf))) {
    throw "Production signing requires OPENSHOT_SIGN_CLIENT and OPENSHOT_SIGN_SUBJECT"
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
        $mode = if ($Production) { ' -Production' } else { '' }
        $options += '/SOpenShotSigner=pwsh.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $q' + $scriptPath + '$q' + $mode + ' -SignFile $f'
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
$testCert = $null
try {
    foreach ($file in $payload) {
        if ((Get-AuthenticodeSignature -LiteralPath $file.FullName).SignerCertificate) {
            throw "Expected unsigned input $($file.Name)"
        }
    }
    if ($Store) { Build-Installer 'unsigned' }
    # Older Windows images lack the modern New-SelfSignedCertificate cmdlet.
    if (!$Production) {
        $testCert = Initialize-TestCertificate
        $env:OPENSHOT_TEST_THUMBPRINT = $testCert.Thumbprint
    }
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
    if ($Production) {
        $installer = Join-Path (Get-Location) "build\signed\$InstallerName"
        Assert-Signature $installer
        (Get-FileHash -LiteralPath $installer).Hash | Set-Content -LiteralPath "$installer.verified" -Encoding ascii
    }
} finally {
    if ($testCert) { Remove-Item -LiteralPath "Cert:\CurrentUser\My\$($testCert.Thumbprint)" -DeleteKey -Force }
    Remove-Item -LiteralPath $scratch -Recurse -Force
}
