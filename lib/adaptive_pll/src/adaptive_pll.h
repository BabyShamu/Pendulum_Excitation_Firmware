#ifndef ADAPTIVE_PLL_H
#define ADAPTIVE_PLL_H

#include <stdbool.h>
#include <stdint.h>

#ifndef PLL_SINGLE_PRECISION
#define PLL_SINGLE_PRECISION 1
#endif

#if PLL_SINGLE_PRECISION
typedef float pll_real_t;
#else
typedef double pll_real_t;
#endif

typedef struct {
    bool locked;
    bool has_last_cross;
    pll_real_t last_cross;
    pll_real_t last_direction;
    pll_real_t peak;
    bool has_previous_theta;
    pll_real_t previous_theta;
    pll_real_t phase_state;
    pll_real_t frequency_state;
    pll_real_t amplitude_state;
    pll_real_t sample_count;
    pll_real_t acquisition_time;
} adaptive_pll_state_t;

typedef struct {
    pll_real_t phi_rad;
    pll_real_t omega_rad_s;
    bool valid;
    pll_real_t amplitude_rad;
    pll_real_t acquisition_elapsed_s;
} adaptive_pll_output_t;

void adaptive_pll_reset(adaptive_pll_state_t *state);
adaptive_pll_output_t adaptive_pll_step(
    adaptive_pll_state_t *state,
    pll_real_t theta_rad
);

typedef enum {
    ADAPTIVE_PLL_INPUT_ACCEPTED = 0,
    ADAPTIVE_PLL_INPUT_ZERO_INVALID,
    ADAPTIVE_PLL_INPUT_MISSING,
    ADAPTIVE_PLL_INPUT_SENSOR_FAILURE,
    ADAPTIVE_PLL_INPUT_REJECTED,
    ADAPTIVE_PLL_INPUT_STALE,
    ADAPTIVE_PLL_INPUT_NONFINITE,
    ADAPTIVE_PLL_INPUT_TIMING_REJECTED,
    ADAPTIVE_PLL_INPUT_SESSION_DISCONTINUITY,
    ADAPTIVE_PLL_INPUT_SESSION_METADATA_DISCONTINUITY,
    ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY,
    ADAPTIVE_PLL_INPUT_ATTEMPT_DISCONTINUITY,
    ADAPTIVE_PLL_INPUT_TIMESTAMP_DISCONTINUITY,
    ADAPTIVE_PLL_INPUT_NULL_STATE
} adaptive_pll_input_status_t;

typedef struct {
    bool sample_available;
    bool read_attempted;
    bool attempt_index_valid;
    bool sensor_read_succeeded;
    bool measurement_valid;
    bool measurement_fresh;
    bool zero_reference_valid;
    bool timing_accepted;
    bool session_index_valid;
    uint32_t session_index;
    uint32_t schedule_index;
    uint32_t attempt_index;
    uint64_t scheduled_time_us;
    uint64_t measured_time_us;
    pll_real_t theta_rad;
} adaptive_pll_firmware_input_t;

typedef struct {
    adaptive_pll_input_status_t status;
    adaptive_pll_output_t estimate;
    bool accepted;
    uint64_t actual_interval_us;
} adaptive_pll_firmware_output_t;

typedef struct {
    adaptive_pll_state_t estimator;
    bool has_last_sample;
    bool has_last_session;
    bool last_session_index_valid;
    uint32_t last_session_index;
    uint32_t last_schedule_index;
    uint32_t last_attempt_index;
    uint64_t last_scheduled_time_us;
    uint64_t last_measured_time_us;
} adaptive_pll_firmware_state_t;

void adaptive_pll_firmware_reset(adaptive_pll_firmware_state_t *state);
adaptive_pll_firmware_output_t adaptive_pll_firmware_update(
    adaptive_pll_firmware_state_t *state,
    const adaptive_pll_firmware_input_t *input
);

#endif
