#include "diag_stats.h"

#include <limits.h>
#include <stddef.h>

static uint32_t saturating_increment(uint32_t value)
{
    return value == UINT32_MAX ? value : value + 1U;
}

static uint64_t saturating_add_u64(uint64_t left, uint64_t right)
{
    return right > UINT64_MAX - left ? UINT64_MAX : left + right;
}

static void add_u32(diag_u32_accumulator_t *accumulator, uint64_t value)
{
    const uint32_t bounded = value > UINT32_MAX ? UINT32_MAX : (uint32_t)value;

    if (accumulator->count == 0U)
    {
        accumulator->minimum = bounded;
        accumulator->maximum = bounded;
    }
    else
    {
        if (bounded < accumulator->minimum)
        {
            accumulator->minimum = bounded;
        }
        if (bounded > accumulator->maximum)
        {
            accumulator->maximum = bounded;
        }
    }
    if (accumulator->count < UINT32_MAX)
    {
        accumulator->count++;
        accumulator->sum = saturating_add_u64(accumulator->sum, bounded);
    }
}

static void add_jitter(diag_i32_accumulator_t *accumulator, int64_t jitter)
{
    const int32_t bounded = jitter > INT32_MAX
                                ? INT32_MAX
                                : jitter < INT32_MIN ? INT32_MIN : (int32_t)jitter;
    const int64_t square = (int64_t)bounded * bounded;
    const uint32_t absolute = bounded < 0
                                  ? (uint32_t)(-(int64_t)bounded)
                                  : (uint32_t)bounded;

    if (accumulator->count == 0U)
    {
        accumulator->minimum = bounded;
        accumulator->maximum = bounded;
    }
    else
    {
        if (bounded < accumulator->minimum)
        {
            accumulator->minimum = bounded;
        }
        if (bounded > accumulator->maximum)
        {
            accumulator->maximum = bounded;
        }
    }
    if (absolute > accumulator->maximum_absolute)
    {
        accumulator->maximum_absolute = absolute;
    }
    if (accumulator->count < UINT32_MAX)
    {
        accumulator->count++;
        if (bounded > 0 && accumulator->sum > INT64_MAX - bounded)
        {
            accumulator->sum = INT64_MAX;
        }
        else if (bounded < 0 && accumulator->sum < INT64_MIN - bounded)
        {
            accumulator->sum = INT64_MIN;
        }
        else
        {
            accumulator->sum += bounded;
        }
        if ((uint64_t)square > UINT64_MAX - accumulator->sum_squares)
        {
            accumulator->overflowed = true;
        }
        accumulator->sum_squares = saturating_add_u64(
            accumulator->sum_squares, (uint64_t)square);
    }
    else
    {
        accumulator->overflowed = true;
    }
}

static uint32_t mean_u32(const diag_u32_accumulator_t *accumulator)
{
    return accumulator->count == 0U
               ? 0U
               : (uint32_t)(accumulator->sum / accumulator->count);
}

static uint64_t integer_sqrt(uint64_t value)
{
    uint64_t result = 0U;
    uint64_t bit = UINT64_C(1) << 62U;

    while (bit > value)
    {
        bit >>= 2U;
    }
    while (bit != 0U)
    {
        if (value >= result + bit)
        {
            value -= result + bit;
            result = (result >> 1U) + bit;
        }
        else
        {
            result >>= 1U;
        }
        bit >>= 2U;
    }
    return result;
}

static uint32_t jitter_stddev(const diag_i32_accumulator_t *accumulator)
{
    int64_t signed_mean;
    uint64_t mean;
    uint64_t mean_square;
    uint64_t variance;

    if (accumulator->count == 0U)
    {
        return 0U;
    }
    if (accumulator->overflowed)
    {
        return UINT32_MAX;
    }
    signed_mean = accumulator->sum / (int64_t)accumulator->count;
    mean = signed_mean < 0 ? (uint64_t)(-signed_mean)
                           : (uint64_t)signed_mean;
    mean_square = accumulator->sum_squares / accumulator->count;
    variance = mean_square > mean * mean ? mean_square - mean * mean : 0U;
    return (uint32_t)integer_sqrt(variance);
}

void diag_stats_reset(diag_stats_t *stats)
{
    if (stats == NULL)
    {
        return;
    }
    *stats = (diag_stats_t){0};
}

