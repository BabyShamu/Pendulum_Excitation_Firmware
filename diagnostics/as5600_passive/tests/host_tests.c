#include "diag_protocol.h"
#include "diag_scheduler.h"
#include "diag_sensor.h"
#include "diag_timebase.h"
#include "diag_tx_stats.h"

#include <assert.h>
#include <stdint.h>
#include <stdio.h>

static void test_angle_conversion(void)
{
    int32_t angle = 0;

    assert(diag_angle_microdegrees(0U, 4090U, true, &angle));
    assert(angle == 527344);
    assert(diag_angle_microdegrees(4090U, 0U, true, &angle));
    assert(angle == -527344);
    assert(diag_angle_microdegrees(2048U, 0U, true, &angle));
    assert(angle == 180000000);
    assert(diag_angle_microdegrees(0U, 2048U, true, &angle));
    assert(angle == -180000000);
    assert(!diag_angle_microdegrees(0U, 0U, false, &angle));
    assert(!diag_angle_microdegrees(4096U, 0U, true, &angle));
}

static void test_plausibility(void)
{
    assert(diag_angle_step_is_plausible(512U, 0U));
    assert(diag_angle_step_is_plausible(3584U, 0U));
    assert(!diag_angle_step_is_plausible(513U, 0U));
    assert(!diag_angle_step_is_plausible(3583U, 0U));
    assert(!diag_angle_step_is_plausible(4096U, 0U));
}

static void test_measurement_classifications(void)
{
    diag_sensor_state_t state = {0U, 0U, false, false, false};
    diag_measurement_result_t result;

    result = diag_process_measurement(&state, false, true, 0U);
    assert(result.classification == DIAG_CLASS_I2C_TIMEOUT);
    assert(!result.raw_available && !result.measurement_valid);

    result = diag_process_measurement(&state, false, false, 0U);
    assert(result.classification == DIAG_CLASS_I2C_ERROR);

    result = diag_process_measurement(&state, true, false, 5000U);
    assert(result.classification == DIAG_CLASS_RAW_INVALID);
    assert(result.raw_available && !result.measurement_valid);

    result = diag_process_measurement(&state, true, false, 4090U);
    assert(result.classification == DIAG_CLASS_ZERO_INVALID);
    assert(result.raw_available && !result.measurement_valid);

    state.zero_capture_pending = true;
    result = diag_process_measurement(&state, true, false, 4091U);
    assert(result.classification == DIAG_CLASS_ZERO_CAPTURED);
    assert(result.measurement_valid && result.angle_microdegrees == 0);
    assert(state.zero_valid && state.zero_raw_count == 4091U);

    result = diag_process_measurement(&state, true, false, 0U);
    assert(result.classification == DIAG_CLASS_OK);
    assert(result.measurement_valid && result.angle_microdegrees == 439453);

    result = diag_process_measurement(&state, true, false, 600U);
    assert(result.classification == DIAG_CLASS_PLAUSIBILITY_REJECTED);
    assert(result.raw_available && !result.measurement_valid);
}

static void test_timebase_rollover(void)
{
    diag_timebase_t timebase;

    diag_timebase_reset(&timebase);
    assert(diag_timebase_update(&timebase, 0xFFFFFFF0U) == 0xFFFFFFF0ULL);
    assert(diag_timebase_update(&timebase, 0x00000010U) == 0x100000010ULL);
    assert(diag_timebase_update(&timebase, 0x00000020U) == 0x100000020ULL);
}

static void test_uart_overflow_accounting(void)
{
    diag_tx_drop_counters_t counters = {0U, 0U};

    diag_tx_account_drop(&counters, 42U);
    diag_tx_account_drop(&counters, 44U);
    assert(counters.dropped_frames == 2U);
    assert(counters.dropped_bytes == 86U);

    counters.dropped_frames = UINT32_MAX;
    counters.dropped_bytes = UINT32_MAX - 1U;
    diag_tx_account_drop(&counters, 10U);
    assert(counters.dropped_frames == UINT32_MAX);
    assert(counters.dropped_bytes == UINT32_MAX);
}

static void test_scheduler_missed_slots(void)
{
    diag_scheduler_t scheduler;
    uint64_t scheduled_time;
    uint32_t schedule_index;

    diag_scheduler_init(&scheduler, 10000ULL, DIAG_NOMINAL_PERIOD_US);
    assert(diag_scheduler_take(&scheduler, 9999ULL, &scheduled_time,
                               &schedule_index) == DIAG_SCHEDULE_WAIT);
    assert(diag_scheduler_take(&scheduler, 10000ULL, &scheduled_time,
                               &schedule_index) == DIAG_SCHEDULE_READ);
    assert(schedule_index == 0U && scheduled_time == 10000ULL);
    assert(diag_scheduler_take(&scheduler, 20000ULL, &scheduled_time,
                               &schedule_index) == DIAG_SCHEDULE_MISSED);
    assert(schedule_index == 1U && scheduled_time == 15000ULL);
    assert(diag_scheduler_take(&scheduler, 20000ULL, &scheduled_time,
                               &schedule_index) == DIAG_SCHEDULE_READ);
    assert(schedule_index == 2U && scheduled_time == 20000ULL);
}

