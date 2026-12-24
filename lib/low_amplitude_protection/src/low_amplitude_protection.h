#ifndef LOW_AMPLITUDE_PROTECTION_H
#define LOW_AMPLITUDE_PROTECTION_H

#include <stdbool.h>

typedef enum {
    LOW_AMPLITUDE_OK,
    LOW_AMPLITUDE_INVALID_ARGUMENT,
    LOW_AMPLITUDE_REFERENCE_PARAMETER_ASSERT,
    LOW_AMPLITUDE_NUMERICAL_FAILURE
} low_amplitude_status_t;

typedef struct {
    double low_samples;
    bool tripped;
} low_amplitude_state_t;

typedef struct {
    double theta_rad;
    double threshold_rad;
    double sample_time_s;
    double confirmation_s;
    bool enabled;
} low_amplitude_input_t;

typedef struct {
    bool stop;
    double low_time_s;
} low_amplitude_output_t;

/* Offline numerical candidate only; stop is not connected to firmware. */
low_amplitude_status_t low_amplitude_init(low_amplitude_state_t *state);
low_amplitude_status_t low_amplitude_step(low_amplitude_state_t *state,
    const low_amplitude_input_t *input, low_amplitude_output_t *output);

#endif
