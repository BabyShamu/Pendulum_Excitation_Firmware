#include "offline_pipeline.h"
#include "actuator_compensation.h"
#include "excitation_scaling.h"
#include "fourier_command.h"
#include "fourier_scheduler.h"
#include "stm32g474xx.h"
#include "workload.h"
#include <math.h>
#include <stdint.h>
#include <string.h>

#define BENCH_ID "mixed_softfp"
#define BENCH_BUILD_ID "pio160_startup_v1"

#define CLOCK_HZ 160000000U
#define STACK_BYTES 16384U
#define STACK_PATTERN 0xa5a5a5a5U
#define POLL_LIMIT 3000000U
#define DEADLINE_CYCLES 800000U

enum { PLL, SCHEDULER, COMPENSATION, SCALING, REGULATOR, WAVEFORM,
       GOVERNOR, PROTECTION, INSTRUMENTED, PLAIN, COUNTER, STATS_COUNT };

typedef struct {
    uint32_t minimum, maximum, count, over_deadline;
    uint64_t sum;
} statistics_t;

typedef struct {
    uint32_t completed, valid, limited, fallback_false;
    statistics_t stats[STATS_COUNT];
    offline_output_t output;
} snapshot_t;

extern uint32_t _estack;
extern volatile uint32_t __stack_limit;
static statistics_t stats[STATS_COUNT];
static snapshot_t snapshots[3];
static offline_state_t primary_state, comparison_state;
static offline_output_t primary_output, comparison_output;
static volatile uint32_t failure_code, completed_samples;
static volatile uint32_t output_checksum;
static uint32_t collecting;
static uint32_t uart_ready;

static uint32_t now(void) { return DWT->CYCCNT; }
static void record(unsigned index, uint32_t elapsed)
{
    statistics_t *s = &stats[index];
    if (s->count == 0U || elapsed < s->minimum) s->minimum = elapsed;
    if (elapsed > s->maximum) s->maximum = elapsed;
    if (elapsed > DEADLINE_CYCLES) ++s->over_deadline;
    s->sum += elapsed;
    ++s->count;
}

adaptive_pll_output_t __real_adaptive_pll_step(adaptive_pll_state_t *, pll_real_t);
adaptive_pll_output_t __wrap_adaptive_pll_step(adaptive_pll_state_t *s, pll_real_t x)
{
    if (!collecting) return __real_adaptive_pll_step(s, x);
    uint32_t t = now();
    adaptive_pll_output_t r = __real_adaptive_pll_step(s, x);
    record(PLL, now() - t);
    return r;
}

fourier_scheduler_status_t __real_fourier_scheduler_evaluate(double, bool, double, int, fourier_scheduler_output_t *);
fourier_scheduler_status_t __wrap_fourier_scheduler_evaluate(double a, bool v, double z, int m, fourier_scheduler_output_t *o)
{
    if (!collecting) return __real_fourier_scheduler_evaluate(a, v, z, m, o);
    uint32_t t = now();
    fourier_scheduler_status_t r = __real_fourier_scheduler_evaluate(a, v, z, m, o);
    record(SCHEDULER, now() - t);
    return r;
}

actuator_compensation_status_t __real_actuator_compensation_evaluate(const actuator_compensation_input_t *, actuator_compensation_output_t *);
actuator_compensation_status_t __wrap_actuator_compensation_evaluate(const actuator_compensation_input_t *i, actuator_compensation_output_t *o)
{
    if (!collecting) return __real_actuator_compensation_evaluate(i, o);
    uint32_t t = now();
    actuator_compensation_status_t r = __real_actuator_compensation_evaluate(i, o);
    record(COMPENSATION, now() - t);
    return r;
}

excitation_scaling_status_t __real_excitation_scaling_evaluate(const excitation_scaling_input_t *, excitation_scaling_output_t *);
excitation_scaling_status_t __wrap_excitation_scaling_evaluate(const excitation_scaling_input_t *i, excitation_scaling_output_t *o)
{
    if (!collecting) return __real_excitation_scaling_evaluate(i, o);
    uint32_t t = now();
    excitation_scaling_status_t r = __real_excitation_scaling_evaluate(i, o);
    record(SCALING, now() - t);
    return r;
}

amplitude_regulator_status_t __real_amplitude_regulator_step(amplitude_regulator_state_t *, const amplitude_regulator_input_t *, amplitude_regulator_output_t *);
amplitude_regulator_status_t __wrap_amplitude_regulator_step(amplitude_regulator_state_t *s, const amplitude_regulator_input_t *i, amplitude_regulator_output_t *o)
{
    if (!collecting) return __real_amplitude_regulator_step(s, i, o);
    uint32_t t = now();
    amplitude_regulator_status_t r = __real_amplitude_regulator_step(s, i, o);
    record(REGULATOR, now() - t);
    return r;
}

