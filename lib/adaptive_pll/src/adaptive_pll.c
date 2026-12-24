#include "adaptive_pll.h"

#include <math.h>

#if PLL_SINGLE_PRECISION
#define PLL_REAL(value) ((pll_real_t)(value))
#define PLL_ABS(value) fabsf(value)
#define PLL_COS(value) cosf(value)
#define PLL_SIN(value) sinf(value)
#else
#define PLL_REAL(value) ((pll_real_t)(value))
#define PLL_ABS(value) fabs(value)
#define PLL_COS(value) cos(value)
#define PLL_SIN(value) sin(value)
#endif

#define PLL_SAMPLE_TIME_S PLL_REAL(0.005)
#define PLL_SAMPLE_TIME_US UINT64_C(5000)
#define PLL_PI PLL_REAL(3.14159265358979323846264338327950288)
#define PLL_KP PLL_REAL(3.535533905932738)
#define PLL_KI PLL_REAL(6.25)
#define PLL_KA PLL_REAL(1.5)
#define PLL_MIN_OMEGA_RAD_S PLL_REAL(2.0)
#define PLL_MAX_OMEGA_RAD_S PLL_REAL(12.0)
#define PLL_MIN_AMPLITUDE_RAD (PLL_PI / PLL_REAL(180.0))
#define PLL_MAX_AMPLITUDE_RAD PLL_PI

void adaptive_pll_reset(adaptive_pll_state_t *state)
{
    state->locked = false;
    state->has_last_cross = false;
    state->last_cross = PLL_REAL(0.0);
    state->last_direction = PLL_REAL(0.0);
    state->peak = PLL_REAL(0.0);
    state->has_previous_theta = false;
    state->previous_theta = PLL_REAL(0.0);
    state->phase_state = PLL_REAL(0.0);
    state->frequency_state = PLL_REAL(0.0);
    state->amplitude_state = PLL_MIN_AMPLITUDE_RAD;
    state->sample_count = PLL_REAL(0.0);
    state->acquisition_time = PLL_REAL(0.0);
}

static pll_real_t clamp_real(pll_real_t value, pll_real_t lower, pll_real_t upper)
{
    if (value < lower) {
        return lower;
    }
    if (value > upper) {
        return upper;
    }
    return value;
}

