$ErrorActionPreference = 'Stop'
$repositoryRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$sourceImage = Join-Path $repositoryRoot 'validation\stage8c\build160_short_c\benchmark.bin'
$fixture = Join-Path ([System.IO.Path]::GetTempPath()) ("benchmark-task-test-" + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $fixture) {
    throw "Test fixture already exists: $fixture"
}
$originalProfile = $env:USERPROFILE

try {
    $diagnostic = Join-Path $fixture 'diagnostics\adaptive_fourier_benchmark'
    $imageDirectory = Join-Path $fixture 'validation\stage8c\build160_short_c'
    $package = Join-Path $fixture 'fake-home\.platformio\packages\tool-openocd'
    $bin = Join-Path $package 'bin'
    $interface = Join-Path $package 'openocd\scripts\interface'
    $target = Join-Path $package 'openocd\scripts\target'
    foreach ($directory in @($diagnostic, $imageDirectory, $bin, $interface, $target)) {
        New-Item -ItemType Directory -Force -Path $directory | Out-Null
    }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'benchmark_160_task.ps1') -Destination $diagnostic
    $image = Join-Path $imageDirectory 'benchmark.bin'
    Copy-Item -LiteralPath $sourceImage -Destination $image
    Set-Content -LiteralPath (Join-Path $interface 'stlink.cfg') -Value '# mock'
    Set-Content -LiteralPath (Join-Path $target 'stm32g4x.cfg') -Value '# mock'

    $mockSource = @'
using System;
using System.IO;
public static class FakeOpenOcd {
    public static int Main(string[] args) {
        string image = Environment.GetEnvironmentVariable("BENCHMARK_TEST_IMAGE");
        string expected = "program {" + image + "} 0x08000000 verify reset exit";
        if (args.Length != 10 || args[0] != "-s" || args[2] != "-f" || args[4] != "-c" ||
            args[5] != "transport select hla_swd" || args[6] != "-f" || args[8] != "-c" ||
            args[9] != expected) {
            Console.Error.WriteLine("Unexpected programmer arguments"); return 11;
        }
        try {
            using (var stream = File.Open(image, FileMode.Open, FileAccess.Write, FileShare.ReadWrite)) { }
            Console.Error.WriteLine("Verified file is writable during upload"); return 12;
        } catch (IOException) { }
        Console.WriteLine("MOCK_PROGRAM_ARGUMENTS_AND_FILE_LOCK_OK");
        return Environment.GetEnvironmentVariable("BENCHMARK_MOCK_FAIL") == "1" ? 9 : 0;
    }
}
'@
    Add-Type -TypeDefinition $mockSource -OutputAssembly (Join-Path $bin 'openocd.exe') -OutputType ConsoleApplication
    $env:USERPROFILE = Join-Path $fixture 'fake-home'
    $env:BENCHMARK_TEST_IMAGE = $image
    $script = Join-Path $diagnostic 'benchmark_160_task.ps1'

    function Invoke-MockUpload {
        $ErrorActionPreference = 'Continue'
        $output = (& powershell.exe -NoProfile -NonInteractive -File $script -Action Upload 2>&1 | Out-String)
        return @{ Output = $output; ExitCode = $LASTEXITCODE }
    }

    $result = Invoke-MockUpload
    if ($result.ExitCode -ne 0 -or $result.Output -notmatch 'MOCK_PROGRAM_ARGUMENTS_AND_FILE_LOCK_OK' -or
        $result.Output -notmatch 'readback verification completed') {
        throw "Mock upload test failed: $($result.Output)"
    }
    Write-Host 'PASS: fixed image, ST-Link arguments, readback verification and write-denying lock'

    [System.IO.File]::WriteAllText($image, 'not the benchmark')
    $result = Invoke-MockUpload
    if ($result.ExitCode -eq 0 -or $result.Output -notmatch 'SHA-256 mismatch' -or
        $result.Output -match 'MOCK_PROGRAM_ARGUMENTS') {
        throw "Hash mismatch test failed: $($result.Output)"
    }
    Write-Host 'PASS: mismatched image is rejected before the mock programmer is called'

    Copy-Item -LiteralPath $sourceImage -Destination $image -Force
    $env:BENCHMARK_MOCK_FAIL = '1'
    $result = Invoke-MockUpload
    if ($result.ExitCode -eq 0 -or $result.Output -notmatch 'OpenOCD failed with exit code 9' -or
        $result.Output -match 'readback verification completed') {
        throw "Programmer failure test failed: $($result.Output)"
    }
    Write-Host 'PASS: programmer failure propagates without reporting success'
}
finally {
    $env:USERPROFILE = $originalProfile
    Remove-Item Env:\BENCHMARK_TEST_IMAGE, Env:\BENCHMARK_MOCK_FAIL -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $fixture) {
        $resolved = (Resolve-Path -LiteralPath $fixture).Path
        if ($resolved -ne $fixture) {
            throw 'Unexpected test fixture path; not deleting.'
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
