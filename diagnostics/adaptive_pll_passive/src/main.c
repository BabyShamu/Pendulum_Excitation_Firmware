#include "diag_build_id.h"
#include "diag_pll_integration.h"
#include "diag_protocol.h"
#include "diag_scheduler.h"
#include "diag_sensor.h"
#include "diag_stats.h"
#include "diag_timebase.h"
#include "diag_tx_queue.h"
#include "diag_tx_stats.h"

#include "stm32g4xx_hal.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define DIAG_I2C_ADDRESS_7BIT 0x36U
#define DIAG_I2C_TIMING_REGISTER 0x00303D5BU
#define DIAG_I2C_TIMEOUT_MS 3U
#define DIAG_STATS_PERIOD_US UINT64_C(1000000)
#define DIAG_STATS_MIN_SLACK_US 3000U
#define DIAG_MAX_FRAME_SIZE (DIAG_FRAME_OVERHEAD + DIAG_FRAME_MAX_PAYLOAD)
#define DIAG_MAX_EVENTS_PER_SECOND 10U
#define DIAG_BOARD_ID_NUCLEO_G474RE 1U
#define DIAG_RESOLUTION_BITS 12U
#define DIAG_ESTIMATOR_CONFIG_ID "PLL1C001"

I2C_HandleTypeDef hi2c1;
UART_HandleTypeDef huart2;

static diag_timebase_t g_timebase;
static diag_scheduler_t g_scheduler;
static diag_sensor_state_t g_sensor;
static diag_pll_state_t g_pll;
static diag_stats_t g_stats;
static diag_tx_queue_t g_tx_queue;
static diag_event_budget_t g_event_budget;
static diag_session_record_t g_session;

static volatile uint8_t g_uart_rx_byte;
static volatile uint8_t g_uart_tx_busy;
static volatile size_t g_uart_tx_in_flight;
static volatile uint32_t g_uart_errors;
static volatile uint8_t g_zero_command_requested;
static uint8_t g_zero_command_state;
static uint8_t g_i2c_ready;
static uint64_t g_session_time_origin_us;
static uint64_t g_next_stats_us;
static uint32_t g_attempt_index;
static uint16_t g_event_index;
static uint8_t g_frame_buffer[DIAG_MAX_FRAME_SIZE];

static uint64_t diagnostic_now_us(void);
static void diagnostic_error_handler(void);
static void diagnostic_tx_kick(void);
static bool diagnostic_queue_frame(size_t length);
static void diagnostic_queue_session(void);
static void diagnostic_start_new_session(uint64_t now_us,
                                         uint64_t scheduled_time_us,
                                         uint32_t schedule_index,
                                         uint32_t attempt_index);
static void diagnostic_queue_event(uint8_t type,
                                   uint8_t sensor_status,
                                   uint8_t adapter_status,
                                   uint32_t schedule_index,
                                   uint32_t attempt_index,
                                   uint64_t actual_time_us,
                                   uint16_t value);
static void diagnostic_read_sample(uint64_t scheduled_time_us,
                                   uint32_t schedule_index,
                                   uint32_t lateness_us);
static void diagnostic_missed_slot(uint64_t scheduled_time_us,
                                   uint32_t schedule_index,
                                   uint32_t lateness_us);
static void diagnostic_process_command(void);
static void diagnostic_queue_stats(uint64_t now_us);

static uint64_t diagnostic_now_us(void)
{
    return diag_timebase_update(&g_timebase, TIM2->CNT);
}

static void diagnostic_gpio_init(void)
{
    GPIO_InitTypeDef gpio = {0};

    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();

    gpio.Pin = GPIO_PIN_2 | GPIO_PIN_3;
    gpio.Mode = GPIO_MODE_AF_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_LOW;
    gpio.Alternate = GPIO_AF7_USART2;
    HAL_GPIO_Init(GPIOA, &gpio);

    gpio.Pin = GPIO_PIN_8 | GPIO_PIN_9;
    gpio.Mode = GPIO_MODE_AF_OD;
    gpio.Pull = GPIO_PULLUP;
    gpio.Speed = GPIO_SPEED_FREQ_HIGH;
    gpio.Alternate = GPIO_AF4_I2C1;
    HAL_GPIO_Init(GPIOB, &gpio);
}

