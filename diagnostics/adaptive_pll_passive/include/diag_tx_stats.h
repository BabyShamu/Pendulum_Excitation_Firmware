#ifndef DIAG_TX_STATS_H
#define DIAG_TX_STATS_H

#include <stdbool.h>
#include <stdint.h>

typedef struct
{
    uint32_t dropped_frames;
    uint32_t dropped_bytes;
} diag_tx_drop_counters_t;

typedef struct
{
    uint64_t window_start_us;
    uint32_t events_in_window;
    uint32_t maximum_events_per_second;
    uint32_t suppressed_events;
} diag_event_budget_t;

void diag_tx_account_drop(diag_tx_drop_counters_t *counters,
                          uint32_t dropped_bytes);
void diag_event_budget_init(diag_event_budget_t *budget,
                            uint64_t now_us,
                            uint32_t maximum_events_per_second);
bool diag_event_budget_allow(diag_event_budget_t *budget, uint64_t now_us);

#endif