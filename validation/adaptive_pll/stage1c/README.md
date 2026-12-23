# Adaptive PLL Stage 1C: isolated C numerical parity

This directory contains a host-only C transcription and replay harness for the
current nested Adaptive PLL chart. It is deliberately isolated from production
firmware, STM32 HAL, PlatformIO, serial control, trajectory generation, release
mechanisms, and the Workbench GUI. The Stage 1B Python replay and archived CSVs
remain the golden reference and are read but not modified.

The implementation uses the Stage 1B chart hash and parameters without tuning:
`Ts=0.005 s`, `kp=3.535533905932738`, `ki=6.25`, `kA=1.5`,
`Omega=[2,12] rad/s`, and `A=[pi/180,pi] rad`. Phase is unwrapped and follows
`theta approximately A*cos(phi)`. The host replay uses the archived timestamps
and angle samples in their original order. It rejects malformed/nonfinite input
and timestamps outside the 5 ms grid; those checks do not define estimator
behavior for missing or invalid measurements.

## Requirements

- Python 3.10 or later; the runner and tests use only the standard library.
- The already-installed MATLAB R2026b MinGW64 compiler at:
  `C:\ProgramData\MATLAB\SupportPackages\R2026b\3P.instrset\mingw_w64.instrset\bin\gcc.exe`
- The runner prepends the compiler's `bin` directory to the child processes'
  `PATH` only, so GCC and its runtime DLLs can be found. It does not alter
  persistent environment variables or invoke PlatformIO.

## Run

From the repository root in PowerShell:

```powershell
python -m unittest discover -s validation\adaptive_pll\stage1c -p test_*.py -v
python validation\adaptive_pll\stage1c\run_validation.py
```

The runner verifies the Stage 1A chart hash and Stage 1B dataset hashes, builds
both precision modes, runs their embedded C self-tests, replays all ten archived
datasets twice per precision, checks byte-for-byte repeatability, compares each
C result against both archived Simscape and Stage 1B Python outputs, and verifies
that Stage 1B artifacts stayed unchanged.

Builds use `-std=c11 -O0 -fno-fast-math -Wall -Wextra -Werror -pedantic` and
`-DPLL_SINGLE_PRECISION=0` or `1`; there is no `-ffast-math`. Temporary
executables are deleted when the runner exits.

## Generated Stage 1C artifacts

- `provenance.json`: compiler identity, flags, source and input hashes, test and
  replay outcomes, candidate criteria, and Stage 1B preservation checks.
- `results/c_double/` and `results/c_single/`: sample-by-sample C replay CSVs.
- `results/comparisons/`: combined Simscape/Python/C sample comparisons.
- `results/comparison_summary.csv`: C-versus-Simscape and C-versus-Python
  statistics for each dataset.
- `results/precision_summary.csv`: single-versus-double statistics.
- `results/plots/`: output overlays and precision-difference SVG plots.

The numerical gates recorded by the harness are provisional engineering
criteria, not prior validated acceptance requirements. Undefined reference
behavior for missing, stale, or nonfinite measurements is intentionally not
invented here.
