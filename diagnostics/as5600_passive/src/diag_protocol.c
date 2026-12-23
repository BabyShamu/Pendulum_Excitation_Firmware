#include "diag_protocol.h"

#include <limits.h>

static void write_u16_le(uint8_t *destination, uint16_t value)
{
    destination[0] = (uint8_t)(value & 0xFFU);
    destination[1] = (uint8_t)(value >> 8U);
}

static void write_u32_le(uint8_t *destination, uint32_t value)
{
    destination[0] = (uint8_t)(value & 0xFFU);
    destination[1] = (uint8_t)((value >> 8U) & 0xFFU);
    destination[2] = (uint8_t)((value >> 16U) & 0xFFU);
    destination[3] = (uint8_t)(value >> 24U);
}

static uint16_t read_u16_le(const uint8_t *source)
{
    return (uint16_t)((uint16_t)source[0] |
                      ((uint16_t)source[1] << 8U));
}

static uint32_t read_u32_le(const uint8_t *source)
{
    return (uint32_t)source[0] |
           ((uint32_t)source[1] << 8U) |
           ((uint32_t)source[2] << 16U) |
           ((uint32_t)source[3] << 24U);
}

static int32_t read_i32_le(const uint8_t *source)
{
    uint32_t bits = read_u32_le(source);

    if (bits <= INT32_MAX)
    {
        return (int32_t)bits;
    }
    return -1 - (int32_t)(UINT32_MAX - bits);
}

uint16_t diag_crc16_ccitt_false(const uint8_t *data, size_t length)
{
    uint16_t crc = 0xFFFFU;

    if (data == NULL)
    {
        return 0U;
    }

    for (size_t i = 0U; i < length; i++)
    {
        crc ^= (uint16_t)((uint16_t)data[i] << 8U);
        for (uint8_t bit = 0U; bit < 8U; bit++)
        {
            crc = (crc & 0x8000U) != 0U
                      ? (uint16_t)((crc << 1U) ^ 0x1021U)
                      : (uint16_t)(crc << 1U);
        }
    }

    return crc;
}

size_t diag_encode_frame(uint8_t type,
                         const uint8_t *payload,
                         uint16_t payload_length,
                         uint8_t *output,
                         size_t output_capacity)
{
    const size_t frame_length = (size_t)payload_length + DIAG_FRAME_OVERHEAD;
    uint16_t crc;

    if (output == NULL ||
        (payload_length > 0U && payload == NULL) ||
        payload_length > DIAG_FRAME_MAX_PAYLOAD ||
        output_capacity < frame_length)
    {
        return 0U;
    }

    output[0] = DIAG_FRAME_SYNC_0;
    output[1] = DIAG_FRAME_SYNC_1;
    output[2] = DIAG_PROTOCOL_VERSION;
    output[3] = type;
    write_u16_le(&output[4], payload_length);
    for (uint16_t i = 0U; i < payload_length; i++)
    {
        output[DIAG_FRAME_HEADER_SIZE + i] = payload[i];
    }

    crc = diag_crc16_ccitt_false(&output[2],
                                 (size_t)payload_length + 4U);
    write_u16_le(&output[DIAG_FRAME_HEADER_SIZE + payload_length], crc);
    return frame_length;
}

diag_decode_result_t diag_decode_frame(const uint8_t *frame,
                                       size_t frame_length,
                                       diag_frame_view_t *view)
{
    uint16_t payload_length;
    uint16_t received_crc;
    uint16_t computed_crc;

    if (frame == NULL || view == NULL || frame_length < DIAG_FRAME_OVERHEAD)
    {
        return DIAG_DECODE_BAD_ARGUMENT;
    }
    if (frame[0] != DIAG_FRAME_SYNC_0 || frame[1] != DIAG_FRAME_SYNC_1)
    {
        return DIAG_DECODE_BAD_SYNC;
    }
    if (frame[2] != DIAG_PROTOCOL_VERSION)
    {
        return DIAG_DECODE_BAD_VERSION;
    }

    payload_length = read_u16_le(&frame[4]);
    if (payload_length > DIAG_FRAME_MAX_PAYLOAD ||
        frame_length != (size_t)payload_length + DIAG_FRAME_OVERHEAD)
    {
        return DIAG_DECODE_BAD_LENGTH;
    }

    received_crc = read_u16_le(&frame[DIAG_FRAME_HEADER_SIZE + payload_length]);
    computed_crc = diag_crc16_ccitt_false(&frame[2],
                                          (size_t)payload_length + 4U);
    if (received_crc != computed_crc)
    {
        return DIAG_DECODE_BAD_CRC;
    }

    view->version = frame[2];
    view->type = frame[3];
    view->payload_length = payload_length;
    view->payload = &frame[DIAG_FRAME_HEADER_SIZE];
    return DIAG_DECODE_OK;
}