adaptive_pll_output_t adaptive_pll_step(
    adaptive_pll_state_t *state,
    pll_real_t theta_rad
)
{
    adaptive_pll_output_t output;
    const pll_real_t t = state->sample_count * PLL_SAMPLE_TIME_S;
    state->sample_count += PLL_REAL(1.0);

    if (!state->locked) {
        if (PLL_ABS(theta_rad) > state->peak) {
            state->peak = PLL_ABS(theta_rad);
        }

        pll_real_t direction = PLL_REAL(0.0);
        if (state->has_previous_theta
            && state->previous_theta > PLL_REAL(0.0)
            && theta_rad <= PLL_REAL(0.0)) {
            direction = PLL_REAL(-1.0);
        } else if (state->has_previous_theta
                   && state->previous_theta < PLL_REAL(0.0)
                   && theta_rad >= PLL_REAL(0.0)) {
            direction = PLL_REAL(1.0);
        }

        if (direction != PLL_REAL(0.0)) {
            const pll_real_t crossing_time =
                t - PLL_SAMPLE_TIME_S
                + PLL_SAMPLE_TIME_S * state->previous_theta
                    / (state->previous_theta - theta_rad);

            if (state->has_last_cross && direction != state->last_direction) {
                const pll_real_t candidate =
                    PLL_PI / (crossing_time - state->last_cross);

                if (candidate >= PLL_MIN_OMEGA_RAD_S
                    && candidate <= PLL_MAX_OMEGA_RAD_S
                    && state->peak >= PLL_MIN_AMPLITUDE_RAD) {
                    state->frequency_state = candidate;
                    state->amplitude_state = clamp_real(
                        state->peak,
                        PLL_MIN_AMPLITUDE_RAD,
                        PLL_MAX_AMPLITUDE_RAD
                    );

                    if (direction == PLL_REAL(-1.0)) {
                        state->phase_state = PLL_PI / PLL_REAL(2.0);
                    } else {
                        state->phase_state = PLL_REAL(3.0) * PLL_PI
                                             / PLL_REAL(2.0);
                    }

                    state->phase_state += state->frequency_state
                                          * (t - crossing_time);
                    state->locked = true;
                    state->acquisition_time = t;
                }
            }

            state->last_cross = crossing_time;
            state->has_last_cross = true;
            state->last_direction = direction;
        }
    }

    state->previous_theta = theta_rad;
    state->has_previous_theta = true;

    if (!state->locked) {
        output.phi_rad = PLL_REAL(0.0);
        output.omega_rad_s = PLL_REAL(0.0);
        output.valid = false;
        output.amplitude_rad = PLL_REAL(0.0);
        output.acquisition_elapsed_s = PLL_REAL(0.0);
        return output;
    }

    output.phi_rad = state->phase_state;
    output.omega_rad_s = state->frequency_state;
    output.valid = true;
    output.amplitude_rad = state->amplitude_state;
    output.acquisition_elapsed_s = t - state->acquisition_time;

    const pll_real_t theta_estimated =
        output.amplitude_rad * PLL_COS(output.phi_rad);
    const pll_real_t residual = theta_rad - theta_estimated;
    const pll_real_t phase_error =
        PLL_REAL(-2.0) * residual
        / (output.amplitude_rad > PLL_MIN_AMPLITUDE_RAD
               ? output.amplitude_rad
               : PLL_MIN_AMPLITUDE_RAD)
        * PLL_SIN(output.phi_rad);

    state->phase_state =
        output.phi_rad
        + PLL_SAMPLE_TIME_S
              * (output.omega_rad_s + PLL_KP * phase_error);
    state->frequency_state = clamp_real(
        output.omega_rad_s + PLL_SAMPLE_TIME_S * PLL_KI * phase_error,
        PLL_MIN_OMEGA_RAD_S,
        PLL_MAX_OMEGA_RAD_S
    );
    state->amplitude_state = clamp_real(
        output.amplitude_rad
            + PLL_SAMPLE_TIME_S * PLL_REAL(2.0) * PLL_KA
                  * residual * PLL_COS(output.phi_rad),
        PLL_MIN_AMPLITUDE_RAD,
        PLL_MAX_AMPLITUDE_RAD
    );

    return output;
}

static adaptive_pll_firmware_output_t empty_firmware_output(
    adaptive_pll_input_status_t status)
{
    adaptive_pll_firmware_output_t output = {
        .status = status,
        .estimate = {
            .phi_rad = PLL_REAL(0.0),
            .omega_rad_s = PLL_REAL(0.0),
            .valid = false,
            .amplitude_rad = PLL_REAL(0.0),
            .acquisition_elapsed_s = PLL_REAL(0.0),
        },
        .accepted = false,
        .actual_interval_us = 0U,
    };
    return output;
}

void adaptive_pll_firmware_reset(adaptive_pll_firmware_state_t *state)
{
    if (state == NULL) {
        return;
    }
    adaptive_pll_reset(&state->estimator);
    state->has_last_sample = false;
    state->has_last_session = false;
    state->last_session_index_valid = false;
    state->last_session_index = 0U;
    state->last_schedule_index = 0U;
    state->last_attempt_index = 0U;
    state->last_scheduled_time_us = 0U;
    state->last_measured_time_us = 0U;
}

static adaptive_pll_firmware_output_t reject_and_reset(
    adaptive_pll_firmware_state_t *state,
    adaptive_pll_input_status_t status,
    uint64_t actual_interval_us)
{
    adaptive_pll_firmware_reset(state);
    adaptive_pll_firmware_output_t output = empty_firmware_output(status);
    output.actual_interval_us = actual_interval_us;
    return output;
}

