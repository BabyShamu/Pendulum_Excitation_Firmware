#include "adaptive_pll.h"
#include "diag_pll_integration.h"
#include "diag_protocol.h"
#include "diag_scheduler.h"
#include "diag_sensor.h"
#include "diag_stats.h"
#include "diag_timebase.h"
#include "diag_tx_queue.h"
#include "diag_tx_stats.h"

#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static void test_protocol(void)
{
    static const uint8_t check[] = "123456789";
    uint8_t payload[3] = {1U, 2U, 3U};
    uint8_t frame[DIAG_FRAME_OVERHEAD + sizeof(payload)];
    uint8_t event_frame[DIAG_EVENT_FRAME_SIZE];
    diag_frame_view_t view;
    diag_event_record_t event = {
        .actual_time_offset_us = 1234U,
        .schedule_index = 7U,
        .attempt_index = 5U,
        .event_index = 9U,
        .value = 11U,
        .type = DIAG_EVENT_PLL_RESET,
    };

    assert(diag_crc16_ccitt_false(check, sizeof(check) - 1U) == 0x29B1U);
    assert(diag_encode_frame(DIAG_FRAME_TYPE_EVENT, payload, sizeof(payload),
                             frame, sizeof(frame)) == sizeof(frame));
    assert(diag_decode_frame(frame, sizeof(frame), &view) == DIAG_DECODE_OK);
    assert(view.version == DIAG_PROTOCOL_VERSION);
    assert(view.type == DIAG_FRAME_TYPE_EVENT);
    assert(view.payload_length == sizeof(payload));
    assert(memcmp(view.payload, payload, sizeof(payload)) == 0);
    frame[sizeof(frame) - 1U] ^= 1U;
    assert(diag_decode_frame(frame, sizeof(frame), &view) == DIAG_DECODE_BAD_CRC);
    assert(diag_encode_event(&event, event_frame, sizeof(event_frame)) ==
           DIAG_EVENT_FRAME_SIZE);
    assert(diag_decode_frame(event_frame, sizeof(event_frame), &view) ==
           DIAG_DECODE_OK);
    assert(view.payload_length == DIAG_EVENT_PAYLOAD_SIZE);
}

static void test_sensor(void)
{
    diag_sensor_state_t sensor = {.zero_capture_pending = true};
    diag_measurement_result_t measurement =
        diag_process_measurement(&sensor, true, false, 2048U);
    int32_t angle = 0;

    assert(measurement.classification == DIAG_CLASS_ZERO_CAPTURED);
    assert(sensor.zero_valid);
    assert(measurement.measurement_valid);
    assert(diag_angle_microdegrees(2059U, sensor.zero_raw_count, true, &angle));
    assert(angle > 900000 && angle < 1000000);
    assert(!diag_angle_microdegrees(4096U, 0U, true, &angle));
}

static void test_timebase_and_scheduler(void)
{
    diag_timebase_t timebase;
    diag_scheduler_t scheduler;
    uint64_t scheduled = 0U;
    uint32_t index = 0U;
    uint32_t lateness = 0U;

    diag_timebase_reset(&timebase);
    assert(diag_timebase_update(&timebase, UINT32_C(0xFFFFFFFE)) ==
           UINT32_C(0xFFFFFFFE));
    assert(diag_timebase_update(&timebase, 3U) ==
           UINT64_C(0x100000003));

    diag_scheduler_init(&scheduler, 100U, DIAG_NOMINAL_PERIOD_US);
    assert(diag_scheduler_take(&scheduler, 99U, &scheduled, &index,
                               &lateness) == DIAG_SCHEDULE_WAIT);
    assert(diag_scheduler_take(&scheduler, 100U, &scheduled, &index,
                               &lateness) == DIAG_SCHEDULE_READ);
    assert(index == 0U && scheduled == 100U && lateness == 0U);
    assert(diag_scheduler_take(&scheduler, 10100U, &scheduled, &index,
                               &lateness) == DIAG_SCHEDULE_MISSED);
    assert(index == 1U && lateness == DIAG_NOMINAL_PERIOD_US);

    diag_scheduler_init(&scheduler, UINT64_MAX - 100U, 5000U);
    assert(diag_scheduler_take(&scheduler, UINT64_MAX - 100U, &scheduled,
                               &index, &lateness) == DIAG_SCHEDULE_OVERFLOW);
}

