from pathlib import Path

Import("env")

project = Path(env.subst("$PROJECT_DIR"))
root = project.parents[2]
framework = Path(env.subst("$PROJECT_PACKAGES_DIR")) / "framework-stm32cubeg4"
cmsis = framework / "Drivers" / "CMSIS"
device = cmsis / "Device" / "ST" / "STM32G4xx"
generated = Path(env.subst("$BUILD_DIR")) / "profile_generated"
generated.mkdir(parents=True, exist_ok=True)
pioenv = env.subst("$PIOENV")
if pioenv == "governor_profile_160_softfp":
    governor_directory = root / "lib" / "predictive_governor" / "src"
    build_id = "governor_profile_160_v1"
elif pioenv == "governor_optimized_160_softfp":
    governor_directory = root / "lib" / "predictive_governor_optimized" / "src"
    build_id = "governor_optimized_160_v1"
elif pioenv == "governor_optimized_160_v2_softfp":
    governor_directory = root / "lib" / "predictive_governor_optimized_v2" / "src"
    build_id = "governor_optimized_160_v2"
elif pioenv == "governor_optimized_160_v3_softfp":
    governor_directory = root / "lib" / "predictive_governor_stroke_only" / "src"
    build_id = "governor_optimized_160_v3_stroke_only"
else:
    raise RuntimeError("Unsupported governor benchmark environment: " + pioenv)


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise RuntimeError("Profiling source no longer matches expected baseline: " + before)
    return text.replace(before, after)


governor = (governor_directory / "predictive_governor.c").read_text(encoding="utf-8")
if pioenv in ("governor_profile_160_softfp", "governor_optimized_160_softfp",
              "governor_optimized_160_v3_softfp"):
    governor = replace_once(
        governor, "                real_t mid = (l + h) / R(2);",
        "                ++governor_profile_current.root_iterations;\n"
        "                real_t mid = (l + h) / R(2);",
    )
else:
    governor = replace_once(
        governor, "                real_t exponential = GEXP(-k * mid);",
        "                ++governor_profile_current.root_iterations;\n"
        "                real_t exponential = GEXP(-k * mid);",
    )
governor = replace_once(governor, "static bool stationary_times(real_t L, real_t M, real_t N, real_t k,",
                        "static bool stationary_times_inner(real_t L, real_t M, real_t N, real_t k,")
root_wrapper = r'''
static bool stationary_times(real_t L, real_t M, real_t N, real_t k, real_t roots[4])
{
    uint32_t start = DWT->CYCCNT;
    bool result = stationary_times_inner(L, M, N, k, roots);
    governor_profile_current.root_cycles += (uint32_t)(DWT->CYCCNT - start);
    ++governor_profile_current.root_calls;
    return result;
}

'''
governor = replace_once(governor, "static bool peak_at_times(", root_wrapper + "static bool peak_at_times(")
governor = replace_once(governor, "static bool held_feasible(", "static bool held_feasible_inner(")
held_wrapper = r'''
static bool held_feasible(const predictive_governor_state_t *state, real_t command,
                          const config_t *cfg, peaks_t *p)
{
    uint32_t start = DWT->CYCCNT;
    bool result = held_feasible_inner(state, command, cfg, p);
    governor_profile_current.held_cycles += (uint32_t)(DWT->CYCCNT - start);
    ++governor_profile_current.held;
    return result;
}

'''
governor = replace_once(governor, "predictive_governor_status_t predictive_governor_step(",
                        held_wrapper + "predictive_governor_status_t predictive_governor_step(")
(generated / "governor_generated.c").write_text(
    '#include "profile_preamble.h"\n' + governor + '\n#include "profile_epilogue.h"\n',
    encoding="utf-8",
)

benchmark = (project.parent / "pio_160" / "src" / "benchmark.c").read_text(encoding="utf-8")
benchmark = replace_once(benchmark, '#include "offline_pipeline.h"',
                         '#include "offline_pipeline.h"\n#include "governor_profile.h"')
benchmark = replace_once(benchmark, '#define BENCH_BUILD_ID "pio160_startup_v1"',
                         '#define BENCH_BUILD_ID "' + build_id + '"')
report = r'''
static int report_governor_profile(void)
{
    for (unsigned int i = 0; i < 3; ++i) {
        const governor_profile_totals_t *p = &governor_profile_totals[i];
        if (!send_text("P,") || !send_uint(i) || !send_char(',') ||
            !send_uint(p->calls) || !send_char(',') ||
            !send_uint(p->held) || !send_char(',') ||
            !send_uint(p->root_calls) || !send_char(',') ||
            !send_uint(p->root_iterations) || !send_char(',') ||
            !send_uint(p->exp_calls) || !send_char(',') ||
            !send_uint(p->log_calls) || !send_char(',') ||
            !send_uint(p->governor_cycles) || !send_char(',') ||
            !send_uint(p->max_governor_cycles) || !send_char(',') ||
            !send_uint(p->held_cycles) || !send_char(',') ||
            !send_uint(p->root_cycles) || !send_char(',') ||
            !send_uint(p->exp_cycles) || !send_char(',') ||
            !send_uint(p->log_cycles) || !send_text("\r\n")) return 0;
    }
    return 1;
}

'''
benchmark = replace_once(benchmark, "int main(void)\n{", report + "int main(void)\n{")
benchmark = replace_once(benchmark, "        uint32_t report_cycles = now() - start;",
                         "        if (ok) ok = report_governor_profile();\n"
                         "        uint32_t report_cycles = now() - start;")
(generated / "benchmark_generated.c").write_text(benchmark, encoding="utf-8")

modules = ("adaptive_pll", "fourier_scheduler", "actuator_compensation",
           "excitation_scaling", "fourier_command", "amplitude_regulator",
           "low_amplitude_protection")
sources = [
    (root / "validation" / "stage8b_v2", "offline_pipeline.c"),
    (project.parent / "v170_fault", "fault.c"),
    (device / "Source" / "Templates", "system_stm32g4xx.c"),
    (device / "Source" / "Templates" / "gcc", "startup_stm32g474xx.s"),
    (generated, "governor_generated.c"),
]
sources.extend((root / "lib" / name / "src", name + ".c") for name in modules)
include_dirs = [generated, project, project / "include", root / "validation" / "stage8b_v2",
                project.parent / "v170", device / "Include", cmsis / "Include",
                governor_directory]
include_dirs.extend(root / "lib" / name / "src" for name in modules)
env.Append(CPPPATH=[str(path) for path in include_dirs])
env.Append(LINKFLAGS=["-mfpu=fpv4-sp-d16", "-mfloat-abi=softfp",
                      "--specs=nano.specs", "--specs=nosys.specs",
                      "-Wl,-Map," + env.subst("$BUILD_DIR") + "/firmware.map"])
for index, (directory, filename) in enumerate(sources):
    if not (directory / filename).is_file():
        raise FileNotFoundError("Required profiling source is missing: " + str(directory / filename))
    env.BuildSources("$BUILD_DIR/profile_inputs/" + str(index), str(directory),
                     src_filter=["+<" + filename + ">"])
