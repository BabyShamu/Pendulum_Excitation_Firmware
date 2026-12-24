param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Verify', 'Upload')]
    [string] $Action
)

$ErrorActionPreference = 'Stop'
$expectedHash = 'd3e0bb494f3477fab2b8f07cceef21f9017e06c909b2d298ebc28fa4764b9dc5'
$repositoryRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$image = Join-Path $repositoryRoot 'validation\stage8c\build160_short_c\benchmark.bin'

if ($image -match '[{}\r\n]') {
    throw 'The benchmark image path contains characters unsupported by the OpenOCD command.'
}

$stream = $null
try {
    # Keep the verified image read-only while OpenOCD opens it for programming.
    $stream = [System.IO.File]::Open(
        $image,
        [System.IO.FileMode]::Open,
        [System.IO.FileAccess]::Read,
        [System.IO.FileShare]::Read
    )
    $actualHash = (Get-FileHash -InputStream $stream -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $expectedHash) {
        throw "Benchmark SHA-256 mismatch. Expected $expectedHash; got $actualHash. Nothing was uploaded."
    }

    Write-Host "Verified Candidate C: $image"
    Write-Host "SHA-256: $actualHash"

    if ($Action -eq 'Upload') {
        $package = Join-Path $env:USERPROFILE '.platformio\packages\tool-openocd'
        $openocd = Join-Path $package 'bin\openocd.exe'
        $scripts = Join-Path $package 'openocd\scripts'
        $interface = Join-Path $scripts 'interface\stlink.cfg'
        $target = Join-Path $scripts 'target\stm32g4x.cfg'
        foreach ($path in @($openocd, $interface, $target)) {
            if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
                throw "Required cached OpenOCD file is missing: $path"
            }
        }

        Write-Host 'Programming only the verified benchmark at 0x08000000; readback verification follows.'
        Write-Host 'On successful verification the board resets and the benchmark starts.'
        $program = "program {$image} 0x08000000 verify reset exit"
        & $openocd -s $scripts -f $interface -c 'transport select hla_swd' -f $target -c $program
        if ($LASTEXITCODE -ne 0) {
            throw "OpenOCD failed with exit code $LASTEXITCODE. Check the programming and verification output."
        }
        Write-Host 'Benchmark programming and readback verification completed.'
    } else {
        Write-Host 'Existing build verified; no compilation or upload was performed.'
    }
}
finally {
    if ($null -ne $stream) {
        $stream.Dispose()
    }
}