static void diagnostic_i2c_init(void)
{
    __HAL_RCC_I2C1_CLK_ENABLE();
    hi2c1.Instance = I2C1;
    hi2c1.Init.Timing = DIAG_I2C_TIMING_REGISTER;
    hi2c1.Init.OwnAddress1 = 0U;
    hi2c1.Init.AddressingMode = I2C_ADDRESSINGMODE_7BIT;
    hi2c1.Init.DualAddressMode = I2C_DUALADDRESS_DISABLE;
    hi2c1.Init.OwnAddress2 = 0U;
    hi2c1.Init.OwnAddress2Masks = I2C_OA2_NOMASK;
    hi2c1.Init.GeneralCallMode = I2C_GENERALCALL_DISABLE;
    hi2c1.Init.NoStretchMode = I2C_NOSTRETCH_DISABLE;
    g_i2c_ready = HAL_I2C_Init(&hi2c1) == HAL_OK ? 1U : 0U;
}

static void diagnostic_uart_init(void)
{
    __HAL_RCC_USART2_CLK_ENABLE();
    HAL_NVIC_SetPriority(USART2_IRQn, 1U, 0U);
    HAL_NVIC_EnableIRQ(USART2_IRQn);

    huart2.Instance = USART2;
    huart2.Init.BaudRate = DIAG_UART_BAUD_RATE;
    huart2.Init.WordLength = UART_WORDLENGTH_8B;
    huart2.Init.StopBits = UART_STOPBITS_1;
    huart2.Init.Parity = UART_PARITY_NONE;
    huart2.Init.Mode = UART_MODE_TX_RX;
    huart2.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    huart2.Init.OverSampling = UART_OVERSAMPLING_16;
    huart2.Init.OneBitSampling = UART_ONE_BIT_SAMPLE_DISABLE;
    huart2.AdvancedInit.AdvFeatureInit = UART_ADVFEATURE_NO_INIT;
    if (HAL_UART_Init(&huart2) != HAL_OK ||
        HAL_UART_Receive_IT(&huart2, (uint8_t *)&g_uart_rx_byte, 1U) != HAL_OK)
    {
        diagnostic_error_handler();
    }
}

static void diagnostic_timer_init(void)
{
    RCC_ClkInitTypeDef clock_config = {0};
    uint32_t flash_latency = 0U;
    uint32_t timer_clock_hz;

    __HAL_RCC_TIM2_CLK_ENABLE();
    HAL_RCC_GetClockConfig(&clock_config, &flash_latency);
    timer_clock_hz = HAL_RCC_GetPCLK1Freq();
    if (clock_config.APB1CLKDivider != RCC_HCLK_DIV1)
    {
        timer_clock_hz *= 2U;
    }
    if (timer_clock_hz < 1000000U || timer_clock_hz % 1000000U != 0U)
    {
        diagnostic_error_handler();
    }

    TIM2->CR1 = 0U;
    TIM2->PSC = timer_clock_hz / 1000000U - 1U;
    TIM2->ARR = UINT32_MAX;
    TIM2->CNT = 0U;
    TIM2->EGR = TIM_EGR_UG;
    TIM2->SR = 0U;
    TIM2->CR1 = TIM_CR1_CEN;
    diag_timebase_reset(&g_timebase);
    (void)diagnostic_now_us();
}

static void diagnostic_tx_kick(void)
{
    const uint8_t *bytes;
    size_t length;
    uint32_t primask;

    if (g_uart_tx_busy != 0U)
    {
        return;
    }
    primask = __get_PRIMASK();
    __disable_irq();
    length = diag_tx_queue_contiguous(&g_tx_queue, &bytes);
    if (length > 0U)
    {
        g_uart_tx_in_flight = length;
        g_uart_tx_busy = 1U;
    }
    if (primask == 0U)
    {
        __enable_irq();
    }
    if (length > 0U &&
        HAL_UART_Transmit_IT(&huart2, (uint8_t *)bytes, (uint16_t)length) !=
            HAL_OK)
    {
        primask = __get_PRIMASK();
        __disable_irq();
        g_uart_tx_busy = 0U;
        g_uart_tx_in_flight = 0U;
        g_uart_errors++;
        if (primask == 0U)
        {
            __enable_irq();
        }
    }
}

