#include "diag_tx_stats.h"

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