static void test_protocol_round_trip_and_errors(void)
{
    diag_sample_record_t source = {
        .schedule_index = 0xFFFFFFFEU,
        .attempt_index = 0xFFFFFFFFU,
        .scheduled_time_us = 0xFFFFFF00U,
        .read_start_time_us = 0U,
        .read_end_time_us = 0U,
        .tx_enqueue_time_us = 0xFFFFFF10U,
        .raw_count = DIAG_RAW_COUNT_MISSING,
        .zero_count = 1234U,
        .flags = DIAG_SAMPLE_FLAG_ZERO_VALID,
        .classification = DIAG_CLASS_MISSED_SLOT,
        .angle_microdegrees = DIAG_ANGLE_MISSING,
    };
    diag_sample_record_t decoded;
    diag_frame_view_t view;
    uint8_t frame[DIAG_FRAME_OVERHEAD + DIAG_SAMPLE_PAYLOAD_SIZE];
    size_t frame_length = diag_encode_sample(&source, frame, sizeof(frame));

    assert(frame_length == 42U);
    assert(diag_decode_frame(frame, frame_length, &view) == DIAG_DECODE_OK);
    assert(view.type == DIAG_FRAME_TYPE_SAMPLE);
    assert(diag_decode_sample(view.payload, view.payload_length, &decoded) ==
           DIAG_DECODE_OK);
    assert(source.schedule_index == decoded.schedule_index);
    assert(source.attempt_index == decoded.attempt_index);
    assert(source.scheduled_time_us == decoded.scheduled_time_us);
    assert(source.read_start_time_us == decoded.read_start_time_us);
    assert(source.read_end_time_us == decoded.read_end_time_us);
    assert(source.tx_enqueue_time_us == decoded.tx_enqueue_time_us);
    assert(source.raw_count == decoded.raw_count);
    assert(source.zero_count == decoded.zero_count);
    assert(source.flags == decoded.flags);
    assert(source.classification == decoded.classification);
    assert(source.angle_microdegrees == decoded.angle_microdegrees);

    frame[10] ^= 0x01U;
    assert(diag_decode_frame(frame, frame_length, &view) == DIAG_DECODE_BAD_CRC);
    assert(diag_decode_frame(frame, frame_length - 1U, &view) ==
           DIAG_DECODE_BAD_LENGTH);
}

static void test_protocol_known_vector(void)
{
    const diag_sample_record_t source = {
        .schedule_index = 1U,
        .attempt_index = 2U,
        .scheduled_time_us = 5000U,
        .read_start_time_us = 5004U,
        .read_end_time_us = 5008U,
        .tx_enqueue_time_us = 5010U,
        .raw_count = 1234U,
        .zero_count = 1200U,
        .flags = DIAG_SAMPLE_FLAG_ATTEMPTED |
                 DIAG_SAMPLE_FLAG_ZERO_VALID |
                 DIAG_SAMPLE_FLAG_MEASUREMENT_VALID,
        .classification = DIAG_CLASS_OK,
        .angle_microdegrees = 1234567,
    };
    static const uint8_t expected[] = {
        0xA5U, 0x5AU, 0x01U, 0x02U, 0x22U, 0x00U,
        0x01U, 0x00U, 0x00U, 0x00U, 0x02U, 0x00U, 0x00U, 0x00U,
        0x88U, 0x13U, 0x00U, 0x00U, 0x8CU, 0x13U, 0x00U, 0x00U,
        0x90U, 0x13U, 0x00U, 0x00U, 0x92U, 0x13U, 0x00U, 0x00U,
        0xD2U, 0x04U, 0xB0U, 0x04U, 0x07U, 0x00U, 0x87U, 0xD6U,
        0x12U, 0x00U, 0x42U, 0xF1U
    };
    uint8_t frame[sizeof(expected)];

    assert(diag_encode_sample(&source, frame, sizeof(frame)) == sizeof(expected));
    for (size_t i = 0U; i < sizeof(expected); i++)
    {
        assert(frame[i] == expected[i]);
    }
}

static void test_session_and_stats_sizes(void)
{
    diag_session_record_t session = {
        .nominal_period_us = DIAG_NOMINAL_PERIOD_US,
        .timer_resolution_ns = 1000U,
        .baud_rate = 115200U,
        .i2c_timing_register = 0x00303D5BU,
        .zero_count = 0U,
        .zero_valid = 0U,
        .sensor_address_7bit = 0x36U,
        .build_id = "AS5600-1D2B-DEV1",
    };
    diag_stats_record_t stats = {
        1U, 1U, 0U, 0U, 0U, 0U, 0U, 100U, 500U
    };
    uint8_t frame[DIAG_FRAME_OVERHEAD + DIAG_SESSION_PAYLOAD_SIZE];

    assert(diag_encode_session(&session, frame, sizeof(frame)) == 44U);
    assert(diag_encode_stats(&stats, frame, sizeof(frame)) == 44U);
}

int main(void)
{
    test_angle_conversion();
    test_plausibility();
    test_measurement_classifications();
    test_timebase_rollover();
    test_uart_overflow_accounting();
    test_scheduler_missed_slots();
    test_protocol_round_trip_and_errors();
    test_protocol_known_vector();
    test_session_and_stats_sizes();
    puts("host C tests: 9 passed");
    return 0;
}
