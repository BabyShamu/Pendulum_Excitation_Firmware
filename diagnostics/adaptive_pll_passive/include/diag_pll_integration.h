#ifndef DIAG_PLL_INTEGRATION_H
#define DIAG_PLL_INTEGRATION_H

#include "adaptive_pll.h"

#include <stdbool.h>
#include <stdint.h>

typedef struct
{
    bool attempted;
    bool sensor_read_succeeded;
    bool measurement_valid;
    bool zero_reference_valid;
    uint32_t session_index;
    uint32_t schedule_index;
    uint32_t attempt_index;
    uint64_t scheduled_time_us;
    uint64_t actual_time_us;
    pll_real_t theta_rad;
} diag_pll_input_t;

typedef struct
{
    adaptive_pll_firmware_state_t adapter;
    bool has_session;
    bool has_previous_schedule;
    bool has_previous_attempt;
    bool has_previous_attempt_time;
    bool fault_latched;
    uint32_t timing_tolerance_us;
    uint32_t previous_session_index;
    uint32_t previous_schedule_index;
    uint32_t previous_attempt_index;
    uint64_t previous_scheduled_time_us;
    uint64_t previous_attempt_time_us;
} diag_pll_state_t;

typedef struct
{
    adaptive_pll_output_t estimate;
    adaptive_pll_input_status_t status;
    bool accepted;
    bool timing_accepted;
    bool reset_event;
    uint64_t actual_interval_us;
} diag_pll_result_t;

void diag_pll_reset(diag_pll_state_t *state,
                    uint32_t timing_tolerance_us);
diag_pll_result_t diag_pll_update(diag_pll_state_t *state,
                                  const diag_pll_input_t *input);

#endif