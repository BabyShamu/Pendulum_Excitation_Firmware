from pathlib import Path
import importlib.util

Import("env")

project = Path(env.subst("$PROJECT_DIR"))
root = project.parents[2]
live = project / "live_v4"
passive = root / "diagnostics" / "adaptive_pll_passive"
modules = ("adaptive_pll", "fourier_scheduler", "actuator_compensation",
           "excitation_scaling", "fourier_command", "amplitude_regulator",
           "low_amplitude_protection")
includes = [live, passive / "include", root / "validation" / "stage8b_v2",
            root / "lib" / "predictive_governor" / "src", project.parent / "v170"]
includes.extend(root / "lib" / name / "src" for name in modules)
v41 = env.subst("$PIOENV") == "adaptive_fourier_live_160_v4_1_softfp"
if v41:
    includes.append(project / "live_v41")
env.Append(CPPPATH=[str(p) for p in includes])
env.Append(LINKFLAGS=["-Wl,-Map," + env.subst("$BUILD_DIR") + "/firmware.map"])
sources = [
    (live, "main.c"), (live, "pipeline.c"), (live, "pll_bridge.c"), (live, "model.c"),
    (root / "validation" / "stage8c", "v4_diagnostic_bypass.c"),
]
sources.extend((passive / "src", name + ".c") for name in
               ("diag_sensor", "diag_scheduler", "diag_timebase", "diag_tx_queue", "diag_protocol",
                "diag_tx_stats", "diag_pll_integration"))
sources.extend((root / "lib" / name / "src", name + ".c") for name in modules)
if v41:
    spec = importlib.util.spec_from_file_location("v41_generate", project / "v41_generate.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    generated = Path(env.subst("$BUILD_DIR")) / "v41_generated"
    generated.mkdir(parents=True, exist_ok=True)
    (generated / "main.c").write_text(
        generator.firmware_source((live / "main.c").read_text()), encoding="utf-8")
    (generated / "excitation_scaling.c").write_text(
        generator.scaling_source((root / "lib" / "excitation_scaling" / "src" /
                                  "excitation_scaling.c").read_text()), encoding="utf-8")
    sources[0] = (generated, "main.c")
    sources = [(generated, filename) if filename == "excitation_scaling.c" else (directory, filename)
               for directory, filename in sources]
    sources.append((project / "live_v41", "v41_profile.c"))
for index, (directory, filename) in enumerate(sources):
    if not (directory / filename).is_file():
        raise FileNotFoundError("Missing live diagnostic source: " + str(directory / filename))
    env.BuildSources("$BUILD_DIR/live_inputs/" + str(index), str(directory),
                     src_filter=["+<" + filename + ">"])
