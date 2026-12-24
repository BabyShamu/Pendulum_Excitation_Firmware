from pathlib import Path

Import("env")

project = Path(env.subst("$PROJECT_DIR"))
root = project.parents[2]
framework = Path(env.subst("$PROJECT_PACKAGES_DIR")) / "framework-stm32cubeg4"
cmsis = framework / "Drivers" / "CMSIS"
device = cmsis / "Device" / "ST" / "STM32G4xx"
modules = (
    "adaptive_pll",
    "fourier_scheduler",
    "actuator_compensation",
    "excitation_scaling",
    "fourier_command",
    "predictive_governor",
    "amplitude_regulator",
    "low_amplitude_protection",
)

sources = [
    (root / "validation" / "stage8b_v2", "offline_pipeline.c"),
    (project.parent / "v170_fault", "fault.c"),
    (device / "Source" / "Templates", "system_stm32g4xx.c"),
    (device / "Source" / "Templates" / "gcc", "startup_stm32g474xx.s"),
]
sources.extend((root / "lib" / name / "src", name + ".c") for name in modules)

include_dirs = [root / "validation" / "stage8b_v2", project.parent / "v170",
                device / "Include", cmsis / "Include"]
include_dirs.extend(root / "lib" / name / "src" for name in modules)
env.Append(CPPPATH=[str(path) for path in include_dirs])
env.Append(LINKFLAGS=["-mfpu=fpv4-sp-d16", "-mfloat-abi=softfp",
                      "--specs=nano.specs", "--specs=nosys.specs"])

for index, (directory, filename) in enumerate(sources):
    if not (directory / filename).is_file():
        raise FileNotFoundError("Required benchmark source is missing: " + str(directory / filename))
    env.BuildSources("$BUILD_DIR/benchmark_inputs/" + str(index), str(directory),
                     src_filter=["+<" + filename + ">"])