static bool diagnostic_queue_frame(size_t length)
{
    bool queued;
    const uint32_t primask = __get_PRIMASK();

    __disable_irq();
    queued = diag_tx_queue_push(&g_tx_queue, g_frame_buffer, length);
    if (primask == 0U)
    {
        __enable_irq();
    }
    diagnostic_tx_kick();
    return queued;
}

static void diagnostic_queue_session(void)
{
    const uint8_t build_id[16] = DIAG_FIRMWARE_BUILD_ID;
    size_t length;

    for (size_t i = 0U; i < sizeof(build_id); ++i)
    {
        g_session.build_id[i] = (char)build_id[i];
    }
    length = diag_encode_session(&g_session, g_frame_buffer,
                                 sizeof(g_frame_buffer));
    if (length == 0U)
    {
        diag_tx_account_drop(&g_tx_queue.drops, 0U);
        return;
    }
    (void)diagnostic_queue_frame(length);
}

static void diagnostic_start_new_session(uint64_t now_us,
                                         uint64_t scheduled_time_us,
                                         uint32_t schedule_index,
                                         uint32_t attempt_index)
{
    g_session_time_origin_us = now_us;
    g_session.session_time_origin_us = now_us;
    g_session.schedule_time_origin_us = scheduled_time_us;
    g_session.session_id++;
    g_session.schedule_origin_index = schedule_index;
    g_session.attempt_origin_index = attempt_index;
    g_session.zero_count = g_sensor.zero_valid ? g_sensor.zero_raw_count : 0U;
    g_session.flags = (uint8_t)((g_i2c_ready != 0U ? 0x02U : 0U) |
                                (g_sensor.zero_valid ? 0x01U : 0U));
    diag_pll_reset(&g_pll, DIAG_TIMING_TOLERANCE_US);
    diag_stats_reset(&g_stats);
    diag_event_budget_init(&g_event_budget, now_us,
                           DIAG_MAX_EVENTS_PER_SECOND);
    g_next_stats_us = now_us + DIAG_STATS_PERIOD_US;
    diagnostic_queue_session();
}

static void diagnostic_queue_event(uint8_t type,
                                   uint8_t sensor_status,
                                   uint8_t adapter_status,
                                   uint32_t schedule_index,
                                   uint32_t attempt_index,
                                   uint64_t actual_time_us,
                                   uint16_t value)
{
    const uint64_t now_us = diagnostic_now_us();
    diag_event_record_t event = {
        .actual_time_offset_us = actual_time_us < g_session_time_origin_us
                                     ? DIAG_TIMESTAMP_MISSING
                                     : actual_time_us - g_session_time_origin_us,
        .schedule_index = schedule_index,
        .attempt_index = attempt_index,
        .event_index = g_event_index++,
        .value = value,
        .type = type,
        .sensor_status = sensor_status,
        .adapter_status = adapter_status,
        .flags = 0U,
    };
    size_t length;

    if (!diag_event_budget_allow(&g_event_budget, now_us))
    {
        return;
    }
    length = diag_encode_event(&event, g_frame_buffer,
                               sizeof(g_frame_buffer));
    if (length == 0U || !diagnostic_queue_frame(length))
    {
        diag_stats_note_event_drop(&g_stats);
    }
}

