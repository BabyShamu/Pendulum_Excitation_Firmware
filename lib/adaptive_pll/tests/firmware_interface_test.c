#include "adaptive_pll.h"

#include <assert.h>
#include <math.h>
#include <stddef.h>
#include <stdio.h>

static adaptive_pll_firmware_input_t input_for(uint32_t index)
{
    adaptive_pll_firmware_input_t input = {
        .sample_available = true,
        .read_attempted = true,
        .attempt_index_valid = true,
        .sensor_read_succeeded = true,
        .measurement_valid = true,
        .measurement_fresh = true,
        .zero_reference_valid = true,
        .timing_accepted = true,
        .session_index_valid = true,
        .session_index = 1U,
        .schedule_index = index,
        .attempt_index = index,
        .scheduled_time_us = (uint64_t)index * UINT64_C(5000),
        .measured_time_us = (uint64_t)index * UINT64_C(5000) + 200U,
        .theta_rad = 0.0f,
    };
    return input;
}

static adaptive_pll_firmware_output_t update(
    adaptive_pll_firmware_state_t *state,
    adaptive_pll_firmware_input_t input)
{
    return adaptive_pll_firmware_update(state, &input);
}

static void test_reset_and_fixed_step_acquisition(void)
{
    adaptive_pll_firmware_state_t state;
    adaptive_pll_firmware_reset(&state);
    assert(!state.estimator.locked);
    assert(!state.has_last_sample);

    adaptive_pll_firmware_output_t output;
    for (uint32_t index = 0U; index < 800U; ++index) {
        adaptive_pll_firmware_input_t input = input_for(index);
        const float time_s = (float)index * 0.005f;
        input.theta_rad = (float)(20.0 * 3.14159265358979323846 / 180.0)
                          * cosf(5.5f * time_s);
        output = update(&state, input);
        assert(output.accepted);
        assert(output.status == ADAPTIVE_PLL_INPUT_ACCEPTED);
        if (index == 0U) {
            assert(output.actual_interval_us == 0U);
        } else {
            assert(output.actual_interval_us == 5000U);
        }
    }
    assert(output.estimate.valid);
    assert(state.estimator.locked);
    assert(output.estimate.omega_rad_s >= 2.0f);
    assert(output.estimate.omega_rad_s <= 12.0f);
}

static void test_invalid_inputs_reset_without_replay(void)
{
    const adaptive_pll_input_status_t statuses[] = {
        ADAPTIVE_PLL_INPUT_ZERO_INVALID,
        ADAPTIVE_PLL_INPUT_MISSING,
        ADAPTIVE_PLL_INPUT_SENSOR_FAILURE,
        ADAPTIVE_PLL_INPUT_REJECTED,
        ADAPTIVE_PLL_INPUT_STALE,
        ADAPTIVE_PLL_INPUT_NONFINITE,
        ADAPTIVE_PLL_INPUT_TIMING_REJECTED,
    };
    adaptive_pll_firmware_state_t state;
    adaptive_pll_firmware_reset(&state);

    for (size_t index = 0U; index < sizeof(statuses) / sizeof(statuses[0]); ++index) {
        adaptive_pll_firmware_input_t input = input_for(0U);
        switch (statuses[index]) {
        case ADAPTIVE_PLL_INPUT_ZERO_INVALID:
            input.zero_reference_valid = false;
            break;
        case ADAPTIVE_PLL_INPUT_MISSING:
            input.sample_available = false;
            break;
        case ADAPTIVE_PLL_INPUT_SENSOR_FAILURE:
            input.sensor_read_succeeded = false;
            break;
        case ADAPTIVE_PLL_INPUT_REJECTED:
            input.measurement_valid = false;
            break;
        case ADAPTIVE_PLL_INPUT_STALE:
            input.measurement_fresh = false;
            break;
        case ADAPTIVE_PLL_INPUT_NONFINITE:
            input.theta_rad = NAN;
            break;
        case ADAPTIVE_PLL_INPUT_TIMING_REJECTED:
            input.timing_accepted = false;
            break;
        default:
            assert(false);
        }
        adaptive_pll_firmware_output_t output = update(&state, input);
        assert(output.status == statuses[index]);
        assert(!output.accepted);
        assert(!output.estimate.valid);
        assert(state.estimator.sample_count == 0.0f);
        assert(!state.has_last_sample);
    }
    adaptive_pll_firmware_input_t unavailable_attempt = input_for(0U);
    unavailable_attempt.attempt_index_valid = false;
    adaptive_pll_firmware_output_t output =
        update(&state, unavailable_attempt);
    assert(output.status == ADAPTIVE_PLL_INPUT_MISSING);
    assert(!output.estimate.valid);
    assert(state.estimator.sample_count == 0.0f);
}

