#include "diag_protocol.h"

#include <float.h>
#include <limits.h>
#include <string.h>

_Static_assert(sizeof(float) == 4U, "telemetry requires IEEE-754 binary32");
_Static_assert(FLT_RADIX == 2 && FLT_MANT_DIG == 24 && FLT_MAX_EXP == 128,
               "telemetry requires IEEE-754 binary32");

static void write_u16(uint8_t *out, uint16_t value)
{
    out[0] = (uint8_t)value;
    out[1] = (uint8_t)(value >> 8U);
}

static void write_u32(uint8_t *out, uint32_t value)
{
    out[0] = (uint8_t)value;
    out[1] = (uint8_t)(value >> 8U);
    out[2] = (uint8_t)(value >> 16U);
    out[3] = (uint8_t)(value >> 24U);
}

static void write_u48(uint8_t *out, uint64_t value)
{
    for (uint8_t i = 0U; i < 6U; ++i)
    {
        out[i] = (uint8_t)(value >> (8U * i));
    }
}

static void write_u64(uint8_t *out, uint64_t value)
{
    write_u32(out, (uint32_t)value);
    write_u32(&out[4], (uint32_t)(value >> 32U));
}

static void write_float(uint8_t *out, float value)
{
    uint32_t bits;
    memcpy(&bits, &value, sizeof(bits));
    write_u32(out, bits);
}

static uint16_t read_u16(const uint8_t *in)
{
    return (uint16_t)((uint16_t)in[0] | ((uint16_t)in[1] << 8U));
}

