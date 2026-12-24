#include "diag_pll_integration.h"
#include "diag_protocol.h"
#include "diag_scheduler.h"
#include "diag_sensor.h"
#include "diag_timebase.h"
#include "diag_tx_queue.h"
#include "offline_pipeline.h"
#include "pll_bridge.h"
#include "stm32g4xx_hal.h"
#include "workload.h"

#include <limits.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>

#define BUILD_ID "adaptive_fourier_live_160_v4"
#define PERIOD_US 5000U
#define STACK_PATTERN 0xa5a5a5a5U
#define TIMEOUT_LOOPS 3000000U

void v4_model_reset(void);
int v4_model_step(double command);
uint32_t v4_model_violations(unsigned i);
double v4_model_maximum(unsigned i);

extern uint32_t _estack;
extern volatile uint32_t __stack_limit;
static I2C_HandleTypeDef i2c;
static UART_HandleTypeDef uart;
static diag_timebase_t timebase;
static diag_scheduler_t scheduler;
static diag_sensor_state_t sensor;
static diag_pll_state_t pll;
static diag_tx_queue_t tx;
static offline_state_t controller;
static volatile uint8_t rx_byte, tx_busy;
static volatile size_t tx_inflight;
static volatile uint8_t rx_ring[32], rx_head, rx_tail;
static volatile uint32_t uart_errors, rx_drops;
static uint32_t attempts, slots, sensor_faults, controller_errors, missed, deadline_misses, timing_rejects;
static uint32_t max_jitter_us, max_lateness_us, overflows;
static uint64_t previous_start_us;
static uint8_t have_previous_start, mode;
static uint32_t sample_limit;

typedef struct { uint64_t sum; uint32_t max, count; } cycle_stats_t;
static cycle_stats_t acquisition, computation, telemetry, total;

static void record(cycle_stats_t *s, uint32_t cycles)
{
    s->sum += cycles;
    if (cycles > s->max) s->max = cycles;
    ++s->count;
}

static int wait_reg(volatile uint32_t *reg, uint32_t mask, uint32_t value)
{
    for (uint32_t i = 0; i < TIMEOUT_LOOPS; ++i)
        if ((*reg & mask) == value) return 1;
    return 0;
}

