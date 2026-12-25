#include "practical_adaptive_fourier.h"

#include "actuator_compensation.h"
#include "excitation_scaling.h"
#include "fourier_command.h"
#include "fourier_scheduler.h"
#include "diag_protocol.h"

#include <math.h>
#include <stdatomic.h>
#include <string.h>

static const practical_af_config_t practical_af_default_config = {
    .mode = 5,
    .target_deg = 40.0,
    .stroke_mm = 7.5f,
    .duration_ms = 15000U,
    .regulator_enabled = true,
    .protection_enabled = true,
    .shadow_mode = true,
    .kp = 1.0f / (15.0f * 3.14159265358979323846f / 180.0f),
    .ki = 0.0f,
    .motor_speed_limit_rad_s = 20.0f,
    .motor_acceleration_limit_m_s2 = 2.0f,
    .pulley_radius_mm = 6.366197723675814f,
    .margin = 0.98f
};

int practical_af_reset(practical_af_state_t *state)
{
    if (state == NULL)
    {
        return 1;
    }
    memset(state, 0, sizeof(*state));
    state->config = practical_af_default_config;
    diag_pll_reset(&state->pll, DIAG_TIMING_TOLERANCE_US);
    if (amplitude_regulator_init(&state->regulator) != AMPLITUDE_REGULATOR_OK ||
        low_amplitude_init(&state->protection) != LOW_AMPLITUDE_OK)
    {
        state->lifecycle = PRACTICAL_AF_FAULTED;
        return 2;
    }
    state->lifecycle = PRACTICAL_AF_IDLE;
    state->motion_authorized = false;
    state->lut_ready = excitation_scaling_lut_ready() != 0;
    return 0;
}

int practical_af_init(practical_af_state_t *state)
{
    if (state == NULL)
    {
        return 1;
    }
    if (excitation_scaling_lut_init() != 0)
    {
        practical_af_reset(state);
        state->lifecycle = PRACTICAL_AF_FAULTED;
        return 2;
    }
    if (practical_af_reset(state) != 0)
    {
        return 3;
    }
    state->lut_ready = true;
    state->lifecycle = PRACTICAL_AF_IDLE;
    return 0;
}

int practical_af_set_config(practical_af_state_t *state,
                            const practical_af_config_t *config)
{
    if (state == NULL || config == NULL)
    {
        return 1;
    }
    if ((config->mode != 3 && config->mode != 5) ||
        !isfinite(config->target_deg) || config->target_deg <= 0.0 ||
        config->target_deg > 90.0 ||
        !isfinite(config->stroke_mm) || config->stroke_mm <= 0.0f ||
        config->stroke_mm > 30.0f ||
        config->duration_ms < 15000U || config->duration_ms > 60000U ||
        config->kp < 0.0f || !isfinite(config->kp) ||
        config->ki < 0.0f || !isfinite(config->ki) ||
        config->motor_speed_limit_rad_s <= 0.0f ||
        config->motor_acceleration_limit_m_s2 <= 0.0f ||
        config->pulley_radius_mm <= 0.0f ||
        config->margin <= 0.0f || config->margin > 1.0f)
    {
        return 2;
    }
    if (state->lifecycle == PRACTICAL_AF_WAITING_FOR_MOTION ||
        state->lifecycle == PRACTICAL_AF_ACQUIRING_PLL ||
        state->lifecycle == PRACTICAL_AF_READY ||
        state->lifecycle == PRACTICAL_AF_ARMED_SHADOW)
    {
        return 3;
    }
    state->config = *config;
    return 0;
}

int practical_af_set_shadow_mode(practical_af_state_t *state, bool enabled)
{
    if (state == NULL || (state->lifecycle >= PRACTICAL_AF_WAITING_FOR_MOTION &&
                          state->lifecycle <= PRACTICAL_AF_ARMED_SHADOW))
    {
        return 1;
    }
    state->config.shadow_mode = enabled;
    return 0;
}