fourier_command_status_t __real_fourier_command_evaluate(const fourier_command_input_t *, fourier_command_output_t *);
fourier_command_status_t __wrap_fourier_command_evaluate(const fourier_command_input_t *i, fourier_command_output_t *o)
{
    if (!collecting) return __real_fourier_command_evaluate(i, o);
    uint32_t t = now();
    fourier_command_status_t r = __real_fourier_command_evaluate(i, o);
    record(WAVEFORM, now() - t);
    return r;
}

predictive_governor_status_t __real_predictive_governor_step(predictive_governor_state_t *, const predictive_governor_input_t *, predictive_governor_output_t *);
predictive_governor_status_t __wrap_predictive_governor_step(predictive_governor_state_t *s, const predictive_governor_input_t *i, predictive_governor_output_t *o)
{
    if (!collecting) return __real_predictive_governor_step(s, i, o);
    uint32_t t = now();
    predictive_governor_status_t r = __real_predictive_governor_step(s, i, o);
    record(GOVERNOR, now() - t);
    return r;
}

low_amplitude_status_t __real_low_amplitude_step(low_amplitude_state_t *, const low_amplitude_input_t *, low_amplitude_output_t *);
low_amplitude_status_t __wrap_low_amplitude_step(low_amplitude_state_t *s, const low_amplitude_input_t *i, low_amplitude_output_t *o)
{
    if (!collecting) return __real_low_amplitude_step(s, i, o);
    uint32_t t = now();
    low_amplitude_status_t r = __real_low_amplitude_step(s, i, o);
    record(PROTECTION, now() - t);
    return r;
}

static int wait_mask(volatile uint32_t *reg, uint32_t mask, uint32_t value)
{
    for (uint32_t i = 0; i < POLL_LIMIT; ++i)
        if ((*reg & mask) == value) return 1;
    return 0;
}

static int uart_init(void)
{
    RCC->AHB2ENR |= RCC_AHB2ENR_GPIOAEN;
    RCC->APB1ENR1 |= RCC_APB1ENR1_USART2EN;
    (void)RCC->APB1ENR1;
    RCC->CCIPR = (RCC->CCIPR & ~RCC_CCIPR_USART2SEL) | RCC_CCIPR_USART2SEL_1;
    GPIOA->MODER = (GPIOA->MODER & ~(3U << 4)) | (2U << 4);
    GPIOA->AFR[0] = (GPIOA->AFR[0] & ~(15U << 8)) | (7U << 8);
    USART2->CR1 = 0U;
    USART2->CR2 = 0U;
    USART2->CR3 = 0U;
    USART2->PRESC = 0U;
    USART2->BRR = (16000000U + 57600U) / 115200U;
    USART2->CR1 = USART_CR1_TE | USART_CR1_UE;
    return wait_mask(&USART2->ISR, USART_ISR_TEACK, USART_ISR_TEACK);
}

static int send_char(char c)
{
    if (!uart_ready || !wait_mask(&USART2->ISR, USART_ISR_TXE_TXFNF, USART_ISR_TXE_TXFNF))
        return 0;
    USART2->TDR = (uint8_t)c;
    return 1;
}

static int send_text(const char *text)
{
    while (*text) if (!send_char(*text++)) return 0;
    return 1;
}

static int send_uint(uint64_t value)
{
    char digits[20];
    unsigned n = 0;
    do { digits[n++] = (char)('0' + value % 10U); value /= 10U; } while (value);
    while (n) if (!send_char(digits[--n])) return 0;
    return 1;
}

static int send_double_bits(double value)
{
    uint64_t bits;
    memcpy(&bits, &value, sizeof bits);
    for (int i = 60; i >= 0; i -= 4)
        if (!send_char("0123456789abcdef"[(bits >> i) & 15U])) return 0;
    return 1;
}