void diag_stats_note_sample(diag_stats_t *stats,
                            uint32_t sensor_duration_us,
                            uint32_t adapter_duration_us,
                            uint32_t total_duration_us,
                            uint32_t scheduling_lateness_us,
                            bool sensor_failure,
                            bool measurement_valid,
                            bool timing_rejected,
                            bool pll_reset)
{
    if (stats == NULL)
    {
        return;
    }
    add_u32(&stats->sensor_duration, sensor_duration_us);
    add_u32(&stats->adapter_duration, adapter_duration_us);
    add_u32(&stats->total_duration, total_duration_us);
    stats->sample_count = saturating_increment(stats->sample_count);
    if (scheduling_lateness_us > stats->max_scheduling_lateness_us)
    {
        stats->max_scheduling_lateness_us = scheduling_lateness_us;
    }
    if (sensor_failure)
    {
        stats->sensor_failures = saturating_increment(stats->sensor_failures);
    }
    if (!measurement_valid)
    {
        stats->invalid_measurements =
            saturating_increment(stats->invalid_measurements);
    }
    if (timing_rejected)
    {
        stats->timing_rejections = saturating_increment(stats->timing_rejections);
    }
    if (pll_reset)
    {
        stats->pll_resets = saturating_increment(stats->pll_resets);
    }
}

void diag_stats_note_missed_slot(diag_stats_t *stats,
                                 uint32_t scheduling_lateness_us)
{
    if (stats == NULL)
    {
        return;
    }
    stats->missed_slots = saturating_increment(stats->missed_slots);
    if (scheduling_lateness_us > stats->max_scheduling_lateness_us)
    {
        stats->max_scheduling_lateness_us = scheduling_lateness_us;
    }
}

void diag_stats_note_interval(diag_stats_t *stats, uint64_t interval_us)
{
    int64_t jitter;

    if (stats == NULL)
    {
        return;
    }
    add_u32(&stats->sample_interval, interval_us);
    if (interval_us > (uint64_t)INT32_MAX + DIAG_NOMINAL_PERIOD_US)
    {
        jitter = INT64_MAX;
    }
    else
    {
        jitter = (int64_t)interval_us - (int64_t)DIAG_NOMINAL_PERIOD_US;
    }
    add_jitter(&stats->jitter, jitter);
}

void diag_stats_note_event_drop(diag_stats_t *stats)
{
    if (stats != NULL)
    {
        stats->event_drops = saturating_increment(stats->event_drops);
    }
}

void diag_stats_snapshot(const diag_stats_t *stats,
                         uint64_t report_time_offset_us,
                         const diag_tx_drop_counters_t *tx_drops,
                         uint32_t uart_errors,
                         uint32_t event_suppressed,
                         uint16_t max_queue_occupancy,
                         diag_stats_record_t *record)
{
    if (stats == NULL || tx_drops == NULL || record == NULL)
    {
        return;
    }
    *record = (diag_stats_record_t){
        .report_time_offset_us = report_time_offset_us,
        .sample_count = stats->sample_count,
        .sensor_duration_min_us = stats->sensor_duration.minimum,
        .sensor_duration_mean_us = mean_u32(&stats->sensor_duration),
        .sensor_duration_max_us = stats->sensor_duration.maximum,
        .adapter_duration_min_us = stats->adapter_duration.minimum,
        .adapter_duration_mean_us = mean_u32(&stats->adapter_duration),
        .adapter_duration_max_us = stats->adapter_duration.maximum,
        .total_duration_min_us = stats->total_duration.minimum,
        .total_duration_mean_us = mean_u32(&stats->total_duration),
        .total_duration_max_us = stats->total_duration.maximum,
        .interval_min_us = stats->sample_interval.minimum,
        .interval_mean_us = mean_u32(&stats->sample_interval),
        .interval_max_us = stats->sample_interval.maximum,
        .jitter_mean_us = stats->jitter.count == 0U
                              ? 0
                              : (int32_t)(stats->jitter.sum /
                                          (int64_t)stats->jitter.count),
        .jitter_stddev_us = jitter_stddev(&stats->jitter),
        .jitter_max_abs_us = stats->jitter.maximum_absolute,
        .max_scheduling_lateness_us = stats->max_scheduling_lateness_us,
        .missed_slots = stats->missed_slots,
        .sensor_failures = stats->sensor_failures,
        .invalid_measurements = stats->invalid_measurements,
        .timing_rejections = stats->timing_rejections,
        .pll_resets = stats->pll_resets,
        .uart_dropped_frames = tx_drops->dropped_frames,
        .uart_dropped_bytes = tx_drops->dropped_bytes,
        .uart_errors = uart_errors,
        .event_drops = stats->event_drops,
        .event_suppressed = event_suppressed,
        .max_tx_queue_occupancy = max_queue_occupancy,
    };
}