static diag_sample_record_t sample_from_result(
    uint64_t actual_time_us,
    uint32_t schedule_index,
    uint32_t attempt_index,
    const diag_measurement_result_t *measurement,
    const diag_pll_result_t *pll)
{
    const float theta_rad = measurement->measurement_valid
                                ? ((float)measurement->angle_microdegrees *
                                   1.0e-6f * 0.017453292519943295f)
                                : 0.0f;
    uint8_t flags = (uint8_t)measurement->classification &
                    DIAG_SAMPLE_SENSOR_STATUS_MASK;

    if (measurement->classification != DIAG_CLASS_MISSED_SLOT)
    {
        flags |= DIAG_SAMPLE_FLAG_ATTEMPTED;
    }
    if (g_sensor.zero_valid)
    {
        flags |= DIAG_SAMPLE_FLAG_ZERO_VALID;
    }
    if (measurement->measurement_valid)
    {
        flags |= DIAG_SAMPLE_FLAG_MEASUREMENT_VALID;
    }
    if (pll->estimate.valid)
    {
        flags |= DIAG_SAMPLE_FLAG_PLL_VALID;
    }
    if (pll->timing_accepted)
    {
        flags |= DIAG_SAMPLE_FLAG_TIMING_ACCEPTED;
    }

    return (diag_sample_record_t){
        .schedule_index = schedule_index,
        .attempt_index = attempt_index,
        .actual_time_offset_us =
            actual_time_us == DIAG_TIMESTAMP_MISSING ||
                    actual_time_us < g_session_time_origin_us
                ? DIAG_TIMESTAMP_MISSING
                : actual_time_us - g_session_time_origin_us,
        .raw_count = measurement->raw_available
                         ? measurement->raw_count
                         : DIAG_RAW_COUNT_MISSING,
        .theta_rad = theta_rad,
        .phase_rad = pll->estimate.phi_rad,
        .frequency_rad_s = pll->estimate.omega_rad_s,
        .amplitude_rad = pll->estimate.amplitude_rad,
        .flags_status = flags,
        .adapter_status = (uint8_t)pll->status,
    };
}

static void diagnostic_emit_sample(const diag_sample_record_t *sample)
{
    const size_t length = diag_encode_sample(sample, g_frame_buffer,
                                             sizeof(g_frame_buffer));
    if (length == 0U || !diagnostic_queue_frame(length))
    {
        return;
    }
}

