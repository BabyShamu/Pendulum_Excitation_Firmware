#include "diag_pll_integration.h"

#include "diag_protocol.h"

#include <stddef.h>

static diag_pll_result_t reset_result(diag_pll_state_t *state,
                                      adaptive_pll_input_status_t status,
                                      bool timing_accepted,
                                      uint64_t actual_interval_us)
{
    diag_pll_result_t result = {
        .estimate = {0.0f, 0.0f, false, 0.0f, 0.0f},
        .status = status,
        .accepted = false,
        .timing_accepted = timing_accepted,
        .reset_event = false,
        .actual_interval_us = actual_interval_us,
    };

    adaptive_pll_firmware_reset(&state->adapter);
    if (!state->fault_latched)
    {
        result.reset_event = true;
        state->fault_latched = true;
    }
    return result;
}

void diag_pll_reset(diag_pll_state_t *state,
                    uint32_t timing_tolerance_us)
{
    if (state == NULL)
    {
        return;
    }
    *state = (diag_pll_state_t){0};
    state->timing_tolerance_us =
        timing_tolerance_us > DIAG_NOMINAL_PERIOD_US
            ? DIAG_NOMINAL_PERIOD_US
            : timing_tolerance_us;
    adaptive_pll_firmware_reset(&state->adapter);
}

diag_pll_result_t diag_pll_update(diag_pll_state_t *state,
                                  const diag_pll_input_t *input)
{
    diag_pll_result_t invalid = {
        .estimate = {0.0f, 0.0f, false, 0.0f, 0.0f},
        .status = ADAPTIVE_PLL_INPUT_NULL_STATE,
        .accepted = false,
        .timing_accepted = false,
        .reset_event = false,
        .actual_interval_us = 0U,
    };
    adaptive_pll_firmware_input_t adapter_input;
    uint64_t actual_interval_us = 0U;
    bool timing_accepted = true;
    bool attempt_counter_rollover = false;
    adaptive_pll_input_status_t sequence_fault = ADAPTIVE_PLL_INPUT_ACCEPTED;

    if (state == NULL || input == NULL)
    {
        return invalid;
    }

    if (state->has_session &&
        input->session_index != state->previous_session_index)
    {
        sequence_fault = ADAPTIVE_PLL_INPUT_SESSION_DISCONTINUITY;
    }
    if (sequence_fault == ADAPTIVE_PLL_INPUT_ACCEPTED &&
        state->has_previous_schedule &&
        (input->schedule_index != state->previous_schedule_index + 1U ||
         state->previous_scheduled_time_us >
             UINT64_MAX - DIAG_NOMINAL_PERIOD_US ||
         input->scheduled_time_us !=
             state->previous_scheduled_time_us + DIAG_NOMINAL_PERIOD_US))
    {
        sequence_fault = ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY;
    }
    if (sequence_fault == ADAPTIVE_PLL_INPUT_ACCEPTED && input->attempted &&
        state->has_previous_attempt)
    {
        const uint32_t expected_attempt =
            state->previous_attempt_index == UINT32_MAX - 1U
                ? 0U
                : state->previous_attempt_index + 1U;
        attempt_counter_rollover =
            state->previous_attempt_index == UINT32_MAX - 1U &&
            input->attempt_index == 0U;
        if (input->attempt_index != expected_attempt)
        {
            sequence_fault = ADAPTIVE_PLL_INPUT_ATTEMPT_DISCONTINUITY;
        }
    }
    if (input->attempted && state->has_previous_attempt_time)
    {
        if (input->actual_time_us <= state->previous_attempt_time_us)
        {
            sequence_fault = sequence_fault == ADAPTIVE_PLL_INPUT_ACCEPTED
                                 ? ADAPTIVE_PLL_INPUT_TIMESTAMP_DISCONTINUITY
                                 : sequence_fault;
            timing_accepted = false;
        }
        else
        {
            actual_interval_us =
                input->actual_time_us - state->previous_attempt_time_us;
            if (actual_interval_us <
                    DIAG_NOMINAL_PERIOD_US - state->timing_tolerance_us ||
                actual_interval_us >
                    DIAG_NOMINAL_PERIOD_US + state->timing_tolerance_us)
            {
                timing_accepted = false;
            }
        }
    }

    state->has_session = true;
    state->previous_session_index = input->session_index;
    state->has_previous_schedule = true;
    state->previous_schedule_index = input->schedule_index;
    state->previous_scheduled_time_us = input->scheduled_time_us;
    if (input->attempted)
    {
        state->has_previous_attempt = true;
        state->previous_attempt_index = input->attempt_index;
        state->has_previous_attempt_time = true;
        state->previous_attempt_time_us = input->actual_time_us;
    }

    if (sequence_fault != ADAPTIVE_PLL_INPUT_ACCEPTED)
    {
        return reset_result(state, sequence_fault, timing_accepted,
                            actual_interval_us);
    }
    if (!timing_accepted)
    {
        return reset_result(state, ADAPTIVE_PLL_INPUT_TIMING_REJECTED, false,
                            actual_interval_us);
    }

    adapter_input = (adaptive_pll_firmware_input_t){
        .sample_available = input->attempted,
        .read_attempted = input->attempted,
        .attempt_index_valid = input->attempted,
        .sensor_read_succeeded = input->sensor_read_succeeded,
        .measurement_valid = input->measurement_valid,
        .measurement_fresh = true,
        .zero_reference_valid = input->zero_reference_valid,
        .timing_accepted = true,
        .session_index_valid = true,
        .session_index = input->session_index,
        .schedule_index = input->schedule_index,
        .attempt_index = input->attempt_index,
        .scheduled_time_us = input->scheduled_time_us,
        .measured_time_us = input->actual_time_us,
        .theta_rad = input->theta_rad,
    };
    if (attempt_counter_rollover)
    {
        adaptive_pll_firmware_reset(&state->adapter);
    }
    const adaptive_pll_firmware_output_t adapter_output =
        adaptive_pll_firmware_update(&state->adapter, &adapter_input);
    diag_pll_result_t result = {
        .estimate = adapter_output.estimate,
        .status = adapter_output.status,
        .accepted = adapter_output.accepted,
        .timing_accepted = true,
        .reset_event = attempt_counter_rollover,
        .actual_interval_us = actual_interval_us,
    };
    if (adapter_output.status == ADAPTIVE_PLL_INPUT_ACCEPTED)
    {
        state->fault_latched = false;
    }
    else if (!state->fault_latched)
    {
        result.reset_event = true;
        state->fault_latched = true;
    }
    return result;
}
