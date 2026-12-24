#ifndef AMPLITUDE_REGULATOR_H
#define AMPLITUDE_REGULATOR_H

#include <stdbool.h>

typedef enum {
    AMPLITUDE_REGULATOR_OK,
    AMPLITUDE_REGULATOR_INVALID_ARGUMENT,
    AMPLITUDE_REGULATOR_REFERENCE_PARAMETER_ASSERT,
    AMPLITUDE_REGULATOR_NUMERICAL_FAILURE
} amplitude_regulator_status_t;

typedef struct {
    double integral;
    double previous_rho;
} amplitude_regulator_state_t;

typedef struct {
    double amplitude_rad;
    double target_deg;
    double kp;
    double ki;
    double rate_limit_per_s;
    double sample_time_s;
    bool enabled;
    bool valid;
} amplitude_regulator_input_t;

typedef struct {
    double error_rad;
    double requested;
    double rho;
} amplitude_regulator_output_t;

/* Disconnected chart candidate; caller owns state. Never commands hardware.
 * A non-OK return clears output and leaves state unchanged. */
amplitude_regulator_status_t amplitude_regulator_init(amplitude_regulator_state_t *state);
amplitude_regulator_status_t amplitude_regulator_step(amplitude_regulator_state_t *state,
    const amplitude_regulator_input_t *input, amplitude_regulator_output_t *output);

#endif
