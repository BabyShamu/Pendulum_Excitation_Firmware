#include "diag_protocol.h"
#include "diag_scheduler.h"
#include "diag_sensor.h"
#include "diag_timebase.h"
#include "diag_tx_stats.h"
#include "diag_build_id.h"

#include "stm32g4xx_hal.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define DIAG_UART_BAUD_RATE 115200U
#define DIAG_UART_TX_RING_SIZE 2048U
#define DIAG_I2C_ADDRESS_7BIT 0x36U
#define DIAG_I2C_TIMING_REGISTER 0x00303D5BU
#define DIAG_I2C_TIMEOUT_MS 3U
#define DIAG_TIMER_RESOLUTION_NS 1000U
#define DIAG_STATS_PERIOD_US 1000000ULL
#define DIAG_MAX_FRAME_SIZE (DIAG_FRAME_OVERHEAD + DIAG_FRAME_MAX_PAYLOAD)

I2C_HandleTypeDef hi2c1;
UART_HandleTypeDef huart2;

static uint8_t g_uart_tx_ring[DIAG_UART_TX_RING_SIZE];
static volatile uint16_t g_uart_tx_head;
static volatile uint16_t g_uart_tx_tail;
static volatile uint16_t g_uart_tx_in_flight;
static volatile uint8_t g_uart_tx_busy;
static diag_tx_drop_counters_t g_uart_tx_drops;
static volatile uint32_t g_uart_errors;
static volatile uint32_t g_uart_tx_last_complete_us;
static volatile uint32_t g_uart_tx_completed_bytes;
static uint8_t g_uart_rx_byte;
static volatile uint8_t g_zero_command_requested;
static uint8_t g_zero_command_state;

static diag_timebase_t g_timebase;
static diag_scheduler_t g_scheduler;
static diag_sensor_state_t g_sensor_state;

static uint32_t g_read_attempts;
static uint32_t g_missed_slots;
static uint32_t g_sensor_failures;
static uint32_t g_schedule_slots;
static uint64_t g_next_stats_us;
static uint8_t g_i2c_ready;

static uint64_t DiagnosticNowUs(void);
static void DiagnosticGpioInit(void);
static void DiagnosticI2cInit(void);
static void DiagnosticUartInit(void);
static void DiagnosticTimerInit(void);
static void DiagnosticTxKick(void);
static uint8_t DiagnosticTxEnqueue(const uint8_t *bytes, size_t length);
static void DiagnosticQueueSample(const diag_sample_record_t *sample);
static void DiagnosticQueueSession(void);
static void DiagnosticQueueStats(void);
static void DiagnosticReadScheduledSample(uint64_t scheduled_time_us,
                                          uint32_t schedule_index);
static void DiagnosticQueueMissedSlot(uint64_t scheduled_time_us,
                                      uint32_t schedule_index);
static void DiagnosticProcessCommands(void);
static void ErrorHandler(void);

static uint64_t DiagnosticNowUs(void)
{
    return diag_timebase_update(&g_timebase, TIM2->CNT);
}

static void DiagnosticGpioInit(void)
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

static void DiagnosticI2cInit(void)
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

static void DiagnosticUartInit(void)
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
        HAL_UART_Receive_IT(&huart2, &g_uart_rx_byte, 1U) != HAL_OK)
    {
        ErrorHandler();
    }
}

static void DiagnosticTimerInit(void)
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
    if (timer_clock_hz < 1000000U || (timer_clock_hz % 1000000U) != 0U)
    {
        ErrorHandler();
    }

    TIM2->CR1 = 0U;
    TIM2->PSC = (timer_clock_hz / 1000000U) - 1U;
    TIM2->ARR = 0xFFFFFFFFU;
    TIM2->CNT = 0U;
    TIM2->EGR = TIM_EGR_UG;
    TIM2->SR = 0U;
    TIM2->CR1 = TIM_CR1_CEN;
    diag_timebase_reset(&g_timebase);
    (void)DiagnosticNowUs();
}

static void DiagnosticTxKick(void)
{
    uint16_t tail;
    uint16_t head;
    uint16_t chunk_length;

    if (g_uart_tx_busy != 0U)
    {
        return;
    }

    tail = g_uart_tx_tail;
    head = g_uart_tx_head;
    if (tail == head)
    {
        return;
    }

    chunk_length = head > tail
                       ? (uint16_t)(head - tail)
                       : (uint16_t)(DIAG_UART_TX_RING_SIZE - tail);
    g_uart_tx_in_flight = chunk_length;
    g_uart_tx_busy = 1U;
    if (HAL_UART_Transmit_IT(&huart2, &g_uart_tx_ring[tail],
                             chunk_length) != HAL_OK)
    {
        g_uart_tx_busy = 0U;
        g_uart_errors++;
    }
}

