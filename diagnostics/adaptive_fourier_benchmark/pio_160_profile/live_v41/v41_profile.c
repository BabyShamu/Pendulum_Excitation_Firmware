#include "v41_profile.h"
#include "actuator_compensation.h"
#include "amplitude_regulator.h"
#include "diag_pll_integration.h"
#include "excitation_scaling.h"
#include "fourier_command.h"
#include "fourier_scheduler.h"
#include "low_amplitude_protection.h"
#include "stm32g474xx.h"
#include <string.h>

static bool enabled;
static v41_component_stats_t stats[V41_COMPONENT_COUNT];

void v41_profile_reset(void) { memset(stats, 0, sizeof(stats)); enabled = false; }
void v41_profile_enable(bool value) { enabled = value; }
const v41_component_stats_t *v41_profile_get(unsigned index) { return &stats[index]; }

static void record(unsigned index, uint32_t started)
{
    uint32_t elapsed = DWT->CYCCNT - started;
    v41_component_stats_t *s = &stats[index];
    s->sum += elapsed;
    if (elapsed > s->maximum) s->maximum = elapsed;
    ++s->count;
}

diag_pll_result_t __real_diag_pll_update(diag_pll_state_t *, const diag_pll_input_t *);
diag_pll_result_t __wrap_diag_pll_update(diag_pll_state_t *s, const diag_pll_input_t *i)
{
    if (!enabled) return __real_diag_pll_update(s, i);
    uint32_t t = DWT->CYCCNT;
    diag_pll_result_t r = __real_diag_pll_update(s, i);
    record(V41_PLL_ADAPTER, t); return r;
}

adaptive_pll_output_t __real_v4_diagnostic_pll_step(adaptive_pll_state_t *, pll_real_t);
adaptive_pll_output_t __wrap_v4_diagnostic_pll_step(adaptive_pll_state_t *s, pll_real_t x)
{
    if (!enabled) return __real_v4_diagnostic_pll_step(s, x);
    uint32_t t = DWT->CYCCNT;
    adaptive_pll_output_t r = __real_v4_diagnostic_pll_step(s, x);
    record(V41_PLL_BRIDGE, t); return r;
}

fourier_scheduler_status_t __real_fourier_scheduler_evaluate(double, bool, double, int, fourier_scheduler_output_t *);
fourier_scheduler_status_t __wrap_fourier_scheduler_evaluate(double a, bool v, double z, int m, fourier_scheduler_output_t *o)
{
    if (!enabled) return __real_fourier_scheduler_evaluate(a, v, z, m, o);
    uint32_t t = DWT->CYCCNT;
    fourier_scheduler_status_t r = __real_fourier_scheduler_evaluate(a, v, z, m, o);
    record(V41_SCHEDULER, t); return r;
}

actuator_compensation_status_t __real_actuator_compensation_evaluate(const actuator_compensation_input_t *, actuator_compensation_output_t *);
actuator_compensation_status_t __wrap_actuator_compensation_evaluate(const actuator_compensation_input_t *i, actuator_compensation_output_t *o)
{
    if (!enabled) return __real_actuator_compensation_evaluate(i, o);
    uint32_t t = DWT->CYCCNT;
    actuator_compensation_status_t r = __real_actuator_compensation_evaluate(i, o);
    record(V41_COMPENSATION, t); return r;
}

excitation_scaling_status_t __real_excitation_scaling_evaluate(const excitation_scaling_input_t *, excitation_scaling_output_t *);
excitation_scaling_status_t __wrap_excitation_scaling_evaluate(const excitation_scaling_input_t *i, excitation_scaling_output_t *o)
{
    if (!enabled) return __real_excitation_scaling_evaluate(i, o);
    uint32_t t = DWT->CYCCNT;
    excitation_scaling_status_t r = __real_excitation_scaling_evaluate(i, o);
    record(V41_SCALING, t); return r;
}

amplitude_regulator_status_t __real_amplitude_regulator_step(amplitude_regulator_state_t *, const amplitude_regulator_input_t *, amplitude_regulator_output_t *);
amplitude_regulator_status_t __wrap_amplitude_regulator_step(amplitude_regulator_state_t *s, const amplitude_regulator_input_t *i, amplitude_regulator_output_t *o)
{
    if (!enabled) return __real_amplitude_regulator_step(s, i, o);
    uint32_t t = DWT->CYCCNT;
    amplitude_regulator_status_t r = __real_amplitude_regulator_step(s, i, o);
    record(V41_REGULATOR, t); return r;
}

fourier_command_status_t __real_fourier_command_evaluate(const fourier_command_input_t *, fourier_command_output_t *);
fourier_command_status_t __wrap_fourier_command_evaluate(const fourier_command_input_t *i, fourier_command_output_t *o)
{
    if (!enabled) return __real_fourier_command_evaluate(i, o);
    uint32_t t = DWT->CYCCNT;
    fourier_command_status_t r = __real_fourier_command_evaluate(i, o);
    record(V41_WAVEFORM, t); return r;
}

low_amplitude_status_t __real_low_amplitude_step(low_amplitude_state_t *, const low_amplitude_input_t *, low_amplitude_output_t *);
low_amplitude_status_t __wrap_low_amplitude_step(low_amplitude_state_t *s, const low_amplitude_input_t *i, low_amplitude_output_t *o)
{
    if (!enabled) return __real_low_amplitude_step(s, i, o);
    uint32_t t = DWT->CYCCNT;
    low_amplitude_status_t r = __real_low_amplitude_step(s, i, o);
    record(V41_PROTECTION, t); return r;
}