static int clock_init(void)
{
    RCC->CR |= RCC_CR_HSION;
    if (!wait_mask(&RCC->CR, RCC_CR_HSIRDY, RCC_CR_HSIRDY)) return 1;
    uart_ready = (uint32_t)uart_init();
    if (!uart_ready) return 2;
    if (!send_text("INIT,uart_ready,115200\r\n")) return 26;
    if ((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_HSI) return 3;
    if (!send_text("INIT,clock_config_begin\r\n")) return 26;
    RCC->APB1ENR1 |= RCC_APB1ENR1_PWREN;
    (void)RCC->APB1ENR1;
    PWR->CR5 &= ~PWR_CR5_R1MODE;
    PWR->CR1 = (PWR->CR1 & ~PWR_CR1_VOS) | PWR_CR1_VOS_0;
    if (!wait_mask(&PWR->SR2, PWR_SR2_VOSF, 0U)) return 4;
    if ((PWR->CR1 & PWR_CR1_VOS) != PWR_CR1_VOS_0 ||
        (PWR->CR5 & PWR_CR5_R1MODE)) return 5;
    FLASH->ACR = (FLASH->ACR & ~FLASH_ACR_LATENCY) | FLASH_ACR_LATENCY_4WS;
    if ((FLASH->ACR & FLASH_ACR_LATENCY) != FLASH_ACR_LATENCY_4WS) return 6;
    RCC->CR &= ~RCC_CR_PLLON;
    if (!wait_mask(&RCC->CR, RCC_CR_PLLRDY, 0U)) return 7;
    RCC->PLLCFGR = RCC_PLLCFGR_PLLSRC_HSI | (3U << RCC_PLLCFGR_PLLM_Pos) |
                   (80U << RCC_PLLCFGR_PLLN_Pos) | RCC_PLLCFGR_PLLREN;
    RCC->CR |= RCC_CR_PLLON;
    if (!wait_mask(&RCC->CR, RCC_CR_PLLRDY, RCC_CR_PLLRDY)) return 8;
    RCC->CFGR = (RCC->CFGR & ~(RCC_CFGR_HPRE | RCC_CFGR_PPRE1 | RCC_CFGR_PPRE2)) |
                RCC_CFGR_HPRE_DIV2;
    RCC->CFGR = (RCC->CFGR & ~RCC_CFGR_SW) | RCC_CFGR_SW_PLL;
    if (!wait_mask(&RCC->CFGR, RCC_CFGR_SWS, RCC_CFGR_SWS_PLL)) return 9;
    RCC->CFGR &= ~RCC_CFGR_HPRE;
    SystemCoreClockUpdate();
    if (SystemCoreClock != CLOCK_HZ ||
        (RCC->CFGR & (RCC_CFGR_HPRE | RCC_CFGR_PPRE1 | RCC_CFGR_PPRE2)) != 0U)
        return 10;
    if (!send_text("INIT,clock_ready,160000000\r\n")) return 26;
    return 0;
}

static int counter_init(void)
{
    uint32_t a, b;
    RCC->APB1ENR1 |= RCC_APB1ENR1_TIM2EN;
    (void)RCC->APB1ENR1;
    TIM2->CR1 = 0;
    TIM2->PSC = 159;
    TIM2->ARR = UINT32_MAX;
    TIM2->EGR = TIM_EGR_UG;
    TIM2->CNT = 0;
    TIM2->CR1 = TIM_CR1_CEN;
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    if (DWT->CTRL & DWT_CTRL_NOCYCCNT_Msk) return 11;
    DWT->CYCCNT = 0;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    a = now(); b = TIM2->CNT;
    for (volatile uint32_t i = 0; i < 1000U; ++i) {}
    if (now() == a || TIM2->CNT == b) return 12;
    return 0;
}

static int paint_stack(void)
{
    uintptr_t sp = __get_MSP();
    uintptr_t low = (uintptr_t)&__stack_limit;
    uintptr_t top = (uintptr_t)&_estack;
    if (low + STACK_BYTES != top || sp < low + 1024U || sp > top) return 0;
    uintptr_t end = (sp - 512U) & ~(uintptr_t)3U;
    for (volatile uint32_t *p = (volatile uint32_t *)low;
         (uintptr_t)p < end; ++p) *p = STACK_PATTERN;
    return 1;
}

static uint32_t stack_used(void)
{
    const volatile uint32_t *p = &__stack_limit;
    const volatile uint32_t *top = &_estack;
    while (p < top && *p == STACK_PATTERN) ++p;
    return (uint32_t)((uintptr_t)top - (uintptr_t)p);
}

static int report_snapshot(unsigned id)
{
    const snapshot_t *s = &snapshots[id];
    const offline_output_t *o = &s->output;
    if (!send_text("W,") || !send_uint(id) || !send_char(',') ||
        !send_uint(s->completed) || !send_char(',') || !send_uint(s->valid) ||
        !send_char(',') || !send_uint(s->limited) || !send_char(',') ||
        !send_uint(s->fallback_false) || !send_text("\r\n")) return 0;
    for (unsigned i = 0; i < STATS_COUNT; ++i) {
        const statistics_t *q = &s->stats[i];
        if (!send_text("T,") || !send_uint(id) || !send_char(',') || !send_uint(i) ||
            !send_char(',') || !send_uint(q->count) || !send_char(',') ||
            !send_uint(q->minimum) || !send_char(',') || !send_uint(q->maximum) ||
            !send_char(',') || !send_uint(q->sum) || !send_char(',') ||
            !send_uint(q->over_deadline) || !send_text("\r\n")) return 0;
    }
    if (!send_text("N,") || !send_uint(id) || !send_char(',') ||
        !send_double_bits(o->phase) || !send_char(',') ||
        !send_double_bits(o->frequency) || !send_char(',') ||
        !send_double_bits(o->amplitude) || !send_char(',') ||
        !send_double_bits(o->scaling) || !send_char(',') ||
        !send_double_bits(o->rho) || !send_char(',') ||
        !send_double_bits(o->raw) || !send_char(',') ||
        !send_double_bits(o->command) || !send_char(',') ||
        !send_double_bits(o->lambda) || !send_text("\r\n")) return 0;
    return 1;
}

int main(void)
{
    offline_input_t in = {0};
    uint32_t valid = 0, limited = 0, fallback_false = 0;
    uint32_t clock_status;
    __disable_irq();
    if (!paint_stack()) failure_code = 20;
    clock_status = (uint32_t)clock_init();
    if (!failure_code) failure_code = clock_status;
    if (uart_ready && !failure_code && !send_text("INIT,stack_ready\r\n")) failure_code = 26;
    if (!failure_code) failure_code = (uint32_t)counter_init();
    if (uart_ready && !failure_code && !send_text("INIT,counters_ready\r\n")) failure_code = 26;
    if (!failure_code && offline_reset(&primary_state)) failure_code = 21;
    if (uart_ready && !failure_code && !send_text("INIT,workload_start,3000\r\n")) failure_code = 26;
    if (uart_ready && failure_code) {
        if (!send_text("INIT,error,") || !send_uint(failure_code) || !send_text("\r\n"))
            failure_code = 26;
    }
    if (!failure_code) {
        for (unsigned i = 0; i < 1000U; ++i) {
            uint32_t t = now();
            record(COUNTER, now() - t);
        }
    }
    for (uint32_t n = 0; n < 3000U && !failure_code; ++n) {
        uint32_t us0, t, elapsed, us1;
        int rc_plain, rc_instrumented;
        benchmark_input(n, &in);
        comparison_state = primary_state;
        collecting = 0;
        us0 = TIM2->CNT; t = now();
        rc_plain = offline_step(&comparison_state, &in, &comparison_output);
        elapsed = now() - t; us1 = TIM2->CNT;
        if (!interval_valid(us0, us1)) { failure_code = 22; break; }
        record(PLAIN, elapsed);
        collecting = 1;
        us0 = TIM2->CNT; t = now();
        rc_instrumented = offline_step(&primary_state, &in, &primary_output);
        elapsed = now() - t; us1 = TIM2->CNT;
        collecting = 0;
        if (!interval_valid(us0, us1)) { failure_code = 23; break; }
        record(INSTRUMENTED, elapsed);
        if (rc_plain || rc_instrumented) { failure_code = 100U + (uint32_t)(rc_instrumented ? rc_instrumented : rc_plain); break; }
        if (memcmp(&primary_output, &comparison_output, sizeof primary_output) != 0) { failure_code = 24; break; }
        ++completed_samples;
        valid += primary_output.valid != 0;
        limited += primary_output.lambda < 1;
        fallback_false += primary_output.fallback == 0;
        output_checksum = (output_checksum * 16777619U) ^ (uint32_t)primary_output.scheduler_status ^ n;
        if (completed_samples == 3000U || completed_samples == 6000U || completed_samples == 12000U) {
            unsigned index = completed_samples == 3000U ? 0U : (completed_samples == 6000U ? 1U : 2U);
            snapshot_t *s = &snapshots[index];
            s->completed = completed_samples; s->valid = valid;
            s->limited = limited; s->fallback_false = fallback_false;
            s->output = primary_output;
            memcpy(s->stats, stats, sizeof stats);
        }
        if (__stack_limit != STACK_PATTERN) { failure_code = 25; break; }
    }
    if (uart_ready) {
        uint32_t start = now();
        int ok = send_text("STAGE8C160," BENCH_ID "," BENCH_BUILD_ID ",160000000,115200\r\n");
        for (unsigned i = 0; i < 3 && ok; ++i)
            if (snapshots[i].completed) ok = report_snapshot(i);
        uint32_t report_cycles = now() - start;
        if (ok) ok = send_text("END,") && send_uint(failure_code) && send_char(',') &&
                     send_uint(completed_samples) && send_char(',') &&
                     send_uint(stack_used()) && send_char(',') &&
                     send_uint(output_checksum) && send_char(',') &&
                     send_uint(report_cycles) && send_text("\r\n");
        if (!ok) failure_code = 26;
        if (!wait_mask(&USART2->ISR, USART_ISR_TC, USART_ISR_TC)) failure_code = 26;
    }
    for (;;) { __WFI(); }
}
