# Stage 2: practical Fourier coefficient scheduler

This is a disconnected implementation and reference audit. It does not
command motion, perform actuator compensation, apply constraint scaling, or
change the PLL. Double precision was selected to preserve the reference's
binary64 table and arithmetic; it is not a timing or production-precision
decision. The C module requires an 8-byte binary64 `double` and rejects GCC
fast-math/finite-only modes because its invalid-input checks depend on
nonfinite values. Equivalent unsafe compiler settings must not be used.

## Authoritative reference and provenance

The current Thesis repository is `main` at
`b32a203cc031e2f2f481b6fc8347ed69e662921d`, with pre-existing uncommitted
changes. Its model is marked modified, but every uncompressed archive member
matches the committed model, including both relevant charts. The active
dictionary and the scheduler inputs listed below are tracked and clean.

The current nested model contains the MATLAB Function
`07_Excitation_Controller/Excitation_Selection/Adaptive PLL Excitation/03_Practical_Controller/01_Fourier_Coefficient_Scheduler/Fourier Coefficient Scheduler`.
Its actual function is `Fourier_Coefficient_Scheduler`, embedded in model
member `simulink/stateflow/chart_40.xml`; the UTF-8 script SHA-256 is
`8d874966217153fe98eb444d7257fcb019e38a739f489d3497c1bf4efefd3564`.
The sibling compensation, scaling, command-generator, and predictive governor
charts are distinct downstream components. The scheduler has no phase,
frequency, or PLL-validity input; downstream blocks enforce validity and
frequency conditions.
The model schedules this chart discretely at `Controller_Ts = 0.005` s; the
standalone lookup is stateless and does not schedule its own calls.

| Reference artifact relative to the Thesis repository | SHA-256 |
| --- | --- |
| `04_Simscape/Models/Pendulum_Release_Mechanism_Simscape_Model.slx`, working file | `060349828f935c95bc702c256f024844337c8ec2aae47c86fc35c6d922dde0ce` |
| Same model, committed file | `9d31fc2512c449b1c904fa588718fa2e367016f746fb8d4a30dddb05b23a9b7d` |
| `04_Simscape/Parameters/Pendulum_Parameters.sldd` | `2a7902021ffcb524c17d8c8565b5346a383aa5941341e02b125a63d1247eb9c6` |
| `03_MATLAB/Validation/Validate_Practical_Fourier_Scheduler.m` | `e9d8e3c41cf5c13bb93de7d69d681b16e6e0996111350238645c82ceaf6660bb` |
| `03_MATLAB/Validation/Optimize_Practical_Stroke_Adaptive_Fourier.m` | `48b91f43217a78f3877e04098738ec7cfed7951440c7e7cda62def3098517f05` |
| `03_MATLAB/Validation/Install_Practical_Fourier_Simscape.m` | `6bfe469a9c6b9cd9960c1859aa1886edade63af9d11999abc4f5451f43858dca` |
| `03_MATLAB/Validation/Results/PracticalFourierScheduler_20261212_212034_649/lookup_tables.mat` | `f961b9df2cb4d6f87ca38483d93281e93be4654bdde513ae677d5927c5718d1e` |
| Same scheduler result `run_info.json` | `94cc6d3015ed53cf2905a50af1ecd47a36cbb1bcd200d4bb0ea8110650a2be86` |
| Same scheduler result `knot_regression.csv` | `7e378f2882e4c768ce35b0592b333c19a32615bc125bfd04da58ce8ce024ac6f` |
| Same scheduler result `interpolation_checks.csv` | `311142e5556d8f4abc037c74250c0faf7ede66eab55373f342effe8156ce72da` |
| `03_MATLAB/Validation/Results/PracticalStrokeAdaptiveFourier_20261212_194203_068/coefficient_schedule.csv` | `2da0b7a2035c3f2f3b1081ad954cd86afcc75d67714c7de7deaeff7f6f024d0e` |
| Same optimization result `run_info.json` | `040de706cda31af46884d7479a9237ed6cf71601737d2fb027f7f5c4867ac791` |

The optimizer result records commit `e4f2dac3bc3a84d983538ef30df06f4bc90e0ea5`;
the scheduler validation records source commit
`17601de38ae3092c98bfa384658f323a21c78170`. Its archived run records 434
knot checks and 13,440 interpolation/guard checks. It uses scenario `HC_A2`,
the provisional 2 m/s² acceleration cap, the archived actuator assumptions,
and LP3/LP5, not the other exploratory optimization families. These
configuration values are research assumptions, not measured hardware limits.
The archived `PracticalFourierSimscape_20261212_224026_219` result contains
comparison, convergence, sample, and trace CSVs for LP3/LP5, 7.5/20 mm,
two model levels, and clean/combined cases. The scheduler and optimization
result directories contain numerical CSV/MAT artifacts but no plots.

