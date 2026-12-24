#ifndef DIAG_TX_QUEUE_H
#define DIAG_TX_QUEUE_H

#include "diag_tx_stats.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define DIAG_UART_TX_RING_SIZE 2048U

typedef struct
{
    uint8_t bytes[DIAG_UART_TX_RING_SIZE];
    uint16_t head;
    uint16_t tail;
    uint16_t maximum_occupancy;
    diag_tx_drop_counters_t drops;
} diag_tx_queue_t;

void diag_tx_queue_init(diag_tx_queue_t *queue);
bool diag_tx_queue_push(diag_tx_queue_t *queue,
                        const uint8_t *bytes,
                        size_t length);
size_t diag_tx_queue_contiguous(const diag_tx_queue_t *queue,
                                const uint8_t **bytes);
bool diag_tx_queue_consume(diag_tx_queue_t *queue, size_t length);
uint16_t diag_tx_queue_occupancy(const diag_tx_queue_t *queue);

#endif