static void diagnostic_read_sample(uint64_t scheduled_time_us,
                                   uint32_t schedule_index,
                                   uint32_t lateness_us)
{
    const uint64_t total_start_us = diagnostic_now_us();
    const uint64_t sensor_start_us = total_start_us;
    uint8_t bytes[2] = {0U, 0U};
    uint16_t raw_count = 0U;
    HAL_StatusTypeDef read_status = HAL_ERROR;
    diag_measurement_result_t measurement;
    diag_pll_result_t pll_result;
    diag_pll_input_t pll_input;
    diag_sample_record_t sample;
    uint64_t sensor_end_us;
    uint64_t adapter_start_us;
    uint64_t adapter_end_us;
    uint32_t attempt_index;
    bool counter_reset = false;

    if (g_i2c_ready != 0U)
    {
        read_status = HAL_I2C_Mem_Read(&hi2c1,
                                       (uint16_t)(DIAG_I2C_ADDRESS_7BIT << 1U),
                                       0x0CU,
                                       I2C_MEMADD_SIZE_8BIT,
                                       bytes,
                                       2U,
                                       DIAG_I2C_TIMEOUT_MS);
    }
    sensor_end_us = diagnostic_now_us();
    if (read_status == HAL_OK)
    {
        raw_count = (uint16_t)((((uint16_t)bytes[0] << 8U) | bytes[1]) &
                               0x0FFFU);
    }
    measurement = diag_process_measurement(&g_sensor,
                                           read_status == HAL_OK,
                                           read_status == HAL_TIMEOUT,
                                           raw_count);
    if (g_attempt_index == UINT32_MAX)
    {
        g_attempt_index = 0U;
        diag_pll_reset(&g_pll, DIAG_TIMING_TOLERANCE_US);
        counter_reset = true;
    }
    attempt_index = g_attempt_index++;
    if (sensor_start_us - g_session_time_origin_us >=
        DIAG_TIMESTAMP48_MAX - DIAG_NOMINAL_PERIOD_US)
    {
        diagnostic_start_new_session(sensor_start_us, scheduled_time_us,
                                      schedule_index, attempt_index);
        counter_reset = true;
    }
    adapter_start_us = diagnostic_now_us();
    if (measurement.classification == DIAG_CLASS_ZERO_CAPTURED)
    {
        diag_pll_reset(&g_pll, DIAG_TIMING_TOLERANCE_US);
    }
    pll_input = (diag_pll_input_t){
        .attempted = true,
        .sensor_read_succeeded = read_status == HAL_OK,
        .measurement_valid = measurement.measurement_valid,
        .zero_reference_valid = g_sensor.zero_valid,
        .session_index = g_session.session_id,
        .schedule_index = schedule_index,
        .attempt_index = attempt_index,
        .scheduled_time_us = scheduled_time_us,
        .actual_time_us = sensor_start_us,
        .theta_rad = measurement.measurement_valid
                         ? (pll_real_t)((float)measurement.angle_microdegrees *
                                        1.0e-6f *
                                        0.017453292519943295f)
                         : 0.0f,
    };
    pll_result = diag_pll_update(&g_pll, &pll_input);
    adapter_end_us = diagnostic_now_us();
    sample = sample_from_result(sensor_start_us, schedule_index, attempt_index,
                                &measurement, &pll_result);
    diagnostic_emit_sample(&sample);
    diag_stats_note_sample(&g_stats,
                           (uint32_t)(sensor_end_us - sensor_start_us),
                           (uint32_t)(adapter_end_us - adapter_start_us),
                           (uint32_t)(adapter_end_us - total_start_us),
                           lateness_us,
                           read_status != HAL_OK,
                           measurement.measurement_valid,
                           !pll_result.timing_accepted,
                           counter_reset || pll_result.reset_event ||
                               measurement.classification ==
                                   DIAG_CLASS_ZERO_CAPTURED);
    if (pll_result.actual_interval_us > 0U)
    {
        diag_stats_note_interval(&g_stats, pll_result.actual_interval_us);
    }
    if (read_status != HAL_OK)
    {
        diagnostic_queue_event(DIAG_EVENT_SENSOR_FAULT,
                               (uint8_t)measurement.classification,
                               (uint8_t)pll_result.status,
                               schedule_index,
                               attempt_index,
                               sensor_start_us,
                               0U);
    }
    if (pll_result.reset_event)
    {
        diagnostic_queue_event(DIAG_EVENT_PLL_RESET,
                               (uint8_t)measurement.classification,
                               (uint8_t)pll_result.status,
                               schedule_index,
                               attempt_index,
                               sensor_start_us,
                               0U);
    }
    else if (counter_reset &&
             measurement.classification != DIAG_CLASS_ZERO_CAPTURED)
    {
        diagnostic_queue_event(DIAG_EVENT_PLL_RESET,
                               (uint8_t)measurement.classification,
                               (uint8_t)pll_result.status,
                               schedule_index,
                               attempt_index,
                               sensor_start_us,
                               0U);
    }
    if (measurement.classification == DIAG_CLASS_ZERO_CAPTURED)
    {
        g_session.zero_count = g_sensor.zero_raw_count;
        g_session.flags |= 0x01U;
        diagnostic_queue_event(DIAG_EVENT_ZERO_CAPTURED,
                               (uint8_t)measurement.classification,
                               (uint8_t)pll_result.status,
                               schedule_index,
                               attempt_index,
                               sensor_start_us,
                               g_sensor.zero_raw_count);
        if (!pll_result.reset_event)
        {
            diagnostic_queue_event(DIAG_EVENT_PLL_RESET,
                                   (uint8_t)measurement.classification,
                                   (uint8_t)pll_result.status,
                                   schedule_index,
                                   attempt_index,
                                   sensor_start_us,
                                   0U);
        }
    }
}