size_t diag_encode_sample(const diag_sample_record_t *record,
                          uint8_t *output,
                          size_t output_capacity)
{
    uint8_t payload[DIAG_SAMPLE_PAYLOAD_SIZE];
    size_t offset = 0U;

    if (record == NULL)
    {
        return 0U;
    }

    write_u32_le(&payload[offset], record->schedule_index);
    offset += 4U;
    write_u32_le(&payload[offset], record->attempt_index);
    offset += 4U;
    write_u32_le(&payload[offset], record->scheduled_time_us);
    offset += 4U;
    write_u32_le(&payload[offset], record->read_start_time_us);
    offset += 4U;
    write_u32_le(&payload[offset], record->read_end_time_us);
    offset += 4U;
    write_u32_le(&payload[offset], record->tx_enqueue_time_us);
    offset += 4U;
    write_u16_le(&payload[offset], record->raw_count);
    offset += 2U;
    write_u16_le(&payload[offset], record->zero_count);
    offset += 2U;
    payload[offset++] = record->flags;
    payload[offset++] = record->classification;
    write_u32_le(&payload[offset], (uint32_t)record->angle_microdegrees);

    return diag_encode_frame(DIAG_FRAME_TYPE_SAMPLE,
                             payload,
                             DIAG_SAMPLE_PAYLOAD_SIZE,
                             output,
                             output_capacity);
}

diag_decode_result_t diag_decode_sample(const uint8_t *payload,
                                        size_t payload_length,
                                        diag_sample_record_t *record)
{
    size_t offset = 0U;

    if (payload == NULL || record == NULL)
    {
        return DIAG_DECODE_BAD_ARGUMENT;
    }
    if (payload_length != DIAG_SAMPLE_PAYLOAD_SIZE)
    {
        return DIAG_DECODE_BAD_PAYLOAD;
    }

    record->schedule_index = read_u32_le(&payload[offset]);
    offset += 4U;
    record->attempt_index = read_u32_le(&payload[offset]);
    offset += 4U;
    record->scheduled_time_us = read_u32_le(&payload[offset]);
    offset += 4U;
    record->read_start_time_us = read_u32_le(&payload[offset]);
    offset += 4U;
    record->read_end_time_us = read_u32_le(&payload[offset]);
    offset += 4U;
    record->tx_enqueue_time_us = read_u32_le(&payload[offset]);
    offset += 4U;
    record->raw_count = read_u16_le(&payload[offset]);
    offset += 2U;
    record->zero_count = read_u16_le(&payload[offset]);
    offset += 2U;
    record->flags = payload[offset++];
    record->classification = payload[offset++];
    record->angle_microdegrees = read_i32_le(&payload[offset]);
    return DIAG_DECODE_OK;
}

size_t diag_encode_session(const diag_session_record_t *record,
                           uint8_t *output,
                           size_t output_capacity)
{
    uint8_t payload[DIAG_SESSION_PAYLOAD_SIZE];
    size_t offset = 0U;

    if (record == NULL)
    {
        return 0U;
    }

    write_u32_le(&payload[offset], record->nominal_period_us);
    offset += 4U;
    write_u32_le(&payload[offset], record->timer_resolution_ns);
    offset += 4U;
    write_u32_le(&payload[offset], record->baud_rate);
    offset += 4U;
    write_u32_le(&payload[offset], record->i2c_timing_register);
    offset += 4U;
    write_u16_le(&payload[offset], record->zero_count);
    offset += 2U;
    payload[offset++] = record->zero_valid;
    payload[offset++] = record->sensor_address_7bit;
    for (size_t i = 0U; i < sizeof(record->build_id); i++)
    {
        payload[offset++] = record->build_id[i];
    }

    return diag_encode_frame(DIAG_FRAME_TYPE_SESSION,
                             payload,
                             DIAG_SESSION_PAYLOAD_SIZE,
                             output,
                             output_capacity);
}

size_t diag_encode_stats(const diag_stats_record_t *record,
                         uint8_t *output,
                         size_t output_capacity)
{
    uint8_t payload[DIAG_STATS_PAYLOAD_SIZE];

    if (record == NULL)
    {
        return 0U;
    }

    write_u32_le(&payload[0], record->schedule_slots);
    write_u32_le(&payload[4], record->read_attempts);
    write_u32_le(&payload[8], record->missed_slots);
    write_u32_le(&payload[12], record->sensor_failures);
    write_u32_le(&payload[16], record->uart_dropped_frames);
    write_u32_le(&payload[20], record->uart_dropped_bytes);
    write_u32_le(&payload[24], record->uart_errors);
    write_u32_le(&payload[28], record->last_tx_complete_time_us);
    write_u32_le(&payload[32], record->tx_completed_bytes);
    return diag_encode_frame(DIAG_FRAME_TYPE_STATS,
                             payload,
                             DIAG_STATS_PAYLOAD_SIZE,
                             output,
                             output_capacity);
}
