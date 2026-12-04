[CmdletBinding()]
param(
    [ValidatePattern('^[A-Za-z]:\\?$')]
    [string]$BootDrive = 'D:',
    [ValidatePattern('^[a-z][a-z0-9_-]{0,30}$')]
    [string]$Username = 'eduardo'
)

$ErrorActionPreference = 'Stop'
$root = $BootDrive.TrimEnd('\') + '\'
$driveLetter = $root.Substring(0, 1)
$volume = Get-Volume -DriveLetter $driveLetter
if ($volume.FileSystemLabel -ne 'bootfs' -or $volume.FileSystem -ne 'FAT32' -or
    -not (Test-Path (Join-Path $root 'config.txt')) -or
    -not (Test-Path (Join-Path $root 'cmdline.txt'))) {
    throw 'The selected drive is not the expected Raspberry Pi bootfs partition. Nothing was changed.'
}
$destination = Join-Path $root 'userconf.txt'
if ((Test-Path $destination) -or (Test-Path (Join-Path $root 'userconf'))) {
    throw 'A userconf file already exists. Review it before proceeding; nothing was overwritten.'
}
$openssl = @(
    (Join-Path $env:ProgramFiles 'Git\usr\bin\openssl.exe'),
    (Join-Path $env:ProgramFiles 'Git\mingw64\bin\openssl.exe')
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $openssl) { throw 'Git for Windows OpenSSL was not found. Nothing was changed.' }

Write-Host "Prepare Raspberry Pi user '$Username' on $root (no formatting)."
Write-Host 'Use a new password. Do not share it in chat. It will not be displayed.'
$first = Read-Host 'Password (at least 12 characters)' -AsSecureString
$second = Read-Host 'Confirm password' -AsSecureString
$pointer1 = [IntPtr]::Zero
$pointer2 = [IntPtr]::Zero
$process = $null
try {
    $pointer1 = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($first)
    $pointer2 = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($second)
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer1)
    $confirmation = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer2)
    if ($plain.Length -lt 12 -or $plain -cne $confirmation -or $plain.Contains("`n") -or $plain.Contains("`r")) {
        throw 'Passwords must match and contain at least 12 characters. Nothing was changed.'
    }
    $info = [System.Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $openssl
    $info.Arguments = 'passwd -6 -stdin'
    $info.UseShellExecute = $false
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.CreateNoWindow = $true
    $process = [System.Diagnostics.Process]::Start($info)
    # Password travels through stdin, never in process arguments or output.
    $process.StandardInput.WriteLine($plain)
    $process.StandardInput.Close()
    $hash = $process.StandardOutput.ReadToEnd().Trim()
    $process.WaitForExit()
    if ($process.ExitCode -ne 0 -or $hash -notmatch '^\$6\$[^: \r\n]+$') {
        throw 'Password hashing failed. Nothing was written to the card.'
    }
    $bytes = [Text.Encoding]::UTF8.GetBytes("${Username}:${hash}`n")
    $stream = [IO.File]::Open($destination, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
    $ssh = Join-Path $root 'ssh'
    if (-not (Test-Path $ssh)) {
        $marker = [IO.File]::Open($ssh, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
        $marker.Dispose()
    }
    Write-Host 'Prepared userconf.txt and SSH marker. No existing boot configuration was overwritten.'
    Write-Host 'Eject the SD card safely, insert it into the powered-off Pi, then boot and test SSH.'
    Write-Host 'User creation depends on the Raspberry Pi OS provisioning service; verify after boot.'
} finally {
    if ($pointer1 -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer1) }
    if ($pointer2 -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer2) }
    $plain = $null
    $confirmation = $null
    $hash = $null
    if ($process) { $process.Dispose() }
    $first.Dispose()
    $second.Dispose()
}