static uint8_t DiagnosticTxEnqueue(const uint8_t *bytes, size_t length)
{
    uint16_t head;
    uint16_t tail;
    uint16_t used;
    uint16_t available;
    uint32_t primask;

    if (bytes == NULL || length == 0U || length >= DIAG_UART_TX_RING_SIZE)
    {
        diag_tx_account_drop(&g_uart_tx_drops, (uint32_t)length);
        return 0U;
    }

    primask = __get_PRIMASK();
    __disable_irq();
    head = g_uart_tx_head;
    tail = g_uart_tx_tail;
    used = head >= tail
               ? (uint16_t)(head - tail)
               : (uint16_t)(DIAG_UART_TX_RING_SIZE - tail + head);
    available = (uint16_t)(DIAG_UART_TX_RING_SIZE - 1U - used);
    if (length > available)
    {
        if (primask == 0U)
        {
            __enable_irq();
        }
        diag_tx_account_drop(&g_uart_tx_drops, (uint32_t)length);
        return 0U;
    }

    for (size_t i = 0U; i < length; i++)
    {
        g_uart_tx_ring[g_uart_tx_head] = bytes[i];
        g_uart_tx_head =
            (uint16_t)((g_uart_tx_head + 1U) % DIAG_UART_TX_RING_SIZE);
    }
    if (primask == 0U)
    {
        __enable_irq();
    }

    DiagnosticTxKick();
    return 1U;
}

static void DiagnosticQueueSample(const diag_sample_record_t *sample)
{
    diag_sample_record_t queued_sample;
    uint8_t frame[DIAG_FRAME_OVERHEAD + DIAG_SAMPLE_PAYLOAD_SIZE];
    size_t length;

    if (sample == NULL)
    {
        diag_tx_account_drop(&g_uart_tx_drops, 0U);
        return;
    }
    queued_sample = *sample;
    queued_sample.tx_enqueue_time_us = (uint32_t)DiagnosticNowUs();
    length = diag_encode_sample(&queued_sample, frame, sizeof(frame));
    if (length == 0U)
    {
        diag_tx_account_drop(&g_uart_tx_drops, 0U);
        return;
    }
    (void)DiagnosticTxEnqueue(frame, length);
}

static void DiagnosticQueueSession(void)
{
    static const uint8_t build_id[16] = DIAG_FIRMWARE_BUILD_ID;
    diag_session_record_t session = {
        .nominal_period_us = DIAG_NOMINAL_PERIOD_US,
        .timer_resolution_ns = DIAG_TIMER_RESOLUTION_NS,
        .baud_rate = DIAG_UART_BAUD_RATE,
        .i2c_timing_register = DIAG_I2C_TIMING_REGISTER,
        .zero_count = g_sensor_state.zero_raw_count,
        .zero_valid = g_sensor_state.zero_valid ? 1U : 0U,
        .sensor_address_7bit = DIAG_I2C_ADDRESS_7BIT,
        .build_id = {0U},
    };
    uint8_t frame[DIAG_FRAME_OVERHEAD + DIAG_SESSION_PAYLOAD_SIZE];
    size_t length;

    for (size_t i = 0U; i < sizeof(build_id); i++)
    {
        session.build_id[i] = build_id[i];
    }
    length = diag_encode_session(&session, frame, sizeof(frame));
    if (length == 0U)
    {
        diag_tx_account_drop(&g_uart_tx_drops, 0U);
        return;
    }
    (void)DiagnosticTxEnqueue(frame, length);
}

static void DiagnosticQueueStats(void)
{
    diag_stats_record_t stats;
    uint8_t frame[DIAG_FRAME_OVERHEAD + DIAG_STATS_PAYLOAD_SIZE];
    size_t length;
    uint32_t primask = __get_PRIMASK();

    __disable_irq();
    stats.schedule_slots = g_schedule_slots;
    stats.read_attempts = g_read_attempts;
    stats.missed_slots = g_missed_slots;
    stats.sensor_failures = g_sensor_failures;
    stats.uart_dropped_frames = g_uart_tx_drops.dropped_frames;
    stats.uart_dropped_bytes = g_uart_tx_drops.dropped_bytes;
    stats.uart_errors = g_uart_errors;
    stats.last_tx_complete_time_us = g_uart_tx_last_complete_us;
    stats.tx_completed_bytes = g_uart_tx_completed_bytes;
    if (primask == 0U)
    {
        __enable_irq();
    }

    length = diag_encode_stats(&stats, frame, sizeof(frame));
    if (length == 0U)
    {
        diag_tx_account_drop(&g_uart_tx_drops, 0U);
        return;
    }
    (void)DiagnosticTxEnqueue(frame, length);
}

static void DiagnosticQueueMissedSlot(uint64_t scheduled_time_us,
                                      uint32_t schedule_index)
{
    diag_sample_record_t sample = {
        .schedule_index = schedule_index,
        .attempt_index = DIAG_ATTEMPT_INDEX_MISSING,
        .scheduled_time_us = (uint32_t)scheduled_time_us,
        .read_start_time_us = 0U,
        .read_end_time_us = 0U,
        .raw_count = DIAG_RAW_COUNT_MISSING,
        .zero_count = g_sensor_state.zero_valid
                          ? g_sensor_state.zero_raw_count : 0U,
        .flags = g_sensor_state.zero_valid
                     ? DIAG_SAMPLE_FLAG_ZERO_VALID : 0U,
        .classification = DIAG_CLASS_MISSED_SLOT,
        .angle_microdegrees = DIAG_ANGLE_MISSING,
    };

    g_schedule_slots++;
    g_missed_slots++;
    DiagnosticQueueSample(&sample);
}