static void diagnostic_missed_slot(uint64_t scheduled_time_us,
                                   uint32_t schedule_index,
                                   uint32_t lateness_us)
{
    const diag_measurement_result_t measurement = {
        .raw_count = DIAG_RAW_COUNT_MISSING,
        .raw_available = false,
        .measurement_valid = false,
        .angle_microdegrees = 0,
        .classification = DIAG_CLASS_MISSED_SLOT,
    };
    const diag_pll_input_t input = {
        .attempted = false,
        .sensor_read_succeeded = false,
        .measurement_valid = false,
        .zero_reference_valid = g_sensor.zero_valid,
        .session_index = g_session.session_id,
        .schedule_index = schedule_index,
        .attempt_index = DIAG_ATTEMPT_INDEX_MISSING,
        .scheduled_time_us = scheduled_time_us,
        .actual_time_us = 0U,
        .theta_rad = 0.0f,
    };
    const diag_pll_result_t pll_result = diag_pll_update(&g_pll, &input);
    const diag_sample_record_t sample =
        sample_from_result(DIAG_TIMESTAMP_MISSING, schedule_index,
                           DIAG_ATTEMPT_INDEX_MISSING, &measurement,
                           &pll_result);
    const size_t length = diag_encode_sample(&sample, g_frame_buffer,
                                             sizeof(g_frame_buffer));

    diag_stats_note_missed_slot(&g_stats, lateness_us);
    if (pll_result.reset_event && g_stats.pll_resets < UINT32_MAX)
    {
        g_stats.pll_resets++;
    }
    if (length == 0U || !diagnostic_queue_frame(length))
    {
        return;
    }
}

static void diagnostic_process_command(void)
{
    uint32_t primask;

    if (g_zero_command_requested == 0U)
    {
        return;
    }
    primask = __get_PRIMASK();
    __disable_irq();
    g_zero_command_requested = 0U;
    if (primask == 0U)
    {
        __enable_irq();
    }
    g_sensor.zero_capture_pending = true;
}

static void diagnostic_queue_stats(uint64_t now_us)
{
    diag_stats_record_t record;
    diag_tx_drop_counters_t tx_drops;
    uint32_t errors;
    uint32_t primask = __get_PRIMASK();
    uint16_t occupancy;
    size_t length;

    __disable_irq();
    errors = g_uart_errors;
    tx_drops = g_tx_queue.drops;
    occupancy = g_tx_queue.maximum_occupancy;
    if (primask == 0U)
    {
        __enable_irq();
    }
    diag_stats_snapshot(&g_stats,
                        now_us - g_session_time_origin_us,
                        &tx_drops,
                        errors,
                        g_event_budget.suppressed_events,
                        occupancy,
                        &record);
    length = diag_encode_stats(&record, g_frame_buffer,
                               sizeof(g_frame_buffer));
    if (length == 0U || !diagnostic_queue_frame(length))
    {
        return;
    }
}

void HAL_UART_TxCpltCallback(UART_HandleTypeDef *uart)
{
    if (uart->Instance == USART2)
    {
        (void)diag_tx_queue_consume(&g_tx_queue, g_uart_tx_in_flight);
        g_uart_tx_busy = 0U;
        g_uart_tx_in_flight = 0U;
    }
}

void HAL_UART_RxCpltCallback(UART_HandleTypeDef *uart)
{
    if (uart->Instance == USART2)
    {
        const uint8_t value = g_uart_rx_byte;

        if (value == (uint8_t)'Z')
        {
            g_zero_command_state = 1U;
        }
        else if ((g_zero_command_state == 1U && value == (uint8_t)'E') ||
                 (g_zero_command_state == 2U && value == (uint8_t)'R') ||
                 (g_zero_command_state == 3U && value == (uint8_t)'O'))
        {
            g_zero_command_state++;
            if (g_zero_command_state == 4U)
            {
                g_zero_command_requested = 1U;
                g_zero_command_state = 0U;
            }
        }
        else
        {
            g_zero_command_state = 0U;
        }
        if (HAL_UART_Receive_IT(&huart2, (uint8_t *)&g_uart_rx_byte, 1U) !=
            HAL_OK)
        {
            g_uart_errors++;
        }
    }
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *uart)
{
    if (uart->Instance == USART2)
    {
        g_uart_errors++;
        if (uart->RxState == HAL_UART_STATE_READY &&
            HAL_UART_Receive_IT(&huart2, (uint8_t *)&g_uart_rx_byte, 1U) !=
                HAL_OK)
        {
            g_uart_errors++;
        }
    }
}