static int clock_init(void)
{
    RCC->CR |= RCC_CR_HSION;
    if (!wait_reg(&RCC->CR, RCC_CR_HSIRDY, RCC_CR_HSIRDY)) return 0;
    if ((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_HSI) return 0;
    RCC->APB1ENR1 |= RCC_APB1ENR1_PWREN;
    (void)RCC->APB1ENR1;
    PWR->CR5 &= ~PWR_CR5_R1MODE;
    PWR->CR1 = (PWR->CR1 & ~PWR_CR1_VOS) | PWR_CR1_VOS_0;
    if (!wait_reg(&PWR->SR2, PWR_SR2_VOSF, 0U) ||
        (PWR->CR1 & PWR_CR1_VOS) != PWR_CR1_VOS_0 ||
        (PWR->CR5 & PWR_CR5_R1MODE)) return 0;
    FLASH->ACR = (FLASH->ACR & ~FLASH_ACR_LATENCY) | FLASH_ACR_LATENCY_4WS;
    if ((FLASH->ACR & FLASH_ACR_LATENCY) != FLASH_ACR_LATENCY_4WS) return 0;
    RCC->CR &= ~RCC_CR_PLLON;
    if (!wait_reg(&RCC->CR, RCC_CR_PLLRDY, 0U)) return 0;
    RCC->PLLCFGR = RCC_PLLCFGR_PLLSRC_HSI | (3U << RCC_PLLCFGR_PLLM_Pos) |
                   (80U << RCC_PLLCFGR_PLLN_Pos) | RCC_PLLCFGR_PLLREN;
    RCC->CR |= RCC_CR_PLLON;
    if (!wait_reg(&RCC->CR, RCC_CR_PLLRDY, RCC_CR_PLLRDY)) return 0;
    RCC->CFGR = (RCC->CFGR & ~(RCC_CFGR_HPRE | RCC_CFGR_PPRE1 | RCC_CFGR_PPRE2)) |
                RCC_CFGR_HPRE_DIV2;
    RCC->CFGR = (RCC->CFGR & ~RCC_CFGR_SW) | RCC_CFGR_SW_PLL;
    if (!wait_reg(&RCC->CFGR, RCC_CFGR_SWS, RCC_CFGR_SWS_PLL)) return 0;
    RCC->CFGR &= ~RCC_CFGR_HPRE;
    SystemCoreClockUpdate();
    return SystemCoreClock == 160000000U &&
           (RCC->CFGR & (RCC_CFGR_HPRE | RCC_CFGR_PPRE1 | RCC_CFGR_PPRE2)) == 0U;
}

static int stack_paint(void)
{
    uintptr_t low = (uintptr_t)&__stack_limit, top = (uintptr_t)&_estack, sp = __get_MSP();
    if (low + 16384U != top || sp < low + 1024U || sp > top) return 0;
    for (volatile uint32_t *p = (volatile uint32_t *)low;
         (uintptr_t)p < ((sp - 512U) & ~(uintptr_t)3U); ++p) *p = STACK_PATTERN;
    return 1;
}

static uint32_t stack_used(void)
{
    const volatile uint32_t *p = &__stack_limit;
    while (p < &_estack && *p == STACK_PATTERN) ++p;
    return (uint32_t)((uintptr_t)&_estack - (uintptr_t)p);
}

static uint64_t now_us(void) { return diag_timebase_update(&timebase, TIM2->CNT); }

static void tx_kick(void)
{
    const uint8_t *data;
    size_t length;
    uint32_t mask = __get_PRIMASK();
    __disable_irq();
    if (tx_busy) {
        if (!mask) __enable_irq();
        return;
    }
    length = diag_tx_queue_contiguous(&tx, &data);
    if (length) { tx_busy = 1U; tx_inflight = length; }
    if (!mask) __enable_irq();
    if (length && HAL_UART_Transmit_IT(&uart, (uint8_t *)data, (uint16_t)length) != HAL_OK) {
        mask = __get_PRIMASK(); __disable_irq();
        tx_busy = 0U; tx_inflight = 0U; ++uart_errors;
        if (!mask) __enable_irq();
    }
}

static void send_line(const char *format, ...)
{
    char buffer[256];
    static const char hex[] = "0123456789ABCDEF";
    va_list ap;
    va_start(ap, format);
    int n = vsnprintf(buffer, sizeof(buffer), format, ap);
    va_end(ap);
    if (n < 2 || (size_t)n + 5U >= sizeof(buffer) ||
        buffer[n - 2] != '\r' || buffer[n - 1] != '\n') { ++overflows; return; }
    n -= 2;
    uint16_t crc = diag_crc16_ccitt_false((const uint8_t *)buffer, (size_t)n);
    buffer[n++] = ',';
    buffer[n++] = hex[(crc >> 12) & 15U];
    buffer[n++] = hex[(crc >> 8) & 15U];
    buffer[n++] = hex[(crc >> 4) & 15U];
    buffer[n++] = hex[crc & 15U];
    buffer[n++] = '\r'; buffer[n++] = '\n';
    uint32_t mask = __get_PRIMASK(); __disable_irq();
    (void)diag_tx_queue_push(&tx, (const uint8_t *)buffer, (size_t)n);
    if (!mask) __enable_irq();
    tx_kick();
}

static int hardware_init(void)
{
    GPIO_InitTypeDef gpio = {0};
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();
    gpio.Pin = GPIO_PIN_2 | GPIO_PIN_3;
    gpio.Mode = GPIO_MODE_AF_PP; gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_LOW; gpio.Alternate = GPIO_AF7_USART2;
    HAL_GPIO_Init(GPIOA, &gpio);
    gpio.Pin = GPIO_PIN_8 | GPIO_PIN_9;
    gpio.Mode = GPIO_MODE_AF_OD; gpio.Pull = GPIO_PULLUP;
    gpio.Speed = GPIO_SPEED_FREQ_HIGH; gpio.Alternate = GPIO_AF4_I2C1;
    HAL_GPIO_Init(GPIOB, &gpio);
    RCC->CCIPR = (RCC->CCIPR & ~(RCC_CCIPR_USART2SEL | RCC_CCIPR_I2C1SEL)) |
                 RCC_CCIPR_USART2SEL_1 | RCC_CCIPR_I2C1SEL_1;
    __HAL_RCC_USART2_CLK_ENABLE();
    __HAL_RCC_I2C1_CLK_ENABLE();
    __HAL_RCC_TIM2_CLK_ENABLE();
    uart.Instance = USART2;
    uart.Init.BaudRate = 115200U; uart.Init.WordLength = UART_WORDLENGTH_8B;
    uart.Init.StopBits = UART_STOPBITS_1; uart.Init.Parity = UART_PARITY_NONE;
    uart.Init.Mode = UART_MODE_TX_RX; uart.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    uart.Init.OverSampling = UART_OVERSAMPLING_16;
    if (HAL_UART_Init(&uart) != HAL_OK) return 0;
    i2c.Instance = I2C1;
    i2c.Init.Timing = 0x00303D5BU;
    i2c.Init.AddressingMode = I2C_ADDRESSINGMODE_7BIT;
    i2c.Init.DualAddressMode = I2C_DUALADDRESS_DISABLE;
    i2c.Init.OwnAddress2Masks = I2C_OA2_NOMASK;
    i2c.Init.GeneralCallMode = I2C_GENERALCALL_DISABLE;
    i2c.Init.NoStretchMode = I2C_NOSTRETCH_DISABLE;
    if (HAL_I2C_Init(&i2c) != HAL_OK) return 0;
    TIM2->CR1 = 0U; TIM2->PSC = 159U; TIM2->ARR = UINT32_MAX;
    TIM2->EGR = TIM_EGR_UG; TIM2->CNT = 0U; TIM2->CR1 = TIM_CR1_CEN;
    diag_timebase_reset(&timebase);
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    if (DWT->CTRL & DWT_CTRL_NOCYCCNT_Msk) return 0;
    DWT->CYCCNT = 0U; DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    uint32_t initial_cycles = DWT->CYCCNT, initial_us = TIM2->CNT;
    for (volatile uint32_t i = 0; i < 1000U; ++i) {}
    if (DWT->CYCCNT == initial_cycles || TIM2->CNT == initial_us) return 0;
    HAL_NVIC_SetPriority(USART2_IRQn, 1U, 0U);
    HAL_NVIC_EnableIRQ(USART2_IRQn);
    return HAL_UART_Receive_IT(&uart, (uint8_t *)&rx_byte, 1U) == HAL_OK;
}

static int32_t scaled(double value, double factor)
{
    double v = value * factor;
    if (!isfinite(v) || v > INT32_MAX || v < INT32_MIN) { ++overflows; return INT32_MIN; }
    return (int32_t)lround(v);
}

static void reset_run(uint8_t new_mode, uint32_t count)
{
    mode = new_mode; sample_limit = count; attempts = slots = sensor_faults = controller_errors = 0;
    missed = deadline_misses = timing_rejects = max_jitter_us = max_lateness_us = 0;
    have_previous_start = 0;
    acquisition = computation = telemetry = total = (cycle_stats_t){0};
    sensor.previous_accepted_valid = false;
    diag_pll_reset(&pll, DIAG_TIMING_TOLERANCE_US);
    v4_pll_use_external(NULL);
    if (offline_reset(&controller)) { mode = 0; send_line("ERR,controller_reset\r\n"); return; }
    diag_scheduler_init(&scheduler, now_us() + PERIOD_US, PERIOD_US);
    send_line("START,%u,%lu\r\n", (unsigned)mode, (unsigned long)count);
}

static void summary(void)
{
    send_line("TIM,%lu,%lu,%08lX%08lX,%lu,%lu,%08lX%08lX,%lu,%lu,%08lX%08lX,%lu,%lu,%08lX%08lX\r\n",
              (unsigned long)acquisition.count, (unsigned long)acquisition.max,
              (unsigned long)(acquisition.sum >> 32), (unsigned long)acquisition.sum,
              (unsigned long)computation.count, (unsigned long)computation.max,
              (unsigned long)(computation.sum >> 32), (unsigned long)computation.sum,
              (unsigned long)telemetry.count, (unsigned long)telemetry.max,
              (unsigned long)(telemetry.sum >> 32), (unsigned long)telemetry.sum,
              (unsigned long)total.count, (unsigned long)total.max,
              (unsigned long)(total.sum >> 32), (unsigned long)total.sum);
    send_line("END,%u,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu\r\n",
              (unsigned)mode, (unsigned long)slots, (unsigned long)attempts,
              (unsigned long)missed, (unsigned long)deadline_misses,
              (unsigned long)sensor_faults, (unsigned long)timing_rejects,
              (unsigned long)max_jitter_us, (unsigned long)max_lateness_us,
              (unsigned long)tx.drops.dropped_frames, (unsigned long)uart_errors,
              (unsigned long)rx_drops, (unsigned long)controller_errors,
              (unsigned long)tx.drops.dropped_bytes);
    send_line("STACK,%lu,format_errors,%lu\r\n", (unsigned long)stack_used(), (unsigned long)overflows);
    mode = 0;
}

static void live_sample(uint64_t scheduled, uint32_t index, uint32_t lateness,
                        uint32_t start)
{
    uint32_t t;
    uint64_t actual = now_us();
    uint8_t data[2] = {0};
    uint16_t raw = 0;
    offline_output_t out = {0};
    diag_pll_result_t estimate;
    diag_measurement_result_t measurement;
    if (have_previous_start) {
        uint64_t interval = actual - previous_start_us;
        uint64_t jitter = interval > PERIOD_US ? interval - PERIOD_US : PERIOD_US - interval;
        if (jitter > max_jitter_us) max_jitter_us = jitter > UINT32_MAX ? UINT32_MAX : (uint32_t)jitter;
    }
    have_previous_start = 1; previous_start_us = actual;
    if (lateness > max_lateness_us) max_lateness_us = lateness;
    t = DWT->CYCCNT;
    HAL_StatusTypeDef status = HAL_I2C_Mem_Read(&i2c, 0x36U << 1U, 0x0cU,
                                                I2C_MEMADD_SIZE_8BIT, data, 2U, 3U);
    record(&acquisition, DWT->CYCCNT - t);
    if (status == HAL_OK) raw = (uint16_t)((((uint16_t)data[0] << 8U) | data[1]) & 0x0fffU);
    measurement = diag_process_measurement(&sensor, status == HAL_OK, status == HAL_TIMEOUT, raw);
    ++attempts;
    if (status != HAL_OK || !measurement.measurement_valid) ++sensor_faults;
    if (mode == 3U) {
        if (measurement.classification != DIAG_CLASS_ZERO_CAPTURED) {
            sensor.zero_capture_pending = false;
            sensor.zero_valid = false;
            send_line("ERR,zero_sensor,%u\r\n", (unsigned)measurement.classification);
        } else {
            send_line("ZERO,1,%u\r\n", (unsigned)sensor.zero_raw_count);
        }
        mode = 0;
        return;
    }
    t = DWT->CYCCNT;
    diag_pll_input_t input = {
        .attempted = true, .sensor_read_succeeded = status == HAL_OK,
        .measurement_valid = measurement.measurement_valid, .zero_reference_valid = sensor.zero_valid,
        .session_index = 1U, .schedule_index = index, .attempt_index = attempts - 1U,
        .scheduled_time_us = scheduled, .actual_time_us = actual,
        .theta_rad = measurement.measurement_valid ?
            (float)measurement.angle_microdegrees * 1.0e-6f * 0.017453292519943295f : 0.0f,
    };
    estimate = diag_pll_update(&pll, &input);
    if (!estimate.timing_accepted) ++timing_rejects;
    if (estimate.accepted && measurement.measurement_valid) {
        offline_input_t in = {0};
        in.time_s = (double)index * 0.005; in.theta_rad = input.theta_rad;
        in.target_deg = 25.0; in.stroke_mm = 7.5; in.mode = 5;
        in.regulator_enabled = 1; in.protection_enabled = 1;
        v4_pll_use_external(&estimate.estimate);
        int rc = offline_step(&controller, &in, &out);
        v4_pll_use_external(NULL);
        if (rc) { ++controller_errors; (void)offline_reset(&controller); memset(&out, 0, sizeof(out)); }
    } else {
        if (offline_reset(&controller)) ++controller_errors;
    }
    record(&computation, DWT->CYCCNT - t);
    t = DWT->CYCCNT;
    if (index % 4U == 0U) {
        send_line("S,%lu,%08lX%08lX,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%u,%u,%u,%u\r\n",
                  (unsigned long)index, (unsigned long)(actual >> 32), (unsigned long)actual,
                  (long)scaled(input.theta_rad, 1000000.0),
                  (long)scaled(out.phase, 1000000.0), (long)scaled(out.frequency, 1000000.0),
                  (long)scaled(out.amplitude, 1000000.0), (long)scaled(out.scaling, 1000000.0),
                  (long)scaled(out.rho, 1000000.0), (long)scaled(out.command, 1000.0),
                  (unsigned)measurement.measurement_valid, (unsigned)(out.valid != 0),
                  (unsigned)(out.stop != 0), (unsigned)estimate.status);
    }
    record(&telemetry, DWT->CYCCNT - t);
    uint32_t elapsed = DWT->CYCCNT - start;
    record(&total, elapsed);
    if ((uint64_t)lateness * 160U + elapsed > 800000U) ++deadline_misses;
}

static void synthetic(void)
{
    offline_input_t in;
    offline_output_t out = {0};
    cycle_stats_t stats = {0};
    uint32_t hash = 2166136261U, valid = 0, deadline = 0, rc = 0;
    if (offline_reset(&controller)) { send_line("ERR,controller_reset\r\n"); return; }
    v4_pll_use_external(NULL);
    v4_model_reset();
    for (uint32_t n = 0; n < 3000U; ++n) {
        benchmark_input(n, &in);
        uint32_t t = DWT->CYCCNT;
        rc = (uint32_t)offline_step(&controller, &in, &out);
        uint32_t elapsed = DWT->CYCCNT - t;
        record(&stats, elapsed);
        if (elapsed > 800000U) ++deadline;
        if (rc || v4_model_step(out.raw)) { send_line("ERR,bench,%lu,%lu\r\n", (unsigned long)n, (unsigned long)rc); return; }
        valid += out.valid != 0;
        uint8_t bytes[8]; memcpy(bytes, &out.command, sizeof(bytes));
        for (unsigned j = 0; j < sizeof(bytes); ++j) hash = (hash ^ bytes[j]) * 16777619U;
    }
    send_line("BENCH,3000,%lu,%lu,%08lX%08lX,%lu,%08lX\r\n", (unsigned long)valid,
              (unsigned long)stats.max, (unsigned long)(stats.sum >> 32), (unsigned long)stats.sum,
              (unsigned long)deadline, (unsigned long)hash);
    send_line("MODEL,%lu,%lu,%lu,%ld,%ld,%ld\r\n",
              (unsigned long)v4_model_violations(0), (unsigned long)v4_model_violations(1),
              (unsigned long)v4_model_violations(2),
              (long)scaled(v4_model_maximum(0), 1e9), (long)scaled(v4_model_maximum(1), 1e9),
              (long)scaled(v4_model_maximum(2), 1e6));
    send_line("NUM,%ld,%ld,%ld,%ld,%ld,%ld,%ld\r\n",
              (long)scaled(out.phase, 1e6), (long)scaled(out.frequency, 1e6),
              (long)scaled(out.amplitude, 1e6), (long)scaled(out.scaling, 1e6),
              (long)scaled(out.rho, 1e6), (long)scaled(out.raw, 1e9),
              (long)scaled(out.command, 1000));
    send_line("STACK,%lu\r\n", (unsigned long)stack_used());
}

void HAL_UART_TxCpltCallback(UART_HandleTypeDef *h)
{
    if (h->Instance == USART2) {
        (void)diag_tx_queue_consume(&tx, tx_inflight);
        tx_busy = 0; tx_inflight = 0;
    }
}

void HAL_UART_RxCpltCallback(UART_HandleTypeDef *h)
{
    if (h->Instance == USART2) {
        uint8_t next = (uint8_t)((rx_head + 1U) % sizeof(rx_ring));
        if (next == rx_tail) ++rx_drops;
        else { rx_ring[rx_head] = rx_byte; rx_head = next; }
        if (HAL_UART_Receive_IT(&uart, (uint8_t *)&rx_byte, 1U) != HAL_OK) ++uart_errors;
    }
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *h)
{
    if (h->Instance == USART2) {
        ++uart_errors;
        if (tx_busy && h->gState == HAL_UART_STATE_READY) {
            (void)diag_tx_queue_consume(&tx, tx_inflight);
            ++tx.drops.dropped_frames;
            tx.drops.dropped_bytes += (uint32_t)tx_inflight;
            tx_busy = 0; tx_inflight = 0;
        }
        if (h->RxState == HAL_UART_STATE_READY &&
            HAL_UART_Receive_IT(&uart, (uint8_t *)&rx_byte, 1U) != HAL_OK) ++uart_errors;
    }
}

void USART2_IRQHandler(void) { HAL_UART_IRQHandler(&uart); }
void SysTick_Handler(void) { HAL_IncTick(); HAL_SYSTICK_IRQHandler(); }

int main(void)
{
    if (!stack_paint() || HAL_Init() != HAL_OK || !clock_init() ||
        HAL_InitTick(TICK_INT_PRIORITY) != HAL_OK || !hardware_init()) {
        __disable_irq(); for (;;) { __NOP(); }
    }
    diag_tx_queue_init(&tx);
    send_line("INIT,%s,160000000,115200,5000,NONACTUATING\r\n", BUILD_ID);
    for (;;) {
        tx_kick();
        if (rx_tail != rx_head) {
            uint8_t ch = rx_ring[rx_tail];
            rx_tail = (uint8_t)((rx_tail + 1U) % sizeof(rx_ring));
            if (ch >= 'a' && ch <= 'z') ch = (uint8_t)(ch - 'a' + 'A');
            if (ch == '\r' || ch == '\n') continue;
            if (ch == 'X') { if (mode) summary(); else send_line("IDLE\r\n"); }
            else if (mode) send_line("ERR,busy\r\n");
            else if (ch == 'B') synthetic();
            else if (ch == 'Z') { sensor.zero_valid = false; sensor.zero_capture_pending = true; reset_run(3U, 1U); }
            else if (ch == 'S' || ch == 'F') {
                if (!sensor.zero_valid) send_line("ERR,zero_required\r\n");
                else reset_run(ch == 'S' ? 1U : 2U, ch == 'S' ? 2000U : 6000U);
            } else if (ch == '?') send_line("CMD,Z=zero B=benchmark S=stationary F=swing X=stop\r\n");
            else send_line("ERR,command\r\n");
        }
        if (mode) {
            uint64_t scheduled; uint32_t index, lateness;
            uint32_t slot_start = DWT->CYCCNT;
            diag_schedule_result_t result = diag_scheduler_take(&scheduler, now_us(), &scheduled, &index, &lateness);
            if (result == DIAG_SCHEDULE_READ) {
                ++slots; live_sample(scheduled, index, lateness, slot_start);
                if (mode && slots >= sample_limit) summary();
            } else if (result == DIAG_SCHEDULE_MISSED) {
                ++slots; ++missed;
                diag_pll_reset(&pll, DIAG_TIMING_TOLERANCE_US);
                if (offline_reset(&controller)) ++controller_errors;
                if (mode == 3U) { sensor.zero_capture_pending = false; send_line("ERR,zero_missed\r\n"); mode = 0; }
                else if (slots >= sample_limit) summary();
            } else if (result == DIAG_SCHEDULE_OVERFLOW) {
                send_line("ERR,scheduler_overflow\r\n"); mode = 0;
            }
        }
        if (__stack_limit != STACK_PATTERN) { __disable_irq(); for (;;) { __NOP(); } }
    }
}