int practical_af_start(practical_af_state_t *state, uint32_t now_ms)
{
    if (state == NULL)
    {
        return 1;
    }
    if (state->lifecycle != PRACTICAL_AF_IDLE &&
        state->lifecycle != PRACTICAL_AF_NORMAL_TERMINATION)
    {
        return 4;
    }
    if (!state->lut_ready)
    {
        state->lifecycle = PRACTICAL_AF_FAULTED;
        return 2;
    }
    if (!state->config.shadow_mode)
    {
        state->lifecycle = PRACTICAL_AF_INHIBITED;
        return 3;
    }
    diag_pll_reset(&state->pll, DIAG_TIMING_TOLERANCE_US);
    (void)amplitude_regulator_init(&state->regulator);
    (void)low_amplitude_init(&state->protection);
    state->schedule_index = 0U;
    state->attempt_index = 0U;
    state->scheduled_time_us = 0U;
    state->start_ms = now_ms;
    state->motion_authorized = false;
    state->protection_stop = false;
    state->measurement_valid = false;
    state->pll_valid = false;
    state->phase_rad = state->frequency_rad_s = state->amplitude_rad = 0.0;
    state->scaling = state->rho = state->raw_fourier_m = 0.0f;
    state->motion_authorized_m = 0.0f;
    state->fault_status = ADAPTIVE_PLL_INPUT_ACCEPTED;
    state->missed_deadlines = 0U;
    state->sensor_rejections = 0U;
    state->prearm_read_failures = state->prearm_failure_streak = 0U;
    state->prearm_read_recoveries = state->prearm_relocks = 0U;
    state->prearm_limit_faults = 0U;
    state->prearm_relocking = false;
    state->timing_rejections = 0U;
    state->controller_errors = 0U;
    state->valid_pll_samples = 0U;
    state->lifecycle = PRACTICAL_AF_WAITING_FOR_MOTION;
    return 0;
}

int practical_af_arm_shadow(practical_af_state_t *state, uint32_t now_ms)
{
    if (state == NULL)
    {
        return 1;
    }
    if (!state->lut_ready || !state->config.shadow_mode)
    {
        state->lifecycle = PRACTICAL_AF_INHIBITED;
        return 2;
    }
    if (state->lifecycle != PRACTICAL_AF_READY || !state->pll_valid ||
        !state->measurement_valid || state->protection_stop)
    {
        return 3;
    }
    state->protection_stop = false;
    state->motion_authorized = false;
    state->start_ms = now_ms;
    state->lifecycle = PRACTICAL_AF_ARMED_SHADOW;
    return 0;
}

void practical_af_stop(practical_af_state_t *state)
{
    if (state == NULL)
    {
        return;
    }
    state->motion_authorized = false;
    state->raw_fourier_m = 0.0f;
    state->scaling = 0.0f;
    state->rho = 0.0f;
    state->motion_authorized_m = 0.0f;
    if (state->lifecycle != PRACTICAL_AF_FAULTED &&
        state->lifecycle != PRACTICAL_AF_INHIBITED)
    {
        state->lifecycle = PRACTICAL_AF_NORMAL_TERMINATION;
    }
}

void practical_af_fault(practical_af_state_t *state, adaptive_pll_input_status_t reason)
{
    if (state != NULL)
    {
        state->fault_status = reason;
        atomic_signal_fence(memory_order_release);
        state->lifecycle = PRACTICAL_AF_FAULTED;
        state->motion_authorized = false;
        state->motion_authorized_m = 0.0f;
        state->raw_fourier_m = 0.0f;
        state->measurement_valid = false;
        state->pll_valid = false;
        diag_pll_reset(&state->pll, DIAG_TIMING_TOLERANCE_US);
    }
}

int practical_af_rearm(practical_af_state_t *state)
{
    if (state == NULL || (state->lifecycle != PRACTICAL_AF_FAULTED &&
                          state->lifecycle != PRACTICAL_AF_INHIBITED &&
                          state->lifecycle != PRACTICAL_AF_NORMAL_TERMINATION))
        return 1;
    (void)low_amplitude_init(&state->protection);
    state->protection_stop = false;
    state->motion_authorized = false;
    state->lifecycle = PRACTICAL_AF_IDLE;
    return 0;
}

