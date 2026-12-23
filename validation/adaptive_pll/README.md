# Isolated Adaptive PLL replay

This directory is a host-only transcription and replay harness for the current
Simscape `Adaptive_PLL` MATLAB Function chart. It does not import or call
firmware, serial, motor, trajectory, release, Fourier, or Workbench code. The
estimator constants are fixed to the chart; there are no tuning options.

The chart source hash was checked against Stage 1A before the harness was
created. The source remains embedded in the model; this package records its
SHA-256 and the model/dictionary provenance in `provenance.json`. The current
chart differs from the source used by the archived direct Simscape runs only
in the sample-time parameter name and a local alias (`Ts=Controller_Ts`); the
estimator equations are unchanged.

## Run

From the firmware repository root, with Python 3.10 or newer:

```powershell
python -m unittest discover -s validation/adaptive_pll -p "test_*.py" -v
python validation/adaptive_pll/harness.py
```

The harness uses only the Python standard library. It processes all bundled
`*_samples.csv` files by default. To select a subset:

```powershell
python validation/adaptive_pll/harness.py --dataset L1_samples.csv --dataset L1_quantized_samples.csv
```

Results are written to `validation/adaptive_pll/results/` unless `--output-dir`
is supplied. Per-dataset comparisons and summaries, an aggregate summary,
`run_info.json`, and two SVG plots per dataset are generated. The output
comparison uses zero-based sample indices and retains the source time grid.

The input angle is replayed exactly as recorded. No interpolation, phase/time
shift, or resampling is performed. Timestamps must match the 5 ms grid within
`1e-8` seconds; missing, off-grid, or nonfinite input data are rejected by the
harness. This is an input-data contract for reproducible replay, **not claimed
behavior of the Simscape chart** for stale or invalid sensor inputs.

## Compared signals and diagnostics

The harness compares `Theta_rad` against chart outputs `Phase_rad`,
`Frequency_rad_s`, `Valid`, `Amplitude_rad`, and `AcquisitionElapsed_s`.
Unwrapped phase outputs are retained in the output plot and CSV; phase error
is the shortest wrapped difference in degrees. Error statistics are computed
only on samples where both reference and replay are valid. Validity and the
first valid sample index are compared separately. Pre-acquisition samples are
visibly shaded in plots and their zero-valued outputs are checked separately.

Candidate thresholds are reported as provisional only: exact validity and
acquisition sample; acquisition-time difference <=5 ms; wrapped phase RMSE
<=0.5°; maximum wrapped phase error <=1°; maximum frequency error <=0.01
rad/s; maximum amplitude error <=0.1°. They are not represented as previously
validated requirements.

## Dataset inventory

`provenance.json` records the original paths, run commits, hashes, sample
counts, time ranges, quantization status, and input/output columns. The
bundled CSVs are byte-for-byte copies of archived result files; originals
remain in the Thesis validation results directories.

| Files | Source | Input condition |
|---|---|---|
| `L1_samples.csv`, `L2_samples.csv` | Direct Simscape validation run | Nominal, unquantized angle |
| `L1_clean_samples.csv`, `L2_clean_samples.csv` | Simscape robustness run | Clean, unquantized; byte-identical to the corresponding nominal traces |
| `L1_quantized_samples.csv`, `L2_quantized_samples.csv` | Simscape robustness run | Quantized angle |
| `L1_friction_samples.csv`, `L2_friction_samples.csv` | Simscape robustness run | Friction case, unquantized angle |
| `L1_combined_samples.csv`, `L2_combined_samples.csv` | Simscape robustness run | Combined quantization/friction case |

Each sample CSV has `Time_s`, `Theta_rad`, `Phase_rad`, `Frequency_rad_s`,
`Valid`, `Amplitude_rad`, and `AcquisitionElapsed_s`, as well as downstream
and reference diagnostic columns. The archived sample grids begin at zero
and use 5 ms intervals. `PhaseError_rad` is NaN before acquisition in the
source files; the harness does not use that column. Required angle and PLL
columns are finite in the included traces.

## Test inventory and interpretation

The local unit tests cover reset repeatability, below-threshold amplitude,
out-of-band frequency acquisition, amplitude/frequency bounds, wrapped-phase
calculation, and rejection of invalid/off-grid harness inputs. These are
software-only tests. Missing, stale, and nonfinite inputs are interface-policy
cases: the Simscape chart does not specify their estimator behavior, and the
harness does not invent one.

This transcription is suitable for sample-aligned regression, but it is not
an independent implementation review of MATLAB/Stateflow semantics. Review
the source hash and transcription before using results to approve a firmware
port. The current MATLAB validation scripts still refer to the older block
hierarchy, so rerunning those Simscape scripts on the current model remains a
separate reproducibility issue.
