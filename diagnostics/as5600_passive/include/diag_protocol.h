#ifndef DIAG_PROTOCOL_H
#define DIAG_PROTOCOL_H

#include <stddef.h>
#include <stdint.h>

#define DIAG_PROTOCOL_VERSION 1U
#define DIAG_FRAME_SYNC_0 0xA5U
#define DIAG_FRAME_SYNC_1 0x5AU
#define DIAG_FRAME_HEADER_SIZE 6U
#define DIAG_FRAME_CRC_SIZE 2U
#define DIAG_FRAME_OVERHEAD (DIAG_FRAME_HEADER_SIZE + DIAG_FRAME_CRC_SIZE)
#define DIAG_FRAME_MAX_PAYLOAD 64U
#define DIAG_SAMPLE_PAYLOAD_SIZE 34U
#define DIAG_SESSION_PAYLOAD_SIZE 36U
#define DIAG_STATS_PAYLOAD_SIZE 36U

#define DIAG_SAMPLE_FLAG_ATTEMPTED 0x01U
#define DIAG_SAMPLE_FLAG_ZERO_VALID 0x02U
#define DIAG_SAMPLE_FLAG_MEASUREMENT_VALID 0x04U

#define DIAG_RAW_COUNT_MISSING 0xFFFFU
#define DIAG_ANGLE_MISSING INT32_MIN
#define DIAG_ATTEMPT_INDEX_MISSING UINT32_MAX

typedef enum
{
    DIAG_FRAME_TYPE_SESSION = 1U,
    DIAG_FRAME_TYPE_SAMPLE = 2U,
    DIAG_FRAME_TYPE_STATS = 3U
} diag_frame_type_t;

typedef enum
{
    DIAG_CLASS_OK = 0U,
    DIAG_CLASS_I2C_ERROR = 1U,
    DIAG_CLASS_I2C_TIMEOUT = 2U,
    DIAG_CLASS_PLAUSIBILITY_REJECTED = 3U,
    DIAG_CLASS_ZERO_INVALID = 4U,
    DIAG_CLASS_MISSED_SLOT = 5U,
    DIAG_CLASS_ZERO_CAPTURED = 6U,
    DIAG_CLASS_RAW_INVALID = 7U
} diag_classification_t;

typedef struct
{
    uint32_t schedule_index;
    uint32_t attempt_index;
    uint32_t scheduled_time_us;
    uint32_t read_start_time_us;
    uint32_t read_end_time_us;
    uint32_t tx_enqueue_time_us;
    uint16_t raw_count;
    uint16_t zero_count;
    uint8_t flags;
    uint8_t classification;
    int32_t angle_microdegrees;
} diag_sample_record_t;

typedef struct
{
    uint32_t nominal_period_us;
    uint32_t timer_resolution_ns;
    uint32_t baud_rate;
    uint32_t i2c_timing_register;
    uint16_t zero_count;
    uint8_t zero_valid;
    uint8_t sensor_address_7bit;
    uint8_t build_id[16];
} diag_session_record_t;

typedef struct
{
    uint32_t schedule_slots;
    uint32_t read_attempts;
    uint32_t missed_slots;
    uint32_t sensor_failures;
    uint32_t uart_dropped_frames;
    uint32_t uart_dropped_bytes;
    uint32_t uart_errors;
    uint32_t last_tx_complete_time_us;
    uint32_t tx_completed_bytes;
} diag_stats_record_t;

typedef struct
{
    uint8_t version;
    uint8_t type;
    uint16_t payload_length;
    const uint8_t *payload;
} diag_frame_view_t;

typedef enum
{
    DIAG_DECODE_OK = 0,
    DIAG_DECODE_BAD_ARGUMENT = -1,
    DIAG_DECODE_BAD_SYNC = -2,
    DIAG_DECODE_BAD_VERSION = -3,
    DIAG_DECODE_BAD_LENGTH = -4,
    DIAG_DECODE_BAD_CRC = -5,
    DIAG_DECODE_BAD_PAYLOAD = -6
} diag_decode_result_t;

uint16_t diag_crc16_ccitt_false(const uint8_t *data, size_t length);
size_t diag_encode_frame(uint8_t type,
                         const uint8_t *payload,
                         uint16_t payload_length,
                         uint8_t *output,
                         size_t output_capacity);
diag_decode_result_t diag_decode_frame(const uint8_t *frame,
                                       size_t frame_length,
                                       diag_frame_view_t *view);
size_t diag_encode_sample(const diag_sample_record_t *record,
                          uint8_t *output,
                          size_t output_capacity);
diag_decode_result_t diag_decode_sample(const uint8_t *payload,
                                        size_t payload_length,
                                        diag_sample_record_t *record);
size_t diag_encode_session(const diag_session_record_t *record,
                           uint8_t *output,
                           size_t output_capacity);
size_t diag_encode_stats(const diag_stats_record_t *record,
                         uint8_t *output,
                         size_t output_capacity);

#endif
