#include "offline_pipeline.h"
#include "actuator_compensation.h"
#include "excitation_scaling.h"
#include "fourier_command.h"
#include "fourier_scheduler.h"
#include "stm32g474xx.h"
#include <math.h>
#include <stdint.h>
#include <string.h>

#ifndef BENCH_LONG_SAMPLES
#define BENCH_LONG_SAMPLES 120000U
#endif

enum { PLL, SCHEDULER, COMPENSATION, SCALING, REGULATOR, WAVEFORM,
       GOVERNOR, PROTECTION, TOTAL, OVERHEAD, REGULATOR_PI, COUNT };

typedef struct {
    uint32_t minimum, maximum, count;
    uint64_t sum;
} statistics_t;

static statistics_t statistics[COUNT];
static volatile uint32_t checksum;
static volatile uint32_t failure;
static volatile uint32_t ticks;

void SysTick_Handler(void) { ++ticks; }

static uint32_t now(void) { return DWT->CYCCNT; }
static void record(unsigned index, uint32_t start)
{
    uint32_t elapsed = now() - start;
    statistics_t *s = &statistics[index];
    if (s->count == 0U || elapsed < s->minimum) s->minimum = elapsed;
    if (elapsed > s->maximum) s->maximum = elapsed;
    s->sum += elapsed;
    ++s->count;
}

adaptive_pll_output_t __real_adaptive_pll_step(adaptive_pll_state_t *, pll_real_t);
adaptive_pll_output_t __wrap_adaptive_pll_step(adaptive_pll_state_t *s, pll_real_t theta)
{
    uint32_t t = now();
    adaptive_pll_output_t result = __real_adaptive_pll_step(s, theta);
    record(PLL, t);
    return result;
}

fourier_scheduler_status_t __real_fourier_scheduler_evaluate(double, bool, double, int, fourier_scheduler_output_t *);
fourier_scheduler_status_t __wrap_fourier_scheduler_evaluate(double a, bool v, double z, int m, fourier_scheduler_output_t *o)
{
    uint32_t t = now();
    fourier_scheduler_status_t r = __real_fourier_scheduler_evaluate(a, v, z, m, o);
    record(SCHEDULER, t);
    return r;
}

actuator_compensation_status_t __real_actuator_compensation_evaluate(const actuator_compensation_input_t *, actuator_compensation_output_t *);
actuator_compensation_status_t __wrap_actuator_compensation_evaluate(const actuator_compensation_input_t *i, actuator_compensation_output_t *o)
{
    uint32_t t = now();
    actuator_compensation_status_t r = __real_actuator_compensation_evaluate(i, o);
    record(COMPENSATION, t);
    return r;
}

excitation_scaling_status_t __real_excitation_scaling_evaluate(const excitation_scaling_input_t *, excitation_scaling_output_t *);
excitation_scaling_status_t __wrap_excitation_scaling_evaluate(const excitation_scaling_input_t *i, excitation_scaling_output_t *o)
{
    uint32_t t = now();
    excitation_scaling_status_t r = __real_excitation_scaling_evaluate(i, o);
    record(SCALING, t);
    return r;
}

amplitude_regulator_status_t __real_amplitude_regulator_step(amplitude_regulator_state_t *, const amplitude_regulator_input_t *, amplitude_regulator_output_t *);
amplitude_regulator_status_t __wrap_amplitude_regulator_step(amplitude_regulator_state_t *s, const amplitude_regulator_input_t *i, amplitude_regulator_output_t *o)
{
    uint32_t t = now();
    amplitude_regulator_status_t r = __real_amplitude_regulator_step(s, i, o);
    record(REGULATOR, t);
    return r;
}

fourier_command_status_t __real_fourier_command_evaluate(const fourier_command_input_t *, fourier_command_output_t *);
fourier_command_status_t __wrap_fourier_command_evaluate(const fourier_command_input_t *i, fourier_command_output_t *o)
{
    uint32_t t = now();
    fourier_command_status_t r = __real_fourier_command_evaluate(i, o);
    record(WAVEFORM, t);
    return r;
}

predictive_governor_status_t __real_predictive_governor_step(predictive_governor_state_t *, const predictive_governor_input_t *, predictive_governor_output_t *);
predictive_governor_status_t __wrap_predictive_governor_step(predictive_governor_state_t *s, const predictive_governor_input_t *i, predictive_governor_output_t *o)
{
    uint32_t t = now();
    predictive_governor_status_t r = __real_predictive_governor_step(s, i, o);
    record(GOVERNOR, t);
    return r;
}