practical_af_output_t practical_af_step(practical_af_state_t *state,
                                        const practical_af_sample_t *sample)
{
    practical_af_output_t output = {0};
    diag_pll_input_t pll_input = {0};
    diag_pll_result_t pll_output;
    fourier_scheduler_output_t scheduler_output = {0};
    actuator_compensation_input_t compensation_input = {0};
    actuator_compensation_output_t compensation_output = {0};
    excitation_scaling_input_t scaling_input = {0};
    excitation_scaling_output_t scaling_output = {0};
    amplitude_regulator_input_t regulator_input = {0};
    amplitude_regulator_output_t regulator_output = {0};
    fourier_command_input_t command_input = {0};
    fourier_command_output_t command_output = {0};
    low_amplitude_input_t protection_input = {0};
    low_amplitude_output_t protection_output = {0};
    fourier_scheduler_status_t scheduler_status;
    actuator_compensation_status_t compensation_status;
    excitation_scaling_status_t scaling_status;
    fourier_command_status_t command_status;
    size_t i;

    if (state == NULL)
    {
        return output;
    }
    output.lifecycle = state->lifecycle;
    if (state->lifecycle == PRACTICAL_AF_IDLE ||
        state->lifecycle == PRACTICAL_AF_NORMAL_TERMINATION ||
        state->lifecycle == PRACTICAL_AF_INHIBITED ||
        state->lifecycle == PRACTICAL_AF_FAULTED)
    {
        state->raw_fourier_m = 0.0f;
        state->motion_authorized_m = 0.0f;
        return output;
    }

    if (sample != NULL &&
        (uint32_t)(sample->now_ms - state->start_ms) >= state->config.duration_ms &&
        state->lifecycle == PRACTICAL_AF_ARMED_SHADOW)
    {
        practical_af_stop(state);
        output.controller_updated = false;
        output.lifecycle = state->lifecycle;
        return output;
    }

    if (sample != NULL)
    {
        state->schedule_index = sample->schedule_index;
        state->attempt_index = sample->attempt_index;
        state->scheduled_time_us = sample->scheduled_time_us;
        pll_input.attempted = true;
        pll_input.sensor_read_succeeded = sample->sensor_read_succeeded;
        pll_input.measurement_valid = sample->theta_valid;
        pll_input.zero_reference_valid = sample->zero_reference_valid;
        pll_input.session_index = 0U;
        pll_input.schedule_index = sample->schedule_index;
        pll_input.attempt_index = sample->attempt_index;
        pll_input.scheduled_time_us = sample->scheduled_time_us;
        pll_input.actual_time_us = sample->measured_time_us;
        pll_input.theta_rad = sample->theta_rad;
    }
    if (sample == NULL || !sample->measurement_fresh || !sample->timing_accepted)
    {
        state->timing_rejections++;
        practical_af_fault(state, ADAPTIVE_PLL_INPUT_TIMING_REJECTED);
        output.lifecycle = state->lifecycle;
        return output;
    }

    pll_output = diag_pll_update(&state->pll, &pll_input);
    state->measurement_valid = pll_output.accepted;
    state->pll_valid = pll_output.estimate.valid;
    state->phase_rad = pll_output.estimate.phi_rad;
    state->frequency_rad_s = pll_output.estimate.omega_rad_s;
    state->amplitude_rad = pll_output.estimate.amplitude_rad;

    if (!pll_output.accepted)
    {
        if (!pll_output.timing_accepted ||
            pll_output.status == ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY ||
            pll_output.status == ADAPTIVE_PLL_INPUT_TIMESTAMP_DISCONTINUITY ||
            pll_output.status == ADAPTIVE_PLL_INPUT_ATTEMPT_DISCONTINUITY)
            state->timing_rejections++;
        else
            state->sensor_rejections++;
        /* The PLL adapter has reset its estimator. Preserve the outer
         * scheduler history to catch jitter/gaps even across failed reads.
         * Retry only on the next 5 ms slot, never with a cached angle. */
        if (pll_output.status == ADAPTIVE_PLL_INPUT_SENSOR_FAILURE &&
            pll_output.timing_accepted && sample->transport_failure &&
            !sample->sensor_read_succeeded && !sample->theta_valid &&
            sample->zero_reference_valid && !state->protection_stop &&
            (state->lifecycle == PRACTICAL_AF_WAITING_FOR_MOTION ||
             state->lifecycle == PRACTICAL_AF_ACQUIRING_PLL ||
             state->lifecycle == PRACTICAL_AF_READY))
        {
            state->prearm_read_failures++;
            state->prearm_failure_streak++;
            if (state->prearm_failure_streak <= 2U && state->prearm_read_failures <= 3U)
            {
                state->prearm_relocking = true;
                state->measurement_valid = state->pll_valid = false;
                state->motion_authorized = false;
                state->phase_rad = state->frequency_rad_s = state->amplitude_rad = 0.0;
                state->raw_fourier_m = state->motion_authorized_m = 0.0f;
                state->scaling = state->rho = 0.0f;
                state->lifecycle = PRACTICAL_AF_ACQUIRING_PLL;
                output.lifecycle = state->lifecycle;
                return output;
            }
            state->prearm_limit_faults++;
        }
        practical_af_fault(state, pll_output.status);
        output.controller_updated = true;
        output.lifecycle = state->lifecycle;
        return output;
    }

    if (state->prearm_failure_streak != 0U)
    {
        state->prearm_read_recoveries++;
        state->prearm_failure_streak = 0U;
    }
    if (state->prearm_relocking && pll_output.estimate.valid)
    {
        state->prearm_relocks++;
        state->prearm_relocking = false;
    }
    if (!pll_output.estimate.valid)
    {
        if (state->lifecycle == PRACTICAL_AF_READY ||
            state->lifecycle == PRACTICAL_AF_ARMED_SHADOW)
        {
            practical_af_fault(state, ADAPTIVE_PLL_INPUT_REJECTED);
            output.lifecycle = state->lifecycle;
            return output;
        }
        state->lifecycle = PRACTICAL_AF_ACQUIRING_PLL;
    }
    else if (state->lifecycle == PRACTICAL_AF_WAITING_FOR_MOTION ||
             state->lifecycle == PRACTICAL_AF_ACQUIRING_PLL)
    {
        state->lifecycle = PRACTICAL_AF_READY;
    }
    if (pll_output.estimate.valid)
        state->valid_pll_samples++;

    scheduler_status = fourier_scheduler_evaluate(state->amplitude_rad, true,
                                                   state->config.stroke_mm,
                                                   state->config.mode, &scheduler_output);
    if (scheduler_status != FOURIER_SCHEDULER_OK &&
        scheduler_status != FOURIER_SCHEDULER_AMPLITUDE_CLAMPED)
        goto controller_failure;
    for (i = 0U; i < 5U; ++i)
    {
        compensation_input.coefficients_mm[i] = (float)scheduler_output.coefficients_mm[i];
    }
    compensation_input.frequency_rad_s = (float)state->frequency_rad_s;
    compensation_input.stroke_mm = state->config.stroke_mm;
    compensation_input.actuator_tau_s = 0.02f;
    compensation_input.regularizer_tau_s = 0.0001f;
    compensation_input.mode = state->config.mode;
    compensation_input.pll_valid = pll_output.estimate.valid;
    compensation_input.coefficients_available = true;

    compensation_status = actuator_compensation_evaluate(&compensation_input, &compensation_output);
    if (compensation_status != ACTUATOR_COMPENSATION_OK &&
        compensation_status != ACTUATOR_COMPENSATION_PLL_INVALID)
        goto controller_failure;
    for (i = 0U; i < 5U; ++i)
    {
        scaling_input.coefficients_mm[i] = compensation_input.coefficients_mm[i];
        scaling_input.compensated_real_m[i] = compensation_output.coefficients_m[i].real_m;
        scaling_input.compensated_imag_m[i] = compensation_output.coefficients_m[i].imag_m;
        command_input.real_m[i] = compensation_output.coefficients_m[i].real_m;
        command_input.imag_m[i] = compensation_output.coefficients_m[i].imag_m;
    }
    scaling_input.frequency_rad_s = (float)state->frequency_rad_s;
    scaling_input.stroke_mm = state->config.stroke_mm;
    scaling_input.pulley_radius_mm = state->config.pulley_radius_mm;
    scaling_input.motor_speed_limit_rad_s = state->config.motor_speed_limit_rad_s;
    scaling_input.motor_acceleration_limit_rad_s2 =
        state->config.motor_acceleration_limit_m_s2 * 1000.0f /
        state->config.pulley_radius_mm;
    scaling_input.actuator_tau_s = 0.02f;
    scaling_input.regularizer_tau_s = 0.0001f;
    scaling_input.margin = state->config.margin;
    scaling_input.mode = state->config.mode;
    scaling_input.pll_valid = pll_output.estimate.valid;
    scaling_input.coefficients_available = true;
    scaling_input.compensation_available = true;
    scaling_status = excitation_scaling_evaluate(&scaling_input, &scaling_output);
    if (scaling_status != EXCITATION_SCALING_OK &&
        scaling_status != EXCITATION_SCALING_PLL_INVALID)
        goto controller_failure;
    state->scaling = scaling_output.gain;

    regulator_input.amplitude_rad = state->amplitude_rad;
    regulator_input.target_deg = state->config.target_deg;
    regulator_input.kp = state->config.kp;
    regulator_input.ki = state->config.ki;
    regulator_input.rate_limit_per_s = 1.0;
    regulator_input.sample_time_s = 0.005;
    regulator_input.enabled = state->config.regulator_enabled;
    regulator_input.valid = pll_output.estimate.valid;
    if (amplitude_regulator_step(&state->regulator, &regulator_input,
                                 &regulator_output) == AMPLITUDE_REGULATOR_OK)
    {
        state->rho = (float)regulator_output.rho;
    }
    else
    {
        goto controller_failure;
    }

    command_input.amplitude_rad = (float)state->amplitude_rad;
    command_input.phase_rad = (float)state->phase_rad;
    command_input.frequency_rad_s = (float)state->frequency_rad_s;
    command_input.elapsed_s = (float)pll_output.estimate.acquisition_elapsed_s;
    command_input.excitation_gain = state->scaling * state->rho;
    command_input.stroke_mm = state->config.stroke_mm;
    command_input.ramp_time_s = 1.0f;
    command_input.mode = state->config.mode;
    command_input.pll_valid = pll_output.estimate.valid;
    command_input.coefficients_available = true;
    command_input.gain_available = true;
    command_status = fourier_command_evaluate(&command_input, &command_output);
    if (command_status != FOURIER_COMMAND_OK && command_status != FOURIER_COMMAND_PLL_INVALID)
        goto controller_failure;
    state->raw_fourier_m = command_output.raw_m;

    if (state->lifecycle == PRACTICAL_AF_ARMED_SHADOW)
    {
        protection_input.theta_rad = sample != NULL ? (double)sample->theta_rad : 0.0;
        protection_input.threshold_rad = 3.0 * 3.14159265358979323846 / 180.0;
        protection_input.sample_time_s = 0.005;
        protection_input.confirmation_s = 1.0;
        protection_input.enabled = state->config.protection_enabled;
        if (low_amplitude_step(&state->protection, &protection_input,
                               &protection_output) == LOW_AMPLITUDE_OK)
        {
            state->protection_stop = protection_output.stop;
        }
        else
        {
            goto controller_failure;
        }
        if (state->protection_stop)
        {
            state->lifecycle = PRACTICAL_AF_INHIBITED;
            state->raw_fourier_m = 0.0f;
        }
    }

    state->motion_authorized = false;
    state->motion_authorized_m = 0.0f;
    output.controller_updated = true;
    output.pll_valid = pll_output.estimate.valid;
    output.protection_stop = state->protection_stop;
    output.motion_authorized = false;
    output.raw_fourier_m = state->raw_fourier_m;
    output.motion_authorized_m = 0.0f;
    output.lifecycle = state->lifecycle;
    return output;

controller_failure:
    state->controller_errors++;
    practical_af_fault(state, ADAPTIVE_PLL_INPUT_REJECTED);
    output.lifecycle = state->lifecycle;
    return output;
}
