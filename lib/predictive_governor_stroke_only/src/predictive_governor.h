#ifndef PREDICTIVE_GOVERNOR_H
#define PREDICTIVE_GOVERNOR_H

#include <stdbool.h>

#ifdef PREDICTIVE_GOVERNOR_SINGLE_PRECISION
typedef float predictive_governor_real_t;
#else
typedef double predictive_governor_real_t;
#endif

typedef enum
{
    PREDICTIVE_GOVERNOR_OK,
    PREDICTIVE_GOVERNOR_INVALID_ARGUMENT,
    PREDICTIVE_GOVERNOR_REFERENCE_MODE_ASSERT,
    PREDICTIVE_GOVERNOR_REFERENCE_PARAMETER_ASSERT,
    PREDICTIVE_GOVERNOR_REFERENCE_ZERO_STATE_ASSERT,
    PREDICTIVE_GOVERNOR_REFERENCE_HORIZON_ASSERT,
    PREDICTIVE_GOVERNOR_REFERENCE_FALLBACK_ASSERT,
    PREDICTIVE_GOVERNOR_REFERENCE_SELECTED_ASSERT,
    PREDICTIVE_GOVERNOR_INPUT_UNAVAILABLE,
    PREDICTIVE_GOVERNOR_NONFINITE_INPUT,
    PREDICTIVE_GOVERNOR_NUMERICAL_FAILURE
} predictive_governor_status_t;

typedef struct
{
    predictive_governor_real_t position_m;
    predictive_governor_real_t velocity_m_s;
    predictive_governor_real_t regularizer_m;
    predictive_governor_real_t previous_command_m;
} predictive_governor_state_t;

typedef struct
{
    predictive_governor_real_t raw_m;
    predictive_governor_real_t stroke_mm;
    predictive_governor_real_t pulley_radius_mm;
    predictive_governor_real_t motor_speed_limit_rad_s;
    predictive_governor_real_t motor_acceleration_limit_rad_s2;
    predictive_governor_real_t actuator_tau_s;
    predictive_governor_real_t regularizer_tau_s;
    predictive_governor_real_t sample_time_s;
    predictive_governor_real_t ramp_time_s;
    predictive_governor_real_t margin;
    int mode;
    bool raw_available;
} predictive_governor_input_t;

typedef struct
{
    predictive_governor_real_t command_mm;
    predictive_governor_real_t lambda;
    predictive_governor_real_t peak_stroke_mm;
    predictive_governor_real_t peak_motor_speed_rad_s;
    predictive_governor_real_t peak_acceleration_m_s2;
    bool fallback_feasible;
} predictive_governor_output_t;

/*
 * Disconnected numerical candidate; outputs are not physical commands.
 * The caller initializes state before use. Mode 0 resets it as in the chart.
 * All non-OK statuses leave state unchanged and clear output. The reference
 * assertions terminate execution; availability, explicit nonfinite checks and
 * atomic error handling are separate candidate policies.
 *
 * Binary64 is the default candidate. Define PREDICTIVE_GOVERNOR_SINGLE_PRECISION
 * consistently for all callers only for the separately characterized float build.
 * This disconnected stroke-only variant does not enforce velocity or acceleration
 * limits. On a successful active step, the two corresponding peak outputs are NaN
 * (unavailable); reset and zero-stroke steps retain their original zero outputs.
 */
predictive_governor_status_t predictive_governor_init(predictive_governor_state_t *state);
predictive_governor_status_t predictive_governor_step(
    predictive_governor_state_t *state,
    const predictive_governor_input_t *input,
    predictive_governor_output_t *output);

#endif