The current dictionary's binary64 `Simulink.Parameter` arrays were compared
against the archived MAT file in MATLAB: both grids and both coefficient
tables are exactly equal. The 217 LP3 and 217 LP5 source CSV rows also match
every dictionary coefficient and fundamental-amplitude breakpoint exactly.
The source table contains absolute, signed physical millimetre coefficients,
not normalized coefficients; neither this module nor the downstream chart
multiplies them by excitation amplitude a second time. No optimization was
rerun and no reference files were changed. The C table header is an exact
binary64 re-encoding of those existing values.
The generated C header SHA-256 is
`619430ba897e67ce27d8a52a3e0112817738958dbd68d7c7f98165fe7e537937`.

## Mathematical contract

Inputs are the PLL-estimated **fundamental amplitude** `a` in radians,
configured excitation amplitude `Z` in millimetres, and mode 3 (LP3) or 5
(LP5). The output order is `[c1,c3,c5,c7,c9]`, in millimetres. LP3 sets the
last two coefficients to zero. In the downstream waveform, indices
`n=[1,3,5,7,9]` multiply the excitation phase `2*phi`, so their frequencies
are `2*n*Omega`.

The original fundamental-amplitude grid, in radians, is:

```text
0.349288819861789  0.384269615726143  0.419265423417179
0.454277690425233  0.489307886631439  0.524357506517068
0.559428071462038  0.594521132142237  0.629638271036002
0.664781105050870  0.699951288282667  0.735150514919940
0.770380522307946  0.805643094187596  0.840940064126223
0.876273319158621  0.911644803658604  0.947056523463312
0.982510550274814  1.01800902636604   1.053554169621
1.08914827894253   1.12479374006437   1.16049303180875
1.19624873283515   1.23206352893159   1.26794022090572
1.30388173314018   1.33989112288466   1.37597159036643
1.41212648981177
```

These are not the equally spaced turning-angle inputs of 20:2:80 degrees;
their fundamental-amplitude equivalents span approximately 20.013 to 80.909
degrees. The stroke grid is `[0, 2.5, 5, 7.5, 10, 15, 20, 30]` mm. The
zero-stroke table column is zero.

For finite `a >= 0` and `1e-6 < Z <= 30`, the reference clamps `a` to the
fundamental-amplitude grid endpoints, reports whether it clamped, locates the
surrounding cell, and bilinearly interpolates its absolute coefficients.
Nonfinite or negative `a`, nonfinite `Z`, `Z <= 1e-6`, `Z > 30`, and modes
other than 3 or 5 return zero coefficients with `clamped=false`.

The chart has **no unavailable-amplitude flag**. The C interface adds
`amplitude_available`; false clears the output and returns an explicit
unavailable status. This is a candidate firmware policy, not a Simscape
requirement or approval to integrate with the PLL. The C interface also
distinguishes rejected inputs and zero stroke using status codes rather than
silently returning success-shaped zeroes. A null output pointer is rejected.
No stale or missing amplitude is synthesized.

## Implementation and disconnected verification

The independent library is
[`lib/fourier_scheduler/src`](../../lib/fourier_scheduler/src/). The public
function is `fourier_scheduler_evaluate`; it owns no state or dynamic memory.
Its table indexing preserves MATLAB column-major table ordering. Coefficients
are not connected to a controller or actuator.

`export_tables.py` checks the exact dictionary and CSV hashes and all source
rows before re-encoding the stored values; it never runs the optimizer.
`build_matlab_reference.m` evaluates the archived MAT table with MATLAB
`interp2` and produces the checked-in comparison fixture
`matlab_interp2_reference.csv` (SHA-256
`af5f20bd8ccfbaa789dbeb1554b746ff94399ff9c46e08b432c59c6547af1f38`).

```powershell
python -m unittest discover -s validation\fourier_scheduler -p test_scheduler.py -v
```

Six tests cover exact table export, all knots and cell midpoints, clamp and
input boundaries, unsafe compiler flags, 1,024 deterministic interior points,
and 1,920 MATLAB `interp2` comparisons. On the host, maximum MATLAB difference was 0 mm for
those comparisons; this is not a general error bound or target-hardware test.
The checks use an existing native compiler and the adjacent Thesis repository.

A disconnected ARM GCC 12.3.1 compile with Cortex-M4, `-Os` and soft-float
succeeded with `-Wall -Wextra -Werror -pedantic`. The object contained 892 bytes
of scheduler code and 16,184 bytes of table data; it references double-precision
ARM runtime helpers and `memset`. This is not a linked production image or an
STM32 execution-time measurement. The numerical and memory implications of
single precision, target execution, integration, and real-time operation remain
unvalidated.