static void test_statistics_scheduling(void)
{
    diag_scheduler_t scheduler;
    diag_tx_queue_t queue;
    diag_event_budget_t budget;
    uint8_t full[DIAG_UART_TX_RING_SIZE - 1U];
    uint8_t event = 0U;
    uint64_t scheduled;
    uint32_t index;
    uint32_t late;
    uint64_t due = UINT64_C(1000000);

    diag_scheduler_init(&scheduler, 5000U, 5000U);
    for (unsigned n = 0U; n < 800U; ++n)
    {
        const uint64_t slot = UINT64_C(5000) * (n + 1U);
        assert(!diag_scheduler_can_report(&scheduler, DIAG_SCHEDULE_WAIT,
                                          slot, due, 3000U));
        assert(diag_scheduler_take(&scheduler, slot, &scheduled, &index,
                                   &late) == DIAG_SCHEDULE_READ);
        if (slot >= due)
        {
            assert(diag_scheduler_can_report(&scheduler, DIAG_SCHEDULE_READ,
                                             slot + 700U, due, 3000U));
            assert(!diag_scheduler_can_report(&scheduler, DIAG_SCHEDULE_READ,
                                              slot + 2001U, due, 3000U));
            due += UINT64_C(1000000);
        }
    }
    assert(!diag_scheduler_can_report(&scheduler, DIAG_SCHEDULE_READ,
                                      scheduler.next_slot_us, 0U, 3000U));
    diag_scheduler_init(&scheduler, 1000000U, 5000U);
    assert(diag_scheduler_take(&scheduler, 1000000U, &scheduled, &index, &late)
           == DIAG_SCHEDULE_READ);
    assert(!diag_scheduler_can_report(&scheduler, DIAG_SCHEDULE_READ,
                                      1002001U, 1000000U, 3000U));
    assert(diag_scheduler_take(&scheduler, 1005000U, &scheduled, &index, &late)
           == DIAG_SCHEDULE_READ);
    diag_tx_queue_init(&queue);
    memset(full, 0, sizeof(full));
    assert(diag_tx_queue_push(&queue, full, sizeof(full)));
    diag_event_budget_init(&budget, 1005000U, 10U);
    for (unsigned n = 0U; n < 11U; ++n)
    {
        if (diag_event_budget_allow(&budget, 1005000U))
        {
            assert(!diag_tx_queue_push(&queue, &event, 1U));
        }
    }
    assert(queue.drops.dropped_frames == 10U && budget.suppressed_events == 1U);
    assert(diag_scheduler_can_report(&scheduler, DIAG_SCHEDULE_READ,
                                     1005700U, 1000000U, 3000U));
    assert(!diag_scheduler_can_report(&scheduler, DIAG_SCHEDULE_WAIT,
                                      1010000U, 1000000U, 3000U));
    assert(diag_scheduler_take(&scheduler, 1015000U, &scheduled, &index, &late)
           == DIAG_SCHEDULE_MISSED);
    assert(!diag_scheduler_can_report(&scheduler, DIAG_SCHEDULE_MISSED,
                                      1015000U, 1000000U, 3000U));
    diag_scheduler_init(&scheduler, UINT64_C(0x100000000) + 5000U, 5000U);
    assert(diag_scheduler_take(&scheduler, UINT64_C(0x100000000) + 5000U,
                               &scheduled, &index, &late) == DIAG_SCHEDULE_READ);
    assert(diag_scheduler_can_report(&scheduler, DIAG_SCHEDULE_READ,
                                     scheduled + 700U, scheduled, 3000U));
}

static diag_pll_input_t valid_input(uint32_t schedule, uint32_t attempt,
                                    uint64_t scheduled_time,
                                    uint64_t actual_time)
{
    return (diag_pll_input_t){
        .attempted = true,
        .sensor_read_succeeded = true,
        .measurement_valid = true,
        .zero_reference_valid = true,
        .session_index = 1U,
        .schedule_index = schedule,
        .attempt_index = attempt,
        .scheduled_time_us = scheduled_time,
        .actual_time_us = actual_time,
        .theta_rad = 0.0f,
    };
}