static void test_invalid_sample_forces_fresh_reacquisition(void)
{
    adaptive_pll_firmware_state_t state;
    adaptive_pll_firmware_reset(&state);
    for (uint32_t index = 0U; index < 200U; ++index) {
        adaptive_pll_firmware_input_t input = input_for(index);
        const float time_s = (float)index * 0.005f;
        input.theta_rad = 0.5f * cosf(5.5f * time_s);
        (void)update(&state, input);
    }
    assert(state.estimator.sample_count > 0.0f);
    assert(state.estimator.locked);

    adaptive_pll_firmware_input_t missing = input_for(200U);
    missing.sample_available = false;
    assert(update(&state, missing).status == ADAPTIVE_PLL_INPUT_MISSING);
    assert(state.estimator.sample_count == 0.0f);
    assert(!state.estimator.locked);

    adaptive_pll_firmware_input_t first_after_gap = input_for(201U);
    assert(update(&state, first_after_gap).accepted);
    assert(state.estimator.sample_count == 1.0f);
}

static void prime_to_acquired(adaptive_pll_firmware_state_t *state)
{
    adaptive_pll_firmware_reset(state);
    for (uint32_t index = 0U; index < 200U; ++index) {
        adaptive_pll_firmware_input_t input = input_for(index);
        input.theta_rad = 0.5f * cosf(5.5f * (float)index * 0.005f);
        (void)update(state, input);
    }
    assert(state->estimator.locked);
}

static void test_faults_after_acquisition_clear_valid_and_reset(void)
{
    const adaptive_pll_input_status_t statuses[] = {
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
    };
    for (size_t index = 0U; index < sizeof(statuses) / sizeof(statuses[0]); ++index) {
        adaptive_pll_firmware_state_t state;
        prime_to_acquired(&state);
        adaptive_pll_firmware_input_t input = input_for(200U);
        switch (statuses[index]) {
        case ADAPTIVE_PLL_INPUT_ZERO_INVALID:
            input.zero_reference_valid = false;
            break;
        case ADAPTIVE_PLL_INPUT_MISSING:
            input.read_attempted = false;
            break;
        case ADAPTIVE_PLL_INPUT_SENSOR_FAILURE:
            input.sensor_read_succeeded = false;
            break;
        case ADAPTIVE_PLL_INPUT_REJECTED:
            input.measurement_valid = false;
            break;
        case ADAPTIVE_PLL_INPUT_STALE:
            input.measurement_fresh = false;
            break;
        case ADAPTIVE_PLL_INPUT_NONFINITE:
            input.theta_rad = NAN;
            break;
        case ADAPTIVE_PLL_INPUT_TIMING_REJECTED:
            input.timing_accepted = false;
            break;
        case ADAPTIVE_PLL_INPUT_SESSION_DISCONTINUITY:
            input.session_index++;
            break;
        case ADAPTIVE_PLL_INPUT_SESSION_METADATA_DISCONTINUITY:
            input.session_index_valid = false;
            break;
        case ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY:
            input.schedule_index++;
            input.attempt_index++;
            input.scheduled_time_us += UINT64_C(5000);
            input.measured_time_us += UINT64_C(5000);
            break;
        case ADAPTIVE_PLL_INPUT_ATTEMPT_DISCONTINUITY:
            input.attempt_index++;
            break;
        case ADAPTIVE_PLL_INPUT_TIMESTAMP_DISCONTINUITY:
            input.measured_time_us =
                state.last_measured_time_us;
            break;
        default:
            assert(false);
        }
        const adaptive_pll_firmware_output_t output = update(&state, input);
        assert(output.status == statuses[index]);
        assert(!output.accepted);
        assert(!output.estimate.valid);
        assert(output.estimate.phi_rad == 0.0f);
        assert(output.estimate.omega_rad_s == 0.0f);
        assert(output.estimate.amplitude_rad == 0.0f);
        assert(output.estimate.acquisition_elapsed_s == 0.0f);
        assert(!state.estimator.locked);
        assert(state.estimator.sample_count == 0.0f);
        assert(!state.has_last_sample);
        assert(!state.has_last_session);
    }
}