low_amplitude_status_t __real_low_amplitude_step(low_amplitude_state_t *, const low_amplitude_input_t *, low_amplitude_output_t *);
low_amplitude_status_t __wrap_low_amplitude_step(low_amplitude_state_t *s, const low_amplitude_input_t *i, low_amplitude_output_t *o)
{
    uint32_t t = now();
    low_amplitude_status_t r = __real_low_amplitude_step(s, i, o);
    record(PROTECTION, t);
    return r;
}

static void send_char(char c)
{
    while ((USART2->ISR & USART_ISR_TXE_TXFNF) == 0U) {}
    USART2->TDR = (uint8_t)c;
}

static void send_text(const char *s)
{
    while (*s != '\0') send_char(*s++);
}

static void send_uint(uint32_t value)
{
    char digits[10];
    unsigned n = 0U;
    do { digits[n++] = (char)('0' + value % 10U); value /= 10U; } while (value != 0U);
    while (n != 0U) send_char(digits[--n]);
}

static void report(void)
{
    unsigned i;
    send_text("STAGE8C,clock_hz,"); send_uint(SystemCoreClock);
    send_text(",samples,"); send_uint(BENCH_LONG_SAMPLES);
    send_text(",checksum,"); send_uint(checksum);
    send_text(",failure,"); send_uint(failure); send_text("\r\n");
    for (i = 0U; i < COUNT; ++i) {
        send_text("C,"); send_uint(i); send_char(',');
        send_uint(statistics[i].count); send_char(',');
        send_uint(statistics[i].minimum); send_char(',');
        send_uint(statistics[i].maximum); send_text("\r\n");
    }
}

static int hardware_init(void)
{
    uint32_t before;
    SystemCoreClockUpdate();
    if (SystemCoreClock != 16000000U ||
        (RCC->CFGR & RCC_CFGR_PPRE1) != 0U) return 1;
    RCC->AHB2ENR |= RCC_AHB2ENR_GPIOAEN;
    RCC->APB1ENR1 |= RCC_APB1ENR1_USART2EN;
    (void)RCC->APB1ENR1;
    GPIOA->MODER = (GPIOA->MODER & ~(3U << 4)) | (2U << 4);
    GPIOA->AFR[0] = (GPIOA->AFR[0] & ~(15U << 8)) | (7U << 8);
    USART2->CR1 = 0U;
    USART2->BRR = (SystemCoreClock + 57600U) / 115200U;
    USART2->CR1 = USART_CR1_TE | USART_CR1_UE;
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0U;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    before = now();
    for (volatile unsigned i = 0; i < 100U; ++i) {}
    return now() == before ? 2 : 0;
}

int main(void)
{
    offline_state_t state;
    offline_input_t in = {0};
    offline_output_t out;
    amplitude_regulator_state_t pi_state;
    amplitude_regulator_input_t pi = {0};
    amplitude_regulator_output_t pi_out;
    uint32_t n, t;
    int status;
    failure = (uint32_t)hardware_init();
    if (failure != 0U) for (;;) {}
    if (offline_reset(&state) != 0 || amplitude_regulator_init(&pi_state) != AMPLITUDE_REGULATOR_OK)
        failure = 3U;
    for (n = 0U; n < 1000U; ++n) {
        t = now();
        record(OVERHEAD, t);
    }
    pi.kp = 1.0; pi.ki = 0.25; pi.rate_limit_per_s = 1.0;
    pi.sample_time_s = 0.005; pi.enabled = true; pi.valid = true; pi.target_deg = 40;
    for (n = 0U; n < 600U && failure == 0U; ++n) {
        pi.amplitude_rad = 0.6 + 0.01 * cos((double)n * 0.026);
        pi.enabled = n < 300U || n >= 310U;
        pi.valid = n != 450U;
        t = now();
        status = (int)amplitude_regulator_step(&pi_state, &pi, &pi_out);
        record(REGULATOR_PI, t);
        if (status != 0) failure = 100U + (uint32_t)status;
    }
    for (n = 0U; n < BENCH_LONG_SAMPLES && failure == 0U; ++n) {
        in.time_s = (double)n * 0.005;
        in.theta_rad = 0.6 * cos(5.2 * in.time_s);
        in.target_deg = n % 2000U < 1000U ? 40 : 25;
        in.stroke_mm = 7.5;
        in.mode = n % 4000U < 2000U ? 5 : 3;
        in.regulator_enabled = n % 1200U >= 600U;
        in.protection_enabled = 1;
        in.reset = n == 0U || (n > 0U && n % 30000U == 0U);
        t = now();
        status = offline_step(&state, &in, &out);
        record(TOTAL, t);
        if (status != 0) { failure = 1000U + (uint32_t)status; break; }
        {
            const unsigned char *p = (const unsigned char *)&out;
            for (unsigned j = 0U; j < sizeof(out); ++j) checksum = (checksum * 16777619U) ^ p[j];
        }
    }
    report();
    for (;;) {}
}