adaptive_pll_firmware_output_t adaptive_pll_firmware_update(
    adaptive_pll_firmware_state_t *state,
    const adaptive_pll_firmware_input_t *input)
{
    if (state == NULL || input == NULL) {
        return empty_firmware_output(ADAPTIVE_PLL_INPUT_NULL_STATE);
    }
    if (!input->zero_reference_valid) {
        return reject_and_reset(state, ADAPTIVE_PLL_INPUT_ZERO_INVALID, 0U);
    }
    if (!input->sample_available) {
        return reject_and_reset(state, ADAPTIVE_PLL_INPUT_MISSING, 0U);
    }
    if (!input->read_attempted || !input->attempt_index_valid) {
        return reject_and_reset(state, ADAPTIVE_PLL_INPUT_MISSING, 0U);
    }
    if (!input->sensor_read_succeeded) {
        return reject_and_reset(state, ADAPTIVE_PLL_INPUT_SENSOR_FAILURE, 0U);
    }
    if (!input->measurement_valid) {
        return reject_and_reset(state, ADAPTIVE_PLL_INPUT_REJECTED, 0U);
    }
    if (!input->measurement_fresh) {
        return reject_and_reset(state, ADAPTIVE_PLL_INPUT_STALE, 0U);
    }
    if (!isfinite(input->theta_rad)) {
        return reject_and_reset(state, ADAPTIVE_PLL_INPUT_NONFINITE, 0U);
    }
    if (!input->timing_accepted) {
        return reject_and_reset(state, ADAPTIVE_PLL_INPUT_TIMING_REJECTED, 0U);
    }

    uint64_t actual_interval_us = 0U;
    if (state->has_last_sample) {
        if (input->session_index_valid != state->last_session_index_valid) {
            return reject_and_reset(
                state, ADAPTIVE_PLL_INPUT_SESSION_METADATA_DISCONTINUITY, 0U);
        }
        if (input->session_index_valid && state->has_last_session
            && input->session_index != state->last_session_index) {
            return reject_and_reset(
                state, ADAPTIVE_PLL_INPUT_SESSION_DISCONTINUITY, 0U);
        }
        if (input->schedule_index != state->last_schedule_index + 1U
            || state->last_scheduled_time_us > UINT64_MAX - PLL_SAMPLE_TIME_US
            || input->scheduled_time_us
                   != state->last_scheduled_time_us + PLL_SAMPLE_TIME_US) {
            return reject_and_reset(
                state, ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY, 0U);
        }
        if (input->attempt_index != state->last_attempt_index + 1U) {
            return reject_and_reset(
                state, ADAPTIVE_PLL_INPUT_ATTEMPT_DISCONTINUITY, 0U);
        }
        if (input->measured_time_us <= state->last_measured_time_us) {
            return reject_and_reset(
                state, ADAPTIVE_PLL_INPUT_TIMESTAMP_DISCONTINUITY, 0U);
        }
        actual_interval_us =
            input->measured_time_us - state->last_measured_time_us;
    }

    adaptive_pll_firmware_output_t output =
        empty_firmware_output(ADAPTIVE_PLL_INPUT_ACCEPTED);
    output.estimate = adaptive_pll_step(&state->estimator, input->theta_rad);
    output.accepted = true;
    output.actual_interval_us = actual_interval_us;
    state->has_last_sample = true;
    if (input->session_index_valid) {
        state->has_last_session = true;
        state->last_session_index = input->session_index;
    }
    state->last_session_index_valid = input->session_index_valid;
    state->last_schedule_index = input->schedule_index;
    state->last_attempt_index = input->attempt_index;
    state->last_scheduled_time_us = input->scheduled_time_us;
    state->last_measured_time_us = input->measured_time_us;
    return output;
}
