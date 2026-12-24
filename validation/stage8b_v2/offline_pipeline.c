#include "offline_pipeline.h"
#include "actuator_compensation.h"
#include "excitation_scaling.h"
#include "fourier_command.h"
#include "fourier_scheduler.h"

#include <math.h>
#include <stddef.h>
#include <string.h>

#if OFFLINE_HIGH_PRECISION
typedef double local_real_t;
#else
typedef float local_real_t;
#endif

size_t offline_state_size(void)
{
    return sizeof(offline_state_t);
}

int offline_reset(offline_state_t *state)
{
    if (state == NULL) return 1;
    adaptive_pll_reset(&state->pll);
    if (amplitude_regulator_init(&state->regulator) != AMPLITUDE_REGULATOR_OK ||
        predictive_governor_init(&state->governor) != PREDICTIVE_GOVERNOR_OK ||
        low_amplitude_init(&state->protection) != LOW_AMPLITUDE_OK) return 2;
    return 0;
}

int offline_step(offline_state_t *state, const offline_input_t *input, offline_output_t *out)
{
    adaptive_pll_output_t pll;
    fourier_scheduler_output_t sched;
    actuator_compensation_input_t ci = {0};
    actuator_compensation_output_t co;
    excitation_scaling_input_t si = {0};
    excitation_scaling_output_t so;
    amplitude_regulator_input_t ri = {0};
    amplitude_regulator_output_t ro;
    fourier_command_input_t wi = {0};
    fourier_command_output_t wo;
    predictive_governor_input_t gi = {0};
    predictive_governor_output_t go;
    low_amplitude_input_t li = {0};
    low_amplitude_output_t lo;
    size_t i;
    const double ts = 0.005, radius = 6.366197723675814;
    const double speed = 20.0, accel = 314.15926535897927;
    const double tau_a = 0.02, tau_r = 0.0001, margin = 0.98;

    if (state == NULL || input == NULL || out == NULL) return 1;
    memset(out, 0, sizeof(*out));
    if (!isfinite(input->theta_rad) || !isfinite(input->target_deg) ||
        !isfinite(input->stroke_mm) || !isfinite((double)(pll_real_t)input->theta_rad) ||
        !isfinite((double)(local_real_t)input->stroke_mm) ||
        (input->mode != 0 && input->mode != 3 && input->mode != 5) ||
        (input->regulator_enabled != 0 && input->regulator_enabled != 1) ||
        (input->protection_enabled != 0 && input->protection_enabled != 1) ||
        (input->reset != 0 && input->reset != 1)) return 2;
    if (input->reset && offline_reset(state) != 0) return 3;
    pll = adaptive_pll_step(&state->pll, (pll_real_t)input->theta_rad);
    out->phase = pll.phi_rad; out->frequency = pll.omega_rad_s;
    out->valid = pll.valid; out->amplitude = pll.amplitude_rad;
    out->elapsed = pll.acquisition_elapsed_s;
    out->scheduler_status = fourier_scheduler_evaluate(
        out->amplitude, true, input->stroke_mm, input->mode, &sched);
    if (out->scheduler_status != FOURIER_SCHEDULER_OK &&
        out->scheduler_status != FOURIER_SCHEDULER_AMPLITUDE_CLAMPED &&
        out->scheduler_status != FOURIER_SCHEDULER_INVALID_MODE &&
        out->scheduler_status != FOURIER_SCHEDULER_ZERO_STROKE &&
        out->scheduler_status != FOURIER_SCHEDULER_INVALID_STROKE) return 4;
    for (i = 0; i < 5; ++i) {
        out->coefficients[i] = sched.coefficients_mm[i];
        ci.coefficients_mm[i] = (local_real_t)sched.coefficients_mm[i];
    }
    out->clamped = sched.amplitude_clamped;
    ci.frequency_rad_s = (local_real_t)out->frequency;
    ci.stroke_mm = (local_real_t)input->stroke_mm;
    ci.actuator_tau_s = (local_real_t)tau_a; ci.regularizer_tau_s = (local_real_t)tau_r;
    ci.mode = input->mode; ci.pll_valid = pll.valid; ci.coefficients_available = true;
    out->compensation_status = actuator_compensation_evaluate(&ci, &co);
    if (out->compensation_status > ACTUATOR_COMPENSATION_INVALID_STROKE) return 5;
    for (i = 0; i < 5; ++i) {
        out->real[i] = co.coefficients_m[i].real_m;
        out->imag[i] = co.coefficients_m[i].imag_m;
        si.coefficients_mm[i] = ci.coefficients_mm[i];
        si.compensated_real_m[i] = co.coefficients_m[i].real_m;
        si.compensated_imag_m[i] = co.coefficients_m[i].imag_m;
    }
    si.frequency_rad_s = ci.frequency_rad_s; si.stroke_mm = ci.stroke_mm;
    si.pulley_radius_mm = (local_real_t)radius; si.motor_speed_limit_rad_s = (local_real_t)speed;
    si.motor_acceleration_limit_rad_s2 = (local_real_t)accel;
    si.actuator_tau_s = ci.actuator_tau_s; si.regularizer_tau_s = ci.regularizer_tau_s;
    si.margin = (local_real_t)margin; si.mode = input->mode; si.pll_valid = pll.valid;
    si.coefficients_available = true; si.compensation_available = true;
    out->scaling_status = excitation_scaling_evaluate(&si, &so);
    if (out->scaling_status > EXCITATION_SCALING_INVALID_STROKE) return 6;
    out->scaling = so.gain;
    ri.amplitude_rad = out->amplitude; ri.target_deg = input->target_deg;
    ri.kp = 1.0 / (15.0 * 3.14159265358979323846 / 180.0);
    ri.ki = 0; ri.rate_limit_per_s = 1; ri.sample_time_s = ts;
    ri.enabled = input->regulator_enabled != 0; ri.valid = pll.valid;
    out->regulator_status = amplitude_regulator_step(&state->regulator, &ri, &ro);
    if (out->regulator_status != AMPLITUDE_REGULATOR_OK) return 7;
    out->error = ro.error_rad; out->requested = ro.requested; out->rho = ro.rho;
    out->combined = out->scaling * out->rho;
    for (i = 0; i < 5; ++i) {
        wi.real_m[i] = co.coefficients_m[i].real_m;
        wi.imag_m[i] = co.coefficients_m[i].imag_m;
    }
    wi.amplitude_rad = (local_real_t)out->amplitude;
    wi.phase_rad = (local_real_t)out->phase;
    wi.frequency_rad_s = (local_real_t)out->frequency;
    wi.elapsed_s = (local_real_t)out->elapsed;
    wi.excitation_gain = (local_real_t)out->combined;
    wi.stroke_mm = (local_real_t)input->stroke_mm; wi.ramp_time_s = 1;
    wi.mode = input->mode; wi.pll_valid = pll.valid;
    wi.coefficients_available = true; wi.gain_available = true;
    out->waveform_status = fourier_command_evaluate(&wi, &wo);
    if (out->waveform_status > FOURIER_COMMAND_INVALID_ESTIMATE) return 8;
    out->raw = wo.raw_m; out->ramp = wo.ramp;
    gi.raw_m = out->raw; gi.stroke_mm = input->stroke_mm; gi.pulley_radius_mm = radius;
    gi.motor_speed_limit_rad_s = speed; gi.motor_acceleration_limit_rad_s2 = accel;
    gi.actuator_tau_s = tau_a; gi.regularizer_tau_s = tau_r; gi.sample_time_s = ts;
    gi.ramp_time_s = 1; gi.margin = margin; gi.mode = input->mode; gi.raw_available = true;
    out->governor_status = predictive_governor_step(&state->governor, &gi, &go);
    if (out->governor_status != PREDICTIVE_GOVERNOR_OK) return 9;
    out->command = go.command_mm; out->lambda = go.lambda; out->peak_stroke = go.peak_stroke_mm;
    out->peak_speed = go.peak_motor_speed_rad_s; out->peak_accel = go.peak_acceleration_m_s2;
    out->fallback = go.fallback_feasible;
    li.theta_rad = input->theta_rad; li.threshold_rad = 3.0 * 3.14159265358979323846 / 180.0;
    li.sample_time_s = ts; li.confirmation_s = 1; li.enabled = input->protection_enabled != 0;
    out->protection_status = low_amplitude_step(&state->protection, &li, &lo);
    if (out->protection_status != LOW_AMPLITUDE_OK) return 10;
    out->stop = lo.stop; out->dwell = lo.low_time_s;
    return 0;
}