static void test_reacquisition_matches_reset_reference_on_resumed_signal(void)
{
    adaptive_pll_firmware_state_t state;
    adaptive_pll_state_t reference_state;
    adaptive_pll_firmware_reset(&state);
    adaptive_pll_reset(&reference_state);
    const float amplitude = (float)(20.0 * 3.14159265358979323846 / 180.0);

    for (uint32_t index = 0U; index < 200U; ++index) {
        adaptive_pll_firmware_input_t input = input_for(index);
        input.theta_rad = amplitude * cosf(5.5f * (float)index * 0.005f);
        (void)update(&state, input);
    }
    assert(state.estimator.locked);

    adaptive_pll_firmware_input_t missing = input_for(200U);
    missing.sample_available = false;
    assert(update(&state, missing).status == ADAPTIVE_PLL_INPUT_MISSING);
    adaptive_pll_reset(&reference_state);

    size_t first_valid = 0U;
    const size_t replay_count = 800U;
    for (size_t resumed = 0U; resumed < replay_count; ++resumed) {
        const uint32_t source_index = (uint32_t)resumed + 201U;
        adaptive_pll_firmware_input_t input = input_for(source_index);
        input.theta_rad =
            amplitude * cosf(5.5f * (float)source_index * 0.005f);
        const adaptive_pll_firmware_output_t candidate = update(&state, input);
        const adaptive_pll_output_t reference =
            adaptive_pll_step(&reference_state, input.theta_rad);
        assert(candidate.accepted);
        assert(candidate.estimate.valid == reference.valid);
        assert(candidate.estimate.phi_rad == reference.phi_rad);
        assert(candidate.estimate.omega_rad_s == reference.omega_rad_s);
        assert(candidate.estimate.amplitude_rad == reference.amplitude_rad);
        assert(candidate.estimate.acquisition_elapsed_s
               == reference.acquisition_elapsed_s);
        if (reference.valid && first_valid == 0U) {
            first_valid = resumed + 1U;
        }
    }
    assert(first_valid > 0U);
    printf("reacquisition_first_valid_sample_after_resume=%zu\n", first_valid);
}

static void test_schedule_and_timestamp_discontinuities(void)
{
    adaptive_pll_firmware_state_t state;
    adaptive_pll_firmware_reset(&state);
    assert(update(&state, input_for(4U)).accepted);

    adaptive_pll_firmware_input_t gap = input_for(6U);
    assert(update(&state, gap).status == ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY);
    assert(!state.has_last_sample);

    assert(update(&state, input_for(4U)).accepted);
    adaptive_pll_firmware_input_t wrong_time = input_for(5U);
    wrong_time.scheduled_time_us += 1U;
    assert(update(&state, wrong_time).status == ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY);
    assert(!state.has_last_sample);

    assert(update(&state, input_for(4U)).accepted);
    adaptive_pll_firmware_input_t duplicate_schedule = input_for(4U);
    duplicate_schedule.attempt_index++;
    duplicate_schedule.scheduled_time_us += UINT64_C(5000);
    duplicate_schedule.measured_time_us += UINT64_C(5000);
    assert(update(&state, duplicate_schedule).status
           == ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY);

    assert(update(&state, input_for(4U)).accepted);
    adaptive_pll_firmware_input_t duplicate_attempt = input_for(5U);
    duplicate_attempt.attempt_index = 4U;
    assert(update(&state, duplicate_attempt).status
           == ADAPTIVE_PLL_INPUT_ATTEMPT_DISCONTINUITY);

    assert(update(&state, input_for(4U)).accepted);
    adaptive_pll_firmware_input_t backward_time = input_for(5U);
    backward_time.measured_time_us = input_for(4U).measured_time_us;
    assert(update(&state, backward_time).status == ADAPTIVE_PLL_INPUT_TIMESTAMP_DISCONTINUITY);
    assert(!state.has_last_sample);
}

