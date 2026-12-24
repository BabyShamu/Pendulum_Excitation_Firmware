#ifndef DIAG_STATS_H
#define DIAG_STATS_H

#include "diag_protocol.h"
#include "diag_tx_stats.h"

#include <stdbool.h>
#include <stdint.h>

typedef struct
{
    uint32_t count;
    uint32_t minimum;
    uint32_t maximum;
    uint64_t sum;
} diag_u32_accumulator_t;

typedef struct
{
    uint32_t count;
    int32_t minimum;
    int32_t maximum;
    int64_t sum;
    uint64_t sum_squares;
    uint32_t maximum_absolute;
    bool overflowed;
} diag_i32_accumulator_t;

typedef struct
{
    diag_u32_accumulator_t sensor_duration;
    diag_u32_accumulator_t adapter_duration;
    diag_u32_accumulator_t total_duration;
    diag_u32_accumulator_t sample_interval;
    diag_i32_accumulator_t jitter;
    uint32_t sample_count;
    uint32_t missed_slots;
    uint32_t sensor_failures;
    uint32_t invalid_measurements;
    uint32_t timing_rejections;
    uint32_t pll_resets;
    uint32_t event_drops;
    uint32_t max_scheduling_lateness_us;
} diag_stats_t;

void diag_stats_reset(diag_stats_t *stats);
void diag_stats_note_sample(diag_stats_t *stats,
                            uint32_t sensor_duration_us,
                            uint32_t adapter_duration_us,
                            uint32_t total_duration_us,
                            uint32_t scheduling_lateness_us,
                            bool sensor_failure,
                            bool measurement_valid,
                            bool timing_rejected,
                            bool pll_reset);
void diag_stats_note_missed_slot(diag_stats_t *stats,
                                 uint32_t scheduling_lateness_us);
void diag_stats_note_interval(diag_stats_t *stats, uint64_t interval_us);
void diag_stats_note_event_drop(diag_stats_t *stats);
void diag_stats_snapshot(const diag_stats_t *stats,
                         uint64_t report_time_offset_us,
                         const diag_tx_drop_counters_t *tx_drops,
                         uint32_t uart_errors,
                         uint32_t event_suppressed,
                         uint16_t max_queue_occupancy,
                         diag_stats_record_t *record);

#endif
