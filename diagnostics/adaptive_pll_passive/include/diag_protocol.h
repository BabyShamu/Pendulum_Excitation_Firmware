#ifndef DIAG_PROTOCOL_H
#define DIAG_PROTOCOL_H

#include <stddef.h>
#include <stdint.h>

#define DIAG_PROTOCOL_VERSION 2U
#define DIAG_FRAME_SYNC_0 0xA5U
#define DIAG_FRAME_SYNC_1 0x5AU
#define DIAG_FRAME_HEADER_SIZE 6U
#define DIAG_FRAME_CRC_SIZE 2U
#define DIAG_FRAME_OVERHEAD (DIAG_FRAME_HEADER_SIZE + DIAG_FRAME_CRC_SIZE)
#define DIAG_FRAME_MAX_PAYLOAD 160U
#define DIAG_SAMPLE_PAYLOAD_SIZE 34U
#define DIAG_SESSION_PAYLOAD_SIZE 81U
#define DIAG_EVENT_PAYLOAD_SIZE 22U
#define DIAG_STATS_PAYLOAD_SIZE 118U
#define DIAG_SAMPLE_FRAME_SIZE (DIAG_FRAME_OVERHEAD + DIAG_SAMPLE_PAYLOAD_SIZE)
#define DIAG_SESSION_FRAME_SIZE (DIAG_FRAME_OVERHEAD + DIAG_SESSION_PAYLOAD_SIZE)
#define DIAG_EVENT_FRAME_SIZE (DIAG_FRAME_OVERHEAD + DIAG_EVENT_PAYLOAD_SIZE)
#define DIAG_STATS_FRAME_SIZE (DIAG_FRAME_OVERHEAD + DIAG_STATS_PAYLOAD_SIZE)

#define DIAG_NOMINAL_PERIOD_US 5000U
#define DIAG_TIMING_TOLERANCE_US 60U
#define DIAG_TIMER_RESOLUTION_NS 1000U
#define DIAG_UART_BAUD_RATE 115200U
#define DIAG_TIMESTAMP48_MAX UINT64_C(0xFFFFFFFFFFFF)

#define DIAG_RAW_COUNT_MISSING 0xFFFFU
#define DIAG_ATTEMPT_INDEX_MISSING UINT32_MAX
#define DIAG_TIMESTAMP_MISSING DIAG_TIMESTAMP48_MAX

#define DIAG_SAMPLE_SENSOR_STATUS_MASK 0x07U
#define DIAG_SAMPLE_FLAG_ATTEMPTED 0x08U
#define DIAG_SAMPLE_FLAG_ZERO_VALID 0x10U
#define DIAG_SAMPLE_FLAG_MEASUREMENT_VALID 0x20U
#define DIAG_SAMPLE_FLAG_PLL_VALID 0x40U
#define DIAG_SAMPLE_FLAG_TIMING_ACCEPTED 0x80U

typedef enum
{
    DIAG_FRAME_TYPE_SESSION = 1U,
    DIAG_FRAME_TYPE_SAMPLE = 2U,
    DIAG_FRAME_TYPE_STATS = 3U,
    DIAG_FRAME_TYPE_EVENT = 4U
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

typedef enum
{
    DIAG_EVENT_ZERO_CAPTURED = 1U,
    DIAG_EVENT_ZERO_CHANGED = 2U,
    DIAG_EVENT_PLL_RESET = 3U,
    DIAG_EVENT_SENSOR_FAULT = 4U
} diag_event_type_t;

typedef struct
{
    uint32_t schedule_index;
    uint32_t attempt_index;
    uint64_t actual_time_offset_us;
    uint16_t raw_count;
    float theta_rad;
    float phase_rad;
    float frequency_rad_s;
    float amplitude_rad;
    uint8_t flags_status;
    uint8_t adapter_status;
} diag_sample_record_t;

typedef struct
{
    uint64_t session_time_origin_us;
    uint64_t schedule_time_origin_us;
    uint32_t session_id;
    uint32_t schedule_origin_index;
    uint32_t attempt_origin_index;
    uint32_t nominal_period_us;
    uint32_t timer_resolution_ns;
    uint32_t baud_rate;
    uint32_t i2c_timing_register;
    uint32_t timing_tolerance_us;
    uint16_t zero_count;
    uint16_t max_step_counts;
    uint8_t flags;
    uint8_t sensor_address_7bit;
    uint8_t sensor_angle_register;
    uint8_t board_id;
    uint8_t resolution_bits;
    char estimator_config_id[8];
    char build_id[16];
} diag_session_record_t;

typedef struct
{
    uint64_t actual_time_offset_us;
    uint32_t schedule_index;
    uint32_t attempt_index;
    uint16_t event_index;
    uint16_t value;
    uint8_t type;
    uint8_t sensor_status;
    uint8_t adapter_status;
    uint8_t flags;
} diag_event_record_t;

typedef struct
{
    uint64_t report_time_offset_us;
    uint32_t sample_count;
    uint32_t sensor_duration_min_us;
    uint32_t sensor_duration_mean_us;
    uint32_t sensor_duration_max_us;
    uint32_t adapter_duration_min_us;
    uint32_t adapter_duration_mean_us;
    uint32_t adapter_duration_max_us;
    uint32_t total_duration_min_us;
    uint32_t total_duration_mean_us;
    uint32_t total_duration_max_us;
    uint32_t interval_min_us;
    uint32_t interval_mean_us;
    uint32_t interval_max_us;
    int32_t jitter_mean_us;
    uint32_t jitter_stddev_us;
    uint32_t jitter_max_abs_us;
    uint32_t max_scheduling_lateness_us;
    uint32_t missed_slots;
    uint32_t sensor_failures;
    uint32_t invalid_measurements;
    uint32_t timing_rejections;
    uint32_t pll_resets;
    uint32_t uart_dropped_frames;
    uint32_t uart_dropped_bytes;
    uint32_t uart_errors;
    uint32_t event_drops;
    uint32_t event_suppressed;
    uint16_t max_tx_queue_occupancy;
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
    DIAG_DECODE_BAD_CRC = -5
} diag_decode_result_t;

uint16_t diag_crc16_ccitt_false(const uint8_t *data, size_t length);
size_t diag_encode_frame(uint8_t type, const uint8_t *payload,
                         uint16_t payload_length, uint8_t *output,
                         size_t output_capacity);
diag_decode_result_t diag_decode_frame(const uint8_t *frame,
                                       size_t frame_length,
                                       diag_frame_view_t *view);
size_t diag_encode_sample(const diag_sample_record_t *record,
                          uint8_t *output, size_t output_capacity);
size_t diag_encode_session(const diag_session_record_t *record,
                           uint8_t *output, size_t output_capacity);
size_t diag_encode_event(const diag_event_record_t *record,
                         uint8_t *output, size_t output_capacity);
size_t diag_encode_stats(const diag_stats_record_t *record,
                         uint8_t *output, size_t output_capacity);

#endif