static void test_actual_interval_is_retained_without_a_threshold(void)
{
    adaptive_pll_firmware_state_t state;
    adaptive_pll_firmware_reset(&state);
    assert(update(&state, input_for(0U)).accepted);
    adaptive_pll_firmware_input_t next = input_for(1U);
    next.measured_time_us += 12U;
    adaptive_pll_firmware_output_t output = update(&state, next);
    assert(output.accepted);
    assert(output.actual_interval_us == 5012U);
}

static void test_counter_and_timer_rollover_are_distinguished(void)
{
    adaptive_pll_firmware_state_t state;
    adaptive_pll_firmware_reset(&state);
    adaptive_pll_firmware_input_t before = input_for(UINT32_MAX);
    before.attempt_index = UINT32_MAX;
    before.scheduled_time_us = UINT64_C(0xFFFFFF00);
    before.measured_time_us = UINT64_C(0xFFFFFFF0);
    assert(update(&state, before).accepted);

    adaptive_pll_firmware_input_t after = input_for(0U);
    after.attempt_index = 0U;
    after.scheduled_time_us = before.scheduled_time_us + UINT64_C(5000);
    after.measured_time_us = UINT64_C(0x100001378);
    adaptive_pll_firmware_output_t output = update(&state, after);
    assert(output.accepted);
    assert(output.actual_interval_us == UINT64_C(5000));

    adaptive_pll_firmware_reset(&state);
    assert(update(&state, before).accepted);
    after.measured_time_us = UINT64_C(0x1380);
    output = update(&state, after);
    assert(output.status == ADAPTIVE_PLL_INPUT_TIMESTAMP_DISCONTINUITY);
    assert(!output.estimate.valid);
}

static void test_scheduled_timestamp_overflow_is_a_discontinuity(void)
{
    adaptive_pll_firmware_state_t state;
    adaptive_pll_firmware_reset(&state);
    adaptive_pll_firmware_input_t before = input_for(0U);
    before.scheduled_time_us = UINT64_MAX - UINT64_C(1000);
    before.measured_time_us = UINT64_MAX - UINT64_C(1000);
    assert(update(&state, before).accepted);

    adaptive_pll_firmware_input_t after = input_for(1U);
    after.scheduled_time_us = 0U;
    after.measured_time_us = UINT64_MAX - UINT64_C(500);
    assert(update(&state, after).status == ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY);
    assert(!state.estimator.locked);
}

static void test_repeated_faults_do_not_fabricate_estimator_updates(void)
{
    adaptive_pll_firmware_state_t state;
    adaptive_pll_firmware_reset(&state);
    adaptive_pll_firmware_input_t input = input_for(10U);
    input.sample_available = false;
    assert(update(&state, input).status == ADAPTIVE_PLL_INPUT_MISSING);
    assert(state.estimator.sample_count == 0.0f);

    input = input_for(11U);
    input.measurement_fresh = false;
    assert(update(&state, input).status == ADAPTIVE_PLL_INPUT_STALE);
    assert(state.estimator.sample_count == 0.0f);

    input = input_for(12U);
    assert(update(&state, input).accepted);
    assert(state.estimator.sample_count == 1.0f);
}

int main(void)
{
    test_reset_and_fixed_step_acquisition();
    test_invalid_inputs_reset_without_replay();
    test_invalid_sample_forces_fresh_reacquisition();
    test_faults_after_acquisition_clear_valid_and_reset();
    test_reacquisition_matches_reset_reference_on_resumed_signal();
    test_schedule_and_timestamp_discontinuities();
    test_scheduled_timestamp_overflow_is_a_discontinuity();
    test_actual_interval_is_retained_without_a_threshold();
    test_counter_and_timer_rollover_are_distinguished();
    test_repeated_faults_do_not_fabricate_estimator_updates();
    printf("firmware interface tests: 10 passed; state=%zu input=%zu output=%zu bytes\n",
           sizeof(adaptive_pll_firmware_state_t),
           sizeof(adaptive_pll_firmware_input_t),
           sizeof(adaptive_pll_firmware_output_t));
    return 0;
}