void USART2_IRQHandler(void)
{
    HAL_UART_IRQHandler(&huart2);
}

void SysTick_Handler(void)
{
    HAL_IncTick();
    HAL_SYSTICK_IRQHandler();
}

static void diagnostic_error_handler(void)
{
    __disable_irq();
    for (;;)
    {
        __NOP();
    }
}

int main(void)
{
    uint64_t now_us;

    HAL_Init();
    diagnostic_gpio_init();
    diagnostic_uart_init();
    diagnostic_i2c_init();
    diagnostic_timer_init();

    diag_stats_reset(&g_stats);
    diag_tx_queue_init(&g_tx_queue);
    diag_pll_reset(&g_pll, DIAG_TIMING_TOLERANCE_US);
    now_us = diagnostic_now_us();
    g_session_time_origin_us = now_us;
    diag_scheduler_init(&g_scheduler,
                        now_us + DIAG_NOMINAL_PERIOD_US,
                        DIAG_NOMINAL_PERIOD_US);
    diag_event_budget_init(&g_event_budget, now_us,
                           DIAG_MAX_EVENTS_PER_SECOND);
    g_session = (diag_session_record_t){
        .session_time_origin_us = now_us,
        .schedule_time_origin_us = now_us + DIAG_NOMINAL_PERIOD_US,
        .session_id = (uint32_t)now_us,
        .schedule_origin_index = 0U,
        .attempt_origin_index = 0U,
        .nominal_period_us = DIAG_NOMINAL_PERIOD_US,
        .timer_resolution_ns = DIAG_TIMER_RESOLUTION_NS,
        .baud_rate = DIAG_UART_BAUD_RATE,
        .i2c_timing_register = DIAG_I2C_TIMING_REGISTER,
        .timing_tolerance_us = DIAG_TIMING_TOLERANCE_US,
        .zero_count = 0U,
        .max_step_counts = DIAG_AS5600_MAX_STEP_COUNTS,
        .flags = g_i2c_ready != 0U ? 0x02U : 0U,
        .sensor_address_7bit = DIAG_I2C_ADDRESS_7BIT,
        .sensor_angle_register = 0x0CU,
        .board_id = DIAG_BOARD_ID_NUCLEO_G474RE,
        .resolution_bits = DIAG_RESOLUTION_BITS,
        .estimator_config_id = DIAG_ESTIMATOR_CONFIG_ID,
        .build_id = {0},
    };
    g_next_stats_us = now_us + DIAG_STATS_PERIOD_US;
    diagnostic_queue_session();

    for (;;)
    {
        uint64_t scheduled_time_us = 0U;
        uint32_t schedule_index = 0U;
        uint32_t lateness_us = 0U;
        const diag_schedule_result_t result =
            diag_scheduler_take(&g_scheduler,
                                diagnostic_now_us(),
                                &scheduled_time_us,
                                &schedule_index,
                                &lateness_us);

        diagnostic_process_command();
        if (result == DIAG_SCHEDULE_MISSED)
        {
            diagnostic_missed_slot(scheduled_time_us, schedule_index,
                                   lateness_us);
        }
        else if (result == DIAG_SCHEDULE_READ)
        {
            diagnostic_read_sample(scheduled_time_us, schedule_index,
                                   lateness_us);
        }
        else if (result == DIAG_SCHEDULE_OVERFLOW)
        {
            diagnostic_error_handler();
        }

        now_us = diagnostic_now_us();
        if (diag_scheduler_can_report(&g_scheduler, result, now_us,
                                      g_next_stats_us,
                                      DIAG_STATS_MIN_SLACK_US))
        {
            diagnostic_queue_stats(now_us);
            g_next_stats_us += DIAG_STATS_PERIOD_US;
        }
        diagnostic_tx_kick();
    }
}