"""Generate isolated V4.1 sources from the unchanged V4 and scaling sources."""


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise RuntimeError("Unexpected source shape: " + before)
    return text.replace(before, after)


def scaling_source(original):
    init = r'''
static float v41_sine[129][EXCITATION_SCALING_HARMONICS];
static float v41_cosine[129][EXCITATION_SCALING_HARMONICS];
static bool v41_ready;

int v41_scaling_table_init(void)
{
    static const float n[EXCITATION_SCALING_HARMONICS] =
        {1.0f, 3.0f, 5.0f, 7.0f, 9.0f};
    const float pi = 3.14159265358979323846f;
    v41_ready = false;
    for (unsigned int j = 0U; j <= 128U; ++j) {
        const float p = (((float)j * 2.0f) * pi) / 256.0f;
        for (size_t i = 0U; i < EXCITATION_SCALING_HARMONICS; ++i) {
            v41_sine[j][i] = sinf(p * n[i]);
            v41_cosine[j][i] = cosf(p * n[i]);
            if (!isfinite(v41_sine[j][i]) || !isfinite(v41_cosine[j][i]))
                return 1;
        }
    }
    v41_ready = true;
    return 0;
}

'''
    if "v41_scaling_table_init" not in original:
        original = replace_once(
            original, "excitation_scaling_status_t excitation_scaling_evaluate(",
            init + "excitation_scaling_status_t excitation_scaling_evaluate(")
    original = replace_once(
        original, "    for (j = 0U; j <= 128U; ++j)\n",
        "    if (!v41_ready) return EXCITATION_SCALING_NUMERICAL_OVERFLOW;\n"
        "    for (j = 0U; j <= 128U; ++j)\n")
    old_loop = ("        const float p = (((float)j * 2.0f) * pi) / 256.0f;\n"
                "        float sums")
    if old_loop in original:
        original = replace_once(original, old_loop, "        float sums")
    old_trig = ("            const float sn = sinf(p * n[i]);\n"
                "            const float cn = cosf(p * n[i]);")
    if old_trig in original:
        original = replace_once(
            original, old_trig,
            "            const float sn = v41_sine[j][i];\n"
            "            const float cn = v41_cosine[j][i];")
    auto_init = (r'''    if (!v41_ready)
    {
        if (excitation_scaling_lut_init() != 0)
        {
            return EXCITATION_SCALING_NUMERICAL_OVERFLOW;
        }
    }
''')
    if auto_init in original:
        original = replace_once(original, auto_init, "")
    return original


def firmware_source(original):
    original = replace_once(
        original, '#define BUILD_ID "adaptive_fourier_live_160_v4"',
        '#define BUILD_ID "adaptive_fourier_live_160_v4_1_lut"')
    original = replace_once(
        original, '#include "workload.h"',
        '#include "workload.h"\n#include "v41_profile.h"')
    report = r'''
static void report_components(void)
{
    for (unsigned i = 0; i < V41_COMPONENT_COUNT; ++i) {
        const v41_component_stats_t *s = v41_profile_get(i);
        send_line("CP,%u,%lu,%lu,%08lX%08lX\r\n", i,
                  (unsigned long)s->count, (unsigned long)s->maximum,
                  (unsigned long)(s->sum >> 32), (unsigned long)s->sum);
    }
    send_line("CPEND,%lu,%lu,%lu\r\n", (unsigned long)tx.drops.dropped_frames,
              (unsigned long)uart_errors, (unsigned long)overflows);
}

'''
    original = replace_once(original, "static int hardware_init(void)\n{",
                            report + "static int hardware_init(void)\n{")
    original = replace_once(
        original, "    mode = new_mode; sample_limit = count; attempts = slots = sensor_faults = controller_errors = 0;",
        "    v41_profile_reset();\n"
        "    mode = new_mode; sample_limit = count; attempts = slots = sensor_faults = controller_errors = 0;")
    original = replace_once(original, "    mode = 0;\n}\n\nstatic void live_sample",
                            "    report_components();\n    mode = 0;\n}\n\nstatic void live_sample")
    original = replace_once(original, "    estimate = diag_pll_update(&pll, &input);",
                            "    v41_profile_enable(true);\n"
                            "    estimate = diag_pll_update(&pll, &input);")
    original = replace_once(original, "    record(&computation, DWT->CYCCNT - t);",
                            "    v41_profile_enable(false);\n"
                            "    record(&computation, DWT->CYCCNT - t);")
    original = replace_once(original, "    v4_model_reset();\n",
                            "    v4_model_reset();\n    v41_profile_reset();\n")
    original = replace_once(original, "        rc = (uint32_t)offline_step(&controller, &in, &out);",
                            "        v41_profile_enable(true);\n"
                            "        rc = (uint32_t)offline_step(&controller, &in, &out);\n"
                            "        v41_profile_enable(false);")
    original = replace_once(original, '    send_line("STACK,%lu\\r\\n", (unsigned long)stack_used());',
                            '    send_line("STACK,%lu\\r\\n", (unsigned long)stack_used());\n'
                            '    report_components();')
    original = replace_once(
        original, '    send_line("INIT,%s,160000000,115200,5000,NONACTUATING\\r\\n", BUILD_ID);',
        '    send_line("INIT,%s,160000000,115200,5000,NONACTUATING\\r\\n", BUILD_ID);\n'
        '    uint32_t lut_start = DWT->CYCCNT;\n'
        '    int lut_status = v41_scaling_table_init();\n'
        '    send_line("LUT,%d,%lu\\r\\n", lut_status, (unsigned long)(DWT->CYCCNT - lut_start));\n'
        '    if (lut_status) { for (;;) { tx_kick(); } }')
    return original
