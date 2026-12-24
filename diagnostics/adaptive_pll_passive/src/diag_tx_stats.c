#include "diag_tx_stats.h"

#include <limits.h>
#include <stddef.h>

void diag_tx_account_drop(diag_tx_drop_counters_t *counters,
                          uint32_t dropped_bytes)
{
    if (counters == NULL)
    {
        return;
    }
    if (counters->dropped_frames < UINT32_MAX)
    {
        counters->dropped_frames++;
    }
    if (dropped_bytes > UINT32_MAX - counters->dropped_bytes)
    {
        counters->dropped_bytes = UINT32_MAX;
    }
    else
    {
        counters->dropped_bytes += dropped_bytes;
    }
}

void diag_event_budget_init(diag_event_budget_t *budget,
                            uint64_t now_us,
                            uint32_t maximum_events_per_second)
{
    if (budget == NULL)
    {
        return;
    }
    budget->window_start_us = now_us;
    budget->events_in_window = 0U;
    budget->maximum_events_per_second = maximum_events_per_second;
    budget->suppressed_events = 0U;
}

bool diag_event_budget_allow(diag_event_budget_t *budget, uint64_t now_us)
{
    if (budget == NULL || budget->maximum_events_per_second == 0U)
    {
        return false;
    }
    if (now_us < budget->window_start_us ||
        now_us - budget->window_start_us >= UINT64_C(1000000))
    {
        budget->window_start_us = now_us;
        budget->events_in_window = 0U;
    }
    if (budget->events_in_window >= budget->maximum_events_per_second)
    {
        if (budget->suppressed_events < UINT32_MAX)
        {
            budget->suppressed_events++;
        }
        return false;
    }
    budget->events_in_window++;
    return true;
}