static void DiagnosticReadScheduledSample(uint64_t scheduled_time_us,
                                          uint32_t schedule_index)
{
    uint8_t bytes[2] = {0U, 0U};
    uint32_t read_start_us;
    uint32_t read_end_us;
    HAL_StatusTypeDef read_status = HAL_ERROR;
    uint16_t raw_count = 0U;
    diag_measurement_result_t result;
    diag_sample_record_t sample = {
        .schedule_index = schedule_index,
        .attempt_index = g_read_attempts,
        .scheduled_time_us = (uint32_t)scheduled_time_us,
        .read_start_time_us = 0U,
        .read_end_time_us = 0U,
        .raw_count = DIAG_RAW_COUNT_MISSING,
        .zero_count = g_sensor_state.zero_valid
                          ? g_sensor_state.zero_raw_count : 0U,
        .flags = DIAG_SAMPLE_FLAG_ATTEMPTED,
        .classification = DIAG_CLASS_I2C_ERROR,
        .angle_microdegrees = DIAG_ANGLE_MISSING,
    };
    g_schedule_slots++;
    g_read_attempts++;
    read_start_us = (uint32_t)DiagnosticNowUs();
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
    read_end_us = (uint32_t)DiagnosticNowUs();

    sample.read_start_time_us = read_start_us;
    sample.read_end_time_us = read_end_us;
    if (read_status == HAL_OK)
    {
        raw_count = (uint16_t)((((uint16_t)bytes[0] << 8U) | bytes[1]) &
                               0x0FFFU);
    }
    result = diag_process_measurement(&g_sensor_state,
                                      read_status == HAL_OK,
                                      read_status == HAL_TIMEOUT,
                                      raw_count);
    sample.classification = (uint8_t)result.classification;
    sample.raw_count = result.raw_available
                           ? result.raw_count : DIAG_RAW_COUNT_MISSING;
    if (result.classification == DIAG_CLASS_I2C_TIMEOUT ||
        result.classification == DIAG_CLASS_I2C_ERROR)
    {
        g_sensor_failures++;
    }

    if (g_sensor_state.zero_valid)
    {
        sample.zero_count = g_sensor_state.zero_raw_count;
        sample.flags |= DIAG_SAMPLE_FLAG_ZERO_VALID;
    }
    if (result.measurement_valid)
    {
        sample.flags |= DIAG_SAMPLE_FLAG_MEASUREMENT_VALID;
        sample.angle_microdegrees = result.angle_microdegrees;
    }

    DiagnosticQueueSample(&sample);
}

static void DiagnosticProcessCommands(void)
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
    g_sensor_state.zero_capture_pending = true;
}

void HAL_UART_TxCpltCallback(UART_HandleTypeDef *uart)
{
    if (uart->Instance == USART2)
    {
        g_uart_tx_tail =
            (uint16_t)((g_uart_tx_tail + g_uart_tx_in_flight) %
                       DIAG_UART_TX_RING_SIZE);
        g_uart_tx_last_complete_us = TIM2->CNT;
        g_uart_tx_completed_bytes += g_uart_tx_in_flight;
        g_uart_tx_busy = 0U;
        DiagnosticTxKick();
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

        if (HAL_UART_Receive_IT(&huart2, &g_uart_rx_byte, 1U) != HAL_OK)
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
        g_uart_tx_busy = 0U;
        g_uart_tx_in_flight = 0U;
        (void)HAL_UART_Receive_IT(&huart2, &g_uart_rx_byte, 1U);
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

static void ErrorHandler(void)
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
    DiagnosticGpioInit();
    DiagnosticUartInit();
    DiagnosticI2cInit();
    DiagnosticTimerInit();

    now_us = DiagnosticNowUs();
    diag_scheduler_init(&g_scheduler,
                        now_us + DIAG_NOMINAL_PERIOD_US,
                        DIAG_NOMINAL_PERIOD_US);
    g_next_stats_us = now_us + DIAG_STATS_PERIOD_US;
    DiagnosticQueueSession();

    for (;;)
    {
        uint64_t scheduled_time_us;
        uint32_t schedule_index;
        diag_schedule_result_t schedule_result;

        DiagnosticProcessCommands();
        now_us = DiagnosticNowUs();
        schedule_result = diag_scheduler_take(&g_scheduler,
                                              now_us,
                                              &scheduled_time_us,
                                              &schedule_index);
        if (schedule_result == DIAG_SCHEDULE_MISSED)
        {
            DiagnosticQueueMissedSlot(scheduled_time_us, schedule_index);
        }
        else if (schedule_result == DIAG_SCHEDULE_READ)
        {
            DiagnosticReadScheduledSample(scheduled_time_us, schedule_index);
        }

        if (now_us >= g_next_stats_us)
        {
            DiagnosticQueueStats();
            g_next_stats_us += DIAG_STATS_PERIOD_US;
        }
        DiagnosticTxKick();
    }
}
