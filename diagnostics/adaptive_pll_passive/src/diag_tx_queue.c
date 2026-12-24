#include "diag_tx_queue.h"

#include <string.h>

void diag_tx_queue_init(diag_tx_queue_t *queue)
{
    if (queue == NULL)
    {
        return;
    }
    memset(queue, 0, sizeof(*queue));
}

uint16_t diag_tx_queue_occupancy(const diag_tx_queue_t *queue)
{
    if (queue == NULL)
    {
        return 0U;
    }
    return queue->head >= queue->tail
               ? (uint16_t)(queue->head - queue->tail)
               : (uint16_t)(DIAG_UART_TX_RING_SIZE - queue->tail + queue->head);
}

bool diag_tx_queue_push(diag_tx_queue_t *queue,
                        const uint8_t *bytes,
                        size_t length)
{
    const uint16_t used = diag_tx_queue_occupancy(queue);
    const size_t available = DIAG_UART_TX_RING_SIZE - 1U - used;

    if (queue == NULL || bytes == NULL || length == 0U ||
        length >= DIAG_UART_TX_RING_SIZE || length > available)
    {
        if (queue != NULL)
        {
            diag_tx_account_drop(&queue->drops,
                                 length > UINT32_MAX ? UINT32_MAX
                                                     : (uint32_t)length);
        }
        return false;
    }
    for (size_t i = 0U; i < length; ++i)
    {
        queue->bytes[queue->head] = bytes[i];
        queue->head = (uint16_t)((queue->head + 1U) % DIAG_UART_TX_RING_SIZE);
    }
    const uint16_t occupancy = diag_tx_queue_occupancy(queue);
    if (occupancy > queue->maximum_occupancy)
    {
        queue->maximum_occupancy = occupancy;
    }
    return true;
}

size_t diag_tx_queue_contiguous(const diag_tx_queue_t *queue,
                                const uint8_t **bytes)
{
    if (queue == NULL || bytes == NULL || queue->head == queue->tail)
    {
        if (bytes != NULL)
        {
            *bytes = NULL;
        }
        return 0U;
    }
    *bytes = &queue->bytes[queue->tail];
    return queue->head > queue->tail
               ? (size_t)(queue->head - queue->tail)
               : (size_t)(DIAG_UART_TX_RING_SIZE - queue->tail);
}

bool diag_tx_queue_consume(diag_tx_queue_t *queue, size_t length)
{
    if (queue == NULL || length == 0U ||
        length > diag_tx_queue_occupancy(queue))
    {
        return false;
    }
    queue->tail = (uint16_t)((queue->tail + length) % DIAG_UART_TX_RING_SIZE);
    return true;
}