static void test_pll_adapter_faults(void)
{
    diag_pll_state_t state;
    diag_pll_input_t input;
    diag_pll_result_t result;

    diag_pll_reset(&state, DIAG_TIMING_TOLERANCE_US);
    input = valid_input(0U, 0U, 1000U, 1100U);
    input.zero_reference_valid = false;
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_ZERO_INVALID);
    assert(!result.estimate.valid && result.reset_event);

    input = valid_input(1U, 1U, 6000U, 6100U);
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_ACCEPTED);
    assert(result.accepted && !result.estimate.valid);
    input = valid_input(2U, 2U, 11000U, 11100U);
    result = diag_pll_update(&state, &input);
    assert(result.accepted && result.status == ADAPTIVE_PLL_INPUT_ACCEPTED);

    input = valid_input(3U, 4U, 16000U, 16100U);
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_ATTEMPT_DISCONTINUITY);
    assert(!result.estimate.valid && result.reset_event);
    input = valid_input(4U, 5U, 21000U, 21100U);
    result = diag_pll_update(&state, &input);
    assert(result.accepted && !result.estimate.valid);

    input = valid_input(5U, 6U, 26000U, 27100U);
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_TIMING_REJECTED);
    assert(!result.timing_accepted && !result.estimate.valid);
    input = valid_input(6U, 7U, 31000U, 32100U);
    result = diag_pll_update(&state, &input);
    assert(result.accepted && result.estimate.valid == false);

    input = valid_input(7U, 8U, 36000U, 37100U);
    input.session_index = 2U;
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_SESSION_DISCONTINUITY);
    assert(!result.estimate.valid);

    input = valid_input(9U, 9U, 46000U, 47100U);
    input.session_index = 2U;
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY);
    assert(!result.estimate.valid);

    input = valid_input(10U, 10U, 51000U, 47100U);
    input.session_index = 2U;
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_TIMESTAMP_DISCONTINUITY);
    assert(!result.timing_accepted && !result.estimate.valid);

    input = valid_input(11U, 11U, 56000U, 52100U);
    input.session_index = 2U;
    input.sensor_read_succeeded = false;
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_SENSOR_FAILURE);
    assert(!result.estimate.valid);

    input = valid_input(12U, 12U, 61000U, 57100U);
    input.session_index = 2U;
    input.theta_rad = NAN;
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_NONFINITE);
    assert(!result.estimate.valid);
}

static void test_counter_and_timer_rollover(void)
{
    diag_pll_state_t state;
    diag_pll_input_t input;
    diag_pll_result_t result;

    diag_pll_reset(&state, DIAG_TIMING_TOLERANCE_US);
    input = valid_input(UINT32_MAX, UINT32_MAX - 1U, 1000U,
                        UINT64_C(0xFFFFFFF0));
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_ACCEPTED);
    input = valid_input(0U, 0U, 6000U,
                        UINT64_C(0xFFFFFFF0) + 5000U);
    result = diag_pll_update(&state, &input);
    assert(result.status == ADAPTIVE_PLL_INPUT_ACCEPTED);
    assert(result.reset_event);
    assert(result.actual_interval_us == 5000U);
}

static void test_statistics(void)
{
    diag_stats_t stats;
    diag_stats_record_t record;
    diag_tx_drop_counters_t drops = {0};

    diag_stats_reset(&stats);
    diag_stats_note_sample(&stats, 500U, 20U, 530U, 4U, false,
                           true, false, false);
    diag_stats_note_interval(&stats, 5000U);
    diag_stats_note_interval(&stats, 5010U);
    diag_stats_snapshot(&stats, 123U, &drops, 0U, 0U, 0U, &record);
    assert(record.sample_count == 1U);
    assert(record.sensor_duration_mean_us == 500U);
    assert(record.interval_mean_us == 5005U);
    assert(record.jitter_mean_us == 5);
    assert(record.jitter_stddev_us == 5U);
    assert(record.jitter_max_abs_us == 10U);

    diag_stats_reset(&stats);
    for (unsigned i = 0U; i < 5U; ++i)
    {
        diag_stats_note_interval(&stats, UINT64_MAX);
    }
    diag_stats_snapshot(&stats, 123U, &drops, 0U, 0U, 0U, &record);
    assert(record.jitter_stddev_us == UINT32_MAX);
}

static void test_tx_queue(void)
{
    diag_tx_queue_t queue;
    uint8_t full[DIAG_UART_TX_RING_SIZE - 1U];
    uint8_t extra = 0x5AU;
    const uint8_t *contiguous = NULL;

    memset(full, 0xA5, sizeof(full));
    diag_tx_queue_init(&queue);
    assert(diag_tx_queue_push(&queue, full, sizeof(full)));
    assert(diag_tx_queue_occupancy(&queue) == sizeof(full));
    assert(!diag_tx_queue_push(&queue, &extra, 1U));
    assert(queue.drops.dropped_frames == 1U);
    assert(queue.drops.dropped_bytes == 1U);
    assert(diag_tx_queue_consume(&queue, sizeof(full) - 7U));
    assert(diag_tx_queue_push(&queue, full, 10U));
    assert(diag_tx_queue_occupancy(&queue) == 17U);
    assert(diag_tx_queue_contiguous(&queue, &contiguous) == 8U);
    assert(contiguous != NULL);
}

int main(void)
{
    test_protocol();
    test_sensor();
    test_timebase_and_scheduler();
    test_statistics_scheduling();
    test_pll_adapter_faults();
    test_counter_and_timer_rollover();
    test_statistics();
    test_tx_queue();
    puts("adaptive PLL passive C component tests passed");
    return 0;
}