uint16_t diag_crc16_ccitt_false(const uint8_t *data, size_t length)
{
    uint16_t crc = 0xFFFFU;

    if (data == NULL)
    {
        return 0U;
    }
    for (size_t i = 0U; i < length; ++i)
    {
        crc ^= (uint16_t)((uint16_t)data[i] << 8U);
        for (uint8_t bit = 0U; bit < 8U; ++bit)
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
    const size_t length = (size_t)payload_length + DIAG_FRAME_OVERHEAD;
    uint16_t crc;

    if (output == NULL || (payload_length > 0U && payload == NULL) ||
        payload_length > DIAG_FRAME_MAX_PAYLOAD || output_capacity < length)
    {
        return 0U;
    }
    output[0] = DIAG_FRAME_SYNC_0;
    output[1] = DIAG_FRAME_SYNC_1;
    output[2] = DIAG_PROTOCOL_VERSION;
    output[3] = type;
    write_u16(&output[4], payload_length);
    if (payload_length > 0U)
    {
        memcpy(&output[DIAG_FRAME_HEADER_SIZE], payload, payload_length);
    }
    crc = diag_crc16_ccitt_false(&output[2], (size_t)payload_length + 4U);
    write_u16(&output[DIAG_FRAME_HEADER_SIZE + payload_length], crc);
    return length;
}

diag_decode_result_t diag_decode_frame(const uint8_t *frame,
                                       size_t frame_length,
                                       diag_frame_view_t *view)
{
    uint16_t payload_length;
    uint16_t expected_crc;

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
    payload_length = read_u16(&frame[4]);
    if (payload_length > DIAG_FRAME_MAX_PAYLOAD ||
        frame_length != (size_t)payload_length + DIAG_FRAME_OVERHEAD)
    {
        return DIAG_DECODE_BAD_LENGTH;
    }
    expected_crc = read_u16(&frame[DIAG_FRAME_HEADER_SIZE + payload_length]);
    if (expected_crc != diag_crc16_ccitt_false(
                            &frame[2], (size_t)payload_length + 4U))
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

    if (record == NULL ||
        (record->actual_time_offset_us != DIAG_TIMESTAMP_MISSING &&
         record->actual_time_offset_us >= DIAG_TIMESTAMP48_MAX))
    {
        return 0U;
    }
    write_u32(&payload[offset], record->schedule_index);
    offset += 4U;
    write_u32(&payload[offset], record->attempt_index);
    offset += 4U;
    write_u48(&payload[offset], record->actual_time_offset_us);
    offset += 6U;
    write_u16(&payload[offset], record->raw_count);
    offset += 2U;
    write_float(&payload[offset], record->theta_rad);
    offset += 4U;
    write_float(&payload[offset], record->phase_rad);
    offset += 4U;
    write_float(&payload[offset], record->frequency_rad_s);
    offset += 4U;
    write_float(&payload[offset], record->amplitude_rad);
    offset += 4U;
    payload[offset++] = record->flags_status;
    payload[offset] = record->adapter_status;
    return diag_encode_frame(DIAG_FRAME_TYPE_SAMPLE, payload,
                             DIAG_SAMPLE_PAYLOAD_SIZE, output,
                             output_capacity);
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
    write_u64(&payload[offset], record->session_time_origin_us);
    offset += 8U;
    write_u64(&payload[offset], record->schedule_time_origin_us);
    offset += 8U;
    write_u32(&payload[offset], record->session_id);
    offset += 4U;
    write_u32(&payload[offset], record->schedule_origin_index);
    offset += 4U;
    write_u32(&payload[offset], record->attempt_origin_index);
    offset += 4U;
    write_u32(&payload[offset], record->nominal_period_us);
    offset += 4U;
    write_u32(&payload[offset], record->timer_resolution_ns);
    offset += 4U;
    write_u32(&payload[offset], record->baud_rate);
    offset += 4U;
    write_u32(&payload[offset], record->i2c_timing_register);
    offset += 4U;
    write_u32(&payload[offset], record->timing_tolerance_us);
    offset += 4U;
    write_u16(&payload[offset], record->zero_count);
    offset += 2U;
    payload[offset++] = record->flags;
    payload[offset++] = record->sensor_address_7bit;
    payload[offset++] = record->sensor_angle_register;
    write_u16(&payload[offset], record->max_step_counts);
    offset += 2U;
    payload[offset++] = record->board_id;
    payload[offset++] = record->resolution_bits;
    memcpy(&payload[offset], record->estimator_config_id,
           sizeof(record->estimator_config_id));
    offset += sizeof(record->estimator_config_id);
    memcpy(&payload[offset], record->build_id, sizeof(record->build_id));
    return diag_encode_frame(DIAG_FRAME_TYPE_SESSION, payload,
                             DIAG_SESSION_PAYLOAD_SIZE, output,
                             output_capacity);
}

size_t diag_encode_event(const diag_event_record_t *record,
                         uint8_t *output,
                         size_t output_capacity)
{
    uint8_t payload[DIAG_EVENT_PAYLOAD_SIZE];
    size_t offset = 0U;

    if (record == NULL ||
        (record->actual_time_offset_us != DIAG_TIMESTAMP_MISSING &&
         record->actual_time_offset_us >= DIAG_TIMESTAMP48_MAX))
    {
        return 0U;
    }
    payload[offset++] = record->type;
    payload[offset++] = record->sensor_status;
    payload[offset++] = record->adapter_status;
    payload[offset++] = record->flags;
    write_u32(&payload[offset], record->schedule_index);
    offset += 4U;
    write_u32(&payload[offset], record->attempt_index);
    offset += 4U;
    write_u48(&payload[offset], record->actual_time_offset_us);
    offset += 6U;
    write_u16(&payload[offset], record->event_index);
    offset += 2U;
    write_u16(&payload[offset], record->value);
    return diag_encode_frame(DIAG_FRAME_TYPE_EVENT, payload,
                             DIAG_EVENT_PAYLOAD_SIZE, output,
                             output_capacity);
}

size_t diag_encode_stats(const diag_stats_record_t *record,
                         uint8_t *output,
                         size_t output_capacity)
{
    uint8_t payload[DIAG_STATS_PAYLOAD_SIZE];
    size_t offset = 0U;

    if (record == NULL)
    {
        return 0U;
    }
    write_u64(&payload[offset], record->report_time_offset_us);
    offset += 8U;
#define WRITE_STAT(value)               \
    do                                  \
    {                                   \
        write_u32(&payload[offset], (value)); \
        offset += 4U;                   \
    } while (0)
    WRITE_STAT(record->sample_count);
    WRITE_STAT(record->sensor_duration_min_us);
    WRITE_STAT(record->sensor_duration_mean_us);
    WRITE_STAT(record->sensor_duration_max_us);
    WRITE_STAT(record->adapter_duration_min_us);
    WRITE_STAT(record->adapter_duration_mean_us);
    WRITE_STAT(record->adapter_duration_max_us);
    WRITE_STAT(record->total_duration_min_us);
    WRITE_STAT(record->total_duration_mean_us);
    WRITE_STAT(record->total_duration_max_us);
    WRITE_STAT(record->interval_min_us);
    WRITE_STAT(record->interval_mean_us);
    WRITE_STAT(record->interval_max_us);
    write_u32(&payload[offset], (uint32_t)record->jitter_mean_us);
    offset += 4U;
    WRITE_STAT(record->jitter_stddev_us);
    WRITE_STAT(record->jitter_max_abs_us);
    WRITE_STAT(record->max_scheduling_lateness_us);
    WRITE_STAT(record->missed_slots);
    WRITE_STAT(record->sensor_failures);
    WRITE_STAT(record->invalid_measurements);
    WRITE_STAT(record->timing_rejections);
    WRITE_STAT(record->pll_resets);
    WRITE_STAT(record->uart_dropped_frames);
    WRITE_STAT(record->uart_dropped_bytes);
    WRITE_STAT(record->uart_errors);
    WRITE_STAT(record->event_drops);
    WRITE_STAT(record->event_suppressed);
#undef WRITE_STAT
    write_u16(&payload[offset], record->max_tx_queue_occupancy);
    return diag_encode_frame(DIAG_FRAME_TYPE_STATS, payload,
                             DIAG_STATS_PAYLOAD_SIZE, output,
                             output_capacity);
}