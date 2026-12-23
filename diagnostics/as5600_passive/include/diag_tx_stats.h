#ifndef DIAG_TX_STATS_H
#define DIAG_TX_STATS_H

#include <stddef.h>
#include <stdint.h>

typedef struct
{
    uint32_t dropped_frames;
    uint32_t dropped_bytes;
} diag_tx_drop_counters_t;

void diag_tx_account_drop(diag_tx_drop_counters_t *counters,
                          uint32_t dropped_bytes);

#endif
