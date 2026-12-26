#include "af_virtual_steps.h"
#include "af_virtual_plan.h"
#include "af_virtual_metrics.h"

#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { uint32_t CR1, ARR, CNT, EGR, SR; } FakeTimer;
typedef struct { uint32_t CYCCNT; } FakeDwt;
typedef uint32_t practical_af_lifecycle_t;
static FakeTimer timer2, timer6, timer7;
static FakeDwt dwt;
#define TIM2 (&timer2)
#define TIM6 (&timer6)
#define TIM7 (&timer7)
#define DWT (&dwt)
#define TIM_CR1_CEN 1U
#define TIM_EGR_UG 1U
#define TIM_SR_UIF 1U
#define TIM6_DAC_IRQn 1U
#define CLOSED_LOOP_PHASE_IDLE 0U
#define TIM6_TRAJECTORY_OWNER_NONE 0U
#define TIM6_TRAJECTORY_OWNER_SINE 1U
#define TIM6_TRAJECTORY_OWNER_PARAMETRIC 2U
#define TIM6_TRAJECTORY_OWNER_RETURN_ZERO 3U
#define TIM6_TRAJECTORY_OWNER_VIRTUAL_DIAGNOSTIC 4U
#define TIM6_TRAJECTORY_OWNER_AF_PHYSICAL 5U
#define STEP_PORT 1U
#define STEP_PIN 1U
#define DIR_PORT 2U
#define DIR_PIN 2U
#define DIR_UP 0U
#define DIR_DOWN 1U
#define PRACTICAL_AF_IDLE 0U
#define PRACTICAL_AF_ARMED_SHADOW 4U
#define PRACTICAL_AF_NORMAL_TERMINATION 5U
#define PRACTICAL_AF_INHIBITED 6U
#define PRACTICAL_AF_FAULTED 7U
#define ADAPTIVE_PLL_INPUT_REJECTED 4U
#define UART_RX_BUF_SIZE 80U
#define UART_RX_RING_SIZE 128U
#define CLOSED_LOOP_COMMAND_SIGN (-1.0f)

static uint32_t g_tim6TrajectoryOwner;
static uint32_t g_tim6IrqCount, g_uartErrors, g_uartRxOverflowCount;
static uint8_t g_estopLatched, g_estopPending;
static uint32_t g_afClockHz = 160000000U;
static uint8_t g_afTimingReady = 1U, g_uartRxOverflow, g_closedLoopFault;
static uint8_t g_closedLoopFaultPending;
static uint8_t g_closedLoopActuatorPhase, g_parametricTestRunning, g_liveTelemetry;
static uint8_t g_recording, g_uartDiscardLine;
static uint8_t g_pendulumAngleSafetyAvailable = 1U, g_angleZeroValid = 1U, g_dir;
static uint8_t commissioning_ready;
static volatile uint8_t g_homed;
static volatile uint32_t g_travelSteps;
static volatile int32_t g_positionSteps;
static volatile float g_stepsPerMm = 40.0f;
static uint8_t upper_limit, lower_limit;
static uint16_t g_uartRxTail, g_uartRxHead;
static uint8_t g_uartRxRing[UART_RX_RING_SIZE], g_rxLineTooLong, g_lastRxWasCr;
static uint8_t g_suppressPromptOnce;
static uint32_t g_rxIdx;
static char g_rxBuf[UART_RX_BUF_SIZE], uart_output[8192];
static uint8_t fake_motion, fake_af, fake_return;
static uint32_t legacy_timer_calls, normal_dispatch;
static uint32_t owner_on_disable;
static uint8_t estop_on_disable;
static uint32_t af_command_dispatch;
static uint32_t clear_pending_calls;
static uint32_t waveform_max_irqs, waveform_max_short_streak;
typedef struct { uint32_t time, port, value; } MockEdge;
static MockEdge gpio_edges[40000];
static uint32_t gpio_edge_count, step_level, dir_level;
static uint8_t simulate_gpio_delay;
static struct
{
    struct { uint8_t shadow_mode; float stroke_mm; uint32_t duration_ms; } config;
    volatile practical_af_lifecycle_t lifecycle;
    volatile uint32_t fault_status;
    float raw_fourier_m;
} g_practicalAdaptiveFourier = {{1U, 7.5f, 15000U}, PRACTICAL_AF_IDLE, 0U, 0.0f};

static uint32_t __get_PRIMASK(void) { return 0U; }
static void __disable_irq(void)
{
    if (estop_on_disable != 0U)
    {
        g_estopLatched = g_estopPending = 1U;
        estop_on_disable = 0U;
    }
    if (owner_on_disable != 0U)
    {
        g_tim6TrajectoryOwner = owner_on_disable;
        owner_on_disable = 0U;
    }
}
static void __enable_irq(void) {}
static void HAL_NVIC_ClearPendingIRQ(uint32_t irq) { (void)irq; clear_pending_calls++; }
static void UartPrint(const char *text)
{
    assert(strlen(uart_output) + strlen(text) < sizeof(uart_output));
    strcat(uart_output, text);
}
static uint8_t PracticalAfIsActive(void) { return fake_af; }
static uint8_t PracticalAfForegroundAllowed(void) { return 1U; }
static uint8_t PivotMotionIsActive(void) { return fake_motion; }
static uint8_t ClosedLoopActuatorIsActive(void) { return g_tim6TrajectoryOwner != 0U; }
static uint8_t ReturnToZeroIsActive(void) { return fake_return; }
static uint8_t UpperLimitPressed(void) { return upper_limit; }
static uint8_t LowerLimitPressed(void) { return lower_limit; }
static uint8_t PendulumAngleSafetyReadyForMotion(void) { return g_pendulumAngleSafetyAvailable; }
static uint8_t ActiveState(uint8_t on) { return on; }
static void HAL_GPIO_WritePin(uint32_t port, uint32_t pin, uint8_t value)
{
    uint32_t *level = port == STEP_PORT ? &step_level : &dir_level;
    assert((port == STEP_PORT && pin == STEP_PIN) ||
           (port == DIR_PORT && pin == DIR_PIN));
    if (simulate_gpio_delay != 0U)
        timer2.CNT += port == DIR_PORT ? 3U : value != 0U ? 2U : 1U;
    if (*level != value)
    {
        assert(gpio_edge_count < sizeof(gpio_edges) / sizeof(gpio_edges[0]));
        gpio_edges[gpio_edge_count++] = (MockEdge){timer2.CNT, port, value};
        *level = value;
    }
}
static uint8_t EstopBlocked(void) { return g_estopLatched; }
static uint8_t EstopTryStepHigh(void)
{
    HAL_GPIO_WritePin(STEP_PORT, STEP_PIN, ActiveState(1U));
    return 1U;
}
static void ParametricV2OnTimer(void) { legacy_timer_calls++; }
static void ClosedLoopActuatorOnTimer(void) { legacy_timer_calls++; }
static void VirtualStepDiagnosticOnTimer(void);
static void practical_af_stop(void *state)
{
    (void)state;
    fake_af = 0U;
    if (g_practicalAdaptiveFourier.lifecycle != PRACTICAL_AF_FAULTED)
        g_practicalAdaptiveFourier.lifecycle = PRACTICAL_AF_NORMAL_TERMINATION;
}
static void practical_af_fault(void *state, uint32_t reason)
{
    (void)state;
    fake_af = 0U;
    g_practicalAdaptiveFourier.lifecycle = PRACTICAL_AF_FAULTED;
    g_practicalAdaptiveFourier.fault_status = reason;
}
static void ProcessPracticalAdaptiveFourierCommand(char *line)
{
    af_command_dispatch++;
    if (strcmp(line, "af start") == 0)
    {
        fake_af = 1U;
        g_practicalAdaptiveFourier.lifecycle = 1U;
    }
    else if (strcmp(line, "af arm") == 0)
        g_practicalAdaptiveFourier.lifecycle = PRACTICAL_AF_ARMED_SHADOW;
    else if (strcmp(line, "af status") == 0)
        UartPrint("af_status mocked\r\n");
}

#include "stage101_globals.inc"
#define PhysicalCommissioningReady ProductionPhysicalCommissioningReady
#include "stage101_gate.inc"
#undef PhysicalCommissioningReady
/* Existing tests use a mock gate; value 2 exercises actual production logic. */
static uint8_t PhysicalCommissioningReady(void)
{
    return commissioning_ready == 2U ? ProductionPhysicalCommissioningReady() : commissioning_ready;
}
#include "stage101_functions.inc"
#include "stage101_irq.inc"

static void guarded_line(char *line)
{
#include "stage101_guard.inc"
    normal_dispatch++;
}

static void ProcessLine(char *line) { guarded_line(line); }
#include "stage101_polluart.inc"

static void receive_line(const char *text)
{
    for (size_t i = 0U; text[i] != '\0'; i++)
    {
        uint16_t next = (uint16_t)((g_uartRxHead + 1U) % UART_RX_RING_SIZE);
        assert(next != g_uartRxTail);
        g_uartRxRing[g_uartRxHead] = (uint8_t)text[i];
        g_uartRxHead = next;
    }
    for (uint32_t i = 0U; g_uartRxTail != g_uartRxHead && i < UART_RX_RING_SIZE; i++)
        PollUart();
    assert(g_uartRxTail == g_uartRxHead);
}

static void advance_timer(uint32_t elapsed)
{
    timer2.CNT += elapsed;
    dwt.CYCCNT += 500U;
    timer6.SR = TIM_SR_UIF;
    TIM6_DAC_IRQHandler();
}

static void normal_termination_plan_cleanup(void)
{
    char live[] = "af vlive", start[] = "af start", arm[] = "af arm";
    char exit[] = "af vexit", mode[] = "af mode physical", authorize[] = "af authorize";
    uint32_t edges;

    guarded_line(live);
    guarded_line(start);
    guarded_line(arm);
    for (uint32_t i = 0U; i < 2U; i++)
    {
        uint32_t now = timer2.CNT;
        g_practicalAdaptiveFourier.raw_fourier_m = 0.003f;
        VirtualLivePublish(now, now, i);
        for (uint32_t tick = 0U; tick < 100U; tick++)
            advance_timer(50U);
    }
    assert(g_virtualLivePlanValid[0] && g_virtualLivePlanValid[1]);
    g_practicalAdaptiveFourier.lifecycle = PRACTICAL_AF_NORMAL_TERMINATION;
    fake_af = 0U;
    VirtualLiveService();
    for (uint32_t i = 0U; i < 2000U && g_virtualDiagnosticRunning; i++)
        advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 2U);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    assert(g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_NONE);
    assert((timer6.CR1 & TIM_CR1_CEN) == 0U && timer6.SR == 0U);
    VirtualLivePublish(timer2.CNT, timer2.CNT, 2U);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    edges = g_virtualDiagnosticEdgeCount;
    guarded_line(exit);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    VirtualLivePublish(timer2.CNT, timer2.CNT, 2U);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);

    guarded_line(live);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEdgeCount == 0U);
    assert(g_virtualDiagnosticState.position_steps == 0 && edges > 0U);
    guarded_line(start);
    guarded_line(arm);
    g_practicalAdaptiveFourier.raw_fourier_m = 0.0f;
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    for (uint32_t i = 0U; i < 100U; i++)
        advance_timer(50U);
    assert(g_virtualDiagnosticState.position_steps == 0 && g_virtualDiagnosticEdgeCount == 0U);
    guarded_line("af stop");
    for (uint32_t i = 0U; i < 2000U && g_virtualDiagnosticRunning; i++)
        advance_timer(50U);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);

    /* Exit clears residual validity without stopping an unrelated owner. */
    g_virtualLivePlanValid[0] = g_virtualLivePlanValid[1] = 1U;
    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_PARAMETRIC;
    timer6.CR1 |= TIM_CR1_CEN;
    guarded_line(exit);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    assert(g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_PARAMETRIC);
    assert((timer6.CR1 & TIM_CR1_CEN) != 0U);
    edges = g_virtualDiagnosticEdgeCount;
    advance_timer(50U);
    assert(g_virtualDiagnosticEdgeCount == edges);
    timer6.CR1 = 0U;
    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_NONE;

    g_homed = 1U;
    g_travelSteps = 1000U;
    g_stepsPerMm = 40.0f;
    g_positionSteps = 0;
    guarded_line(mode);
    guarded_line(authorize);
#if defined(AF_LOW_STROKE_COMMISSIONING) && AF_LOW_STROKE_COMMISSIONING == 1U
    assert(ProductionPhysicalCommissioningReady());
#else
    assert(!ProductionPhysicalCommissioningReady());
#endif
    assert(g_afPhysicalAuthorized);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEdgeCount == edges &&
           (timer6.CR1 & TIM_CR1_CEN) == 0U);
}

static int waveform_trial(float amplitude_mm, float phase, uint32_t tick_us)
{
    char live[] = "af vlive", start[] = "af start", arm[] = "af arm";
    char stop[] = "af stop", exit[] = "af vexit";
    static const uint32_t varying_overhead[] = {2U, 9U, 0U, 6U, 3U, 7U, 5U, 4U};
    uint32_t base, next_tick, irq_count = 0U, short_streak = 0U;
    int fault;
    uart_output[0] = '\0';
    guarded_line(live);
    guarded_line(start);
    guarded_line(arm);
    assert(g_virtualDiagnosticSession && fake_af);
    base = timer2.CNT;
    next_tick = base + tick_us;
    for (uint32_t i = 0U; i < 200U && (i == 0U || g_virtualDiagnosticRunning); i++)
    {
        uint32_t scheduled = base + i * 5000U;
        timer2.CNT = scheduled;
        g_practicalAdaptiveFourier.raw_fourier_m =
            0.001f * amplitude_mm * cosf((float)i * 0.055f + phase);
        VirtualLivePublish(scheduled, scheduled, i);
        if (i == 0U)
            next_tick = scheduled + timer6.ARR + 1U + tick_us - 50U;
        while (next_tick < scheduled + 5000U && g_virtualDiagnosticRunning)
        {
            af_virtual_state_t before = g_virtualDiagnosticState;
            uint32_t overhead;
            timer2.CNT = next_tick;
            dwt.CYCCNT += 500U;
            timer6.SR = TIM_SR_UIF;
            TIM6_DAC_IRQHandler();
            assert(timer6.ARR >= 1U);
            if (g_virtualDiagnosticState.direction != before.direction)
            {
                assert(!before.high);
                assert(!before.have_fall ||
                       timer2.CNT - before.last_fall_us >= before.config.dir_hold_us);
            }
            if (g_virtualDiagnosticState.position_steps != before.position_steps)
            {
                assert(g_virtualDiagnosticState.high && !before.high);
                assert(labs((long)g_virtualDiagnosticState.position_steps -
                            (long)before.position_steps) == 1L);
                assert(!before.have_rise ||
                       timer2.CNT - before.last_rise_us >= before.config.min_step_period_us);
                assert(!before.have_fall ||
                       timer2.CNT - before.last_fall_us >= before.config.low_us);
                assert(timer2.CNT - before.last_dir_us >= before.config.dir_setup_us);
            }
            if (before.high && !g_virtualDiagnosticState.high)
                assert(timer2.CNT - before.last_rise_us >= before.config.high_us);
            assert(fabsf(g_virtualLivePositionMm) <= 7.5001f);
            assert(fabsf(g_virtualLiveVelocityMmS) <= 80.001f);
            assert(fabsf(g_virtualLiveAccelerationMmS2) <= 2000.1f);
            overhead = tick_us == 59U ?
                varying_overhead[irq_count % (sizeof(varying_overhead) / sizeof(varying_overhead[0]))] :
                tick_us - 50U;
            irq_count++;
            if (timer6.ARR + 1U + overhead <= 10U)
            {
                short_streak++;
                if (short_streak > waveform_max_short_streak)
                    waveform_max_short_streak = short_streak;
            }
            else
                short_streak = 0U;
            next_tick += timer6.ARR + 1U + overhead;
            if (g_virtualDiagnosticState.fault != AF_VIRTUAL_OK)
                break;
        }
        if (g_virtualDiagnosticState.fault != AF_VIRTUAL_OK)
            break;
    }
    fault = g_virtualDiagnosticState.fault;
    if (irq_count > waveform_max_irqs)
        waveform_max_irqs = irq_count;
    if (fault != AF_VIRTUAL_OK)
    {
        assert(g_virtualFaultSnapshot.valid &&
               g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_SCHEDULER &&
               g_virtualFaultSnapshot.virtualFault == AF_VIRTUAL_POSITION_ERROR);
        assert(labs((long)g_virtualFaultSnapshot.desiredSteps -
                    (long)g_virtualFaultSnapshot.positionSteps) == 3L);
        printf("waveform tick=%lu amplitude=%.2f phase=%.2f fault=%d time_us=%lu position=%ld reference=%.3f velocity=%.3f\n",
               (unsigned long)tick_us, (double)amplitude_mm, (double)phase, fault,
               (unsigned long)(timer2.CNT - base), (long)g_virtualDiagnosticState.position_steps,
               (double)g_virtualLivePositionMm, (double)g_virtualLiveVelocityMmS);
    }
    if (fault != AF_VIRTUAL_OK)
        VirtualLiveService();
    else
        guarded_line(stop);
    for (uint32_t i = 0U; i < 2000U && g_virtualDiagnosticRunning; i++)
        advance_timer(timer6.ARR + 1U + tick_us - 50U);
    assert(!g_virtualDiagnosticRunning);
    if (fault == AF_VIRTUAL_OK)
        assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_OK && g_virtualDiagnosticEnd == 2U);
    if (fake_af)
        VirtualLiveService();
    guarded_line(exit);
    return fault;
}

static void physical_begin(void)
{
    char mode[] = "af mode physical", authorize[] = "af authorize";
    char start[] = "af start", arm[] = "af arm";
    g_homed = 1U;
    g_travelSteps = 1000U;
    g_stepsPerMm = 40.0f;
    g_positionSteps = 0;
    g_closedLoopFault = upper_limit = lower_limit = 0U;
    g_pendulumAngleSafetyAvailable = g_angleZeroValid = 1U;
    guarded_line(mode);
    guarded_line(authorize);
    assert(g_afPhysicalRequested && g_afPhysicalAuthorized);
    guarded_line(start);
    assert(g_virtualDiagnosticSession && g_afPhysicalOutput && fake_af &&
           g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_AF_PHYSICAL);
    assert(!g_virtualDiagnosticRunning && !step_level);
    guarded_line(arm);
    assert(g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_ARMED_SHADOW);
}

static void physical_exit(void)
{
    char exit[] = "af vexit";
    assert(!g_virtualDiagnosticRunning && !g_afPhysicalAuthorized &&
           g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_NONE && !step_level);
    guarded_line(exit);
    assert(!g_virtualDiagnosticSession && !g_afPhysicalOutput);
}

static void physical_waveform_trial(float phase, uint32_t interrupt_overhead_us)
{
    char stop[] = "af stop";
    af_virtual_config_t config = g_virtualDiagnosticConfig;
    uint32_t base, next_tick = 0U, initial_edges, ticks = 0U, direction_changes = 0U;
    int32_t counted = 0;
    uint32_t last_rise = 0U, last_fall = 0U, last_dir = 0U;
    uint8_t have_rise = 0U, have_fall = 0U, have_dir = 0U, high = 0U;
    uint32_t direction = dir_level;
    uart_output[0] = '\0';
    initial_edges = gpio_edge_count;
    physical_begin();
    assert(gpio_edge_count == initial_edges);
    base = timer2.CNT;
    for (uint32_t i = 0U; i < 300U; i++)
    {
        uint32_t scheduled = base + i * 5000U;
        timer2.CNT = scheduled;
        g_practicalAdaptiveFourier.raw_fourier_m =
            (g_practicalAdaptiveFourier.config.stroke_mm == 0.5f ? 0.0005f : 0.007288f) *
            cosf((float)i * 0.055f + phase);
        VirtualLivePublish(scheduled, scheduled, i);
        if (i == 0U)
            next_tick = scheduled + timer6.ARR + 1U + interrupt_overhead_us;
        while (next_tick < scheduled + 5000U && g_virtualDiagnosticRunning)
        {
            advance_timer(next_tick - timer2.CNT);
            ticks++;
            assert(g_positionSteps == -g_virtualDiagnosticState.position_steps);
            assert(labs((long)g_positionSteps) <=
                   (long)floorf(g_practicalAdaptiveFourier.config.stroke_mm * 40.0f));
            assert(fabsf(g_virtualLiveVelocityMmS) <=
                   (float)g_virtualLiveTrajectory.limits.max_velocity_mm_s + 0.001f);
            assert(fabsf(g_virtualLiveAccelerationMmS2) <= 2000.1f);
            next_tick = timer2.CNT + timer6.ARR + 1U + interrupt_overhead_us;
        }
        assert(g_virtualDiagnosticRunning && g_virtualDiagnosticState.fault == AF_VIRTUAL_OK);
    }
    uart_output[0] = 0;
    guarded_line(stop);
    assert(strstr(uart_output, "physical stop requested") && strstr(uart_output, "braking may continue"));
    assert(!g_afPhysicalAuthorized && g_afPhysicalBraking);
    for (uint32_t i = 0U; i < 5000U && g_virtualDiagnosticRunning; i++)
        advance_timer(timer6.ARR + 3U);
    assert(g_virtualDiagnosticEnd == 2U && g_virtualDiagnosticState.fault == AF_VIRTUAL_OK);
    assert(g_homed && !g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    assert(g_virtualLivePeakPlannedVelocity <= 80.001f &&
           g_virtualLivePeakPlannedAcceleration <= 2000.1f);
    physical_exit();
    assert(strstr(uart_output, "physical session exited"));
    for (uint32_t i = initial_edges; i < gpio_edge_count; i++)
    {
        MockEdge event = gpio_edges[i];
        if (event.port == DIR_PORT)
        {
            assert(!high && (!have_fall || event.time - last_fall >= config.dir_hold_us));
            direction = event.value;
            direction_changes++;
            last_dir = event.time;
            have_dir = 1U;
        }
        else if (event.value != 0U)
        {
            assert(!high &&
                   (!have_rise || event.time - last_rise >= config.min_step_period_us) &&
                   (!have_fall || event.time - last_fall >= config.low_us) &&
                   (!have_dir || event.time - last_dir >= config.dir_setup_us));
            high = 1U;
            last_rise = event.time;
            have_rise = 1U;
            counted += direction == DIR_UP ? 1 : -1;
        }
        else
        {
            assert(high && event.time - last_rise >= config.high_us);
            high = 0U;
            last_fall = event.time;
            have_fall = 1U;
        }
    }
    assert(!high && have_rise && have_dir && direction_changes >= 2U &&
           counted == g_positionSteps && ticks > 10000U);
}

static void physical_fault_trial(uint32_t fault)
{
    char start[] = "af start", forbidden[] = "home";
    char mode[] = "af mode physical", authorize[] = "af authorize", shadow[] = "af mode shadow";
    uint32_t base, next_tick = 0U, completed_edges;
    uart_output[0] = '\0';
    commissioning_ready = 1U;
    physical_begin();
    guarded_line(forbidden);
    assert(g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_AF_PHYSICAL);
    base = timer2.CNT;
    for (uint32_t i = 0U; i < 12U; i++)
    {
        uint32_t scheduled = base + i * 5000U;
        timer2.CNT = scheduled;
        g_practicalAdaptiveFourier.raw_fourier_m = 0.007288f;
        VirtualLivePublish(scheduled, scheduled, i);
        if (i == 0U)
            next_tick = scheduled + timer6.ARR + 3U;
        while (next_tick < scheduled + 5000U && g_virtualDiagnosticRunning)
        {
            advance_timer(next_tick - timer2.CNT);
            next_tick = timer2.CNT + timer6.ARR + 3U;
        }
        assert(g_virtualDiagnosticRunning && g_virtualDiagnosticState.fault == AF_VIRTUAL_OK);
    }
    if (fault == 0U) upper_limit = 1U;
    if (fault == 1U) g_pendulumAngleSafetyAvailable = 0U;
    if (fault == 2U) commissioning_ready = 0U;
    if (fault == 3U)
        advance_timer(151U);
    else if (fault == 4U)
    {
        for (uint32_t i = 0U; i < 500U && g_virtualDiagnosticRunning; i++)
            advance_timer(timer6.ARR + 3U);
    }
    else if (fault == 5U || fault == 7U || fault == 8U || fault == 9U)
    {
        fake_af = 0U;
        g_practicalAdaptiveFourier.lifecycle =
            fault == 9U ? PRACTICAL_AF_NORMAL_TERMINATION :
            fault == 7U ? PRACTICAL_AF_INHIBITED : PRACTICAL_AF_FAULTED;
        g_practicalAdaptiveFourier.fault_status = fault == 5U ? 1U : 4U;
        advance_timer(timer6.ARR + 3U);
        assert(!g_afPhysicalAuthorized && g_afPhysicalBraking);
        for (uint32_t i = 0U; i < 5000U && g_virtualDiagnosticRunning; i++)
            advance_timer(timer6.ARR + 3U);
    }
    else if (fault == 6U)
        PhysicalEmergencyStop(64U);
    else
        advance_timer(timer6.ARR + 3U);
    assert(!g_virtualDiagnosticRunning &&
           g_virtualDiagnosticEnd == (fault == 9U ? 2U : 3U) &&
           !g_afPhysicalAuthorized && !g_afPhysicalBraking && !step_level);
    if (fault == 9U)
    {
        assert(!g_virtualFaultSnapshot.valid &&
               g_virtualDiagnosticState.fault == AF_VIRTUAL_OK);
        assert(g_homed && !g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
        physical_exit();
        return;
    }
    assert(g_virtualFaultSnapshot.valid);
    assert(!g_homed && !g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    if (fault == 3U)
        assert(g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_TICK);
    else if (fault == 4U)
        assert(g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_PLAN_MISSING);
    else if (fault == 5U || fault == 7U || fault == 8U)
        assert(g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_SHADOW);
    else
        assert(g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_PHYSICAL_INTERLOCK);
    if (fault == 0U)
        assert(g_closedLoopFault == 1U && g_closedLoopFaultPending);
    VirtualLiveService();
    assert(!fake_af);
    completed_edges = gpio_edge_count;
    guarded_line(start);
    advance_timer(50U);
    assert(!fake_af && gpio_edge_count == completed_edges && !g_afPhysicalAuthorized);
    physical_exit();
    upper_limit = 0U;
    g_closedLoopFault = g_closedLoopFaultPending = 0U;
    g_pendulumAngleSafetyAvailable = 1U;
    commissioning_ready = 1U;
    /* Restored mock conditions must not restore home or restart motion. */
    guarded_line(mode);
    guarded_line(authorize);
    assert(!g_homed && !g_afPhysicalAuthorized);
    guarded_line(start);
    assert(!g_virtualDiagnosticSession && !g_virtualDiagnosticRunning &&
           gpio_edge_count == completed_edges);
    guarded_line(shadow);
}

static void physical_emergency_high_test(void)
{
    uint32_t base, next_tick = 0U, initial_steps;
    uart_output[0] = '\0';
    commissioning_ready = 1U;
    physical_begin();
    base = timer2.CNT;
    for (uint32_t i = 0U; i < 50U && !step_level; i++)
    {
        uint32_t scheduled = base + i * 5000U;
        timer2.CNT = scheduled;
        g_practicalAdaptiveFourier.raw_fourier_m = 0.007288f;
        VirtualLivePublish(scheduled, scheduled, i);
        if (i == 0U)
            next_tick = scheduled + timer6.ARR + 3U;
        while (next_tick < scheduled + 5000U && !step_level && g_virtualDiagnosticRunning)
        {
            advance_timer(next_tick - timer2.CNT);
            next_tick = timer2.CNT + timer6.ARR + 3U;
        }
        assert(g_virtualDiagnosticRunning);
    }
    assert(step_level && g_afPhysicalStepHigh);
    initial_steps = (uint32_t)g_positionSteps;
    PhysicalEmergencyStop(64U);
    assert(!step_level && !g_afPhysicalAuthorized && !g_afPhysicalBraking &&
           (uint32_t)g_positionSteps == initial_steps);
    assert(!g_homed && !g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    VirtualLiveService();
    physical_exit();
}

int main(void)
{
    char start[] = "af vtest", forbidden[] = "run 1";
    char stop[] = "af vstop", exit[] = "af vexit";
    char configure[] = "af vtime 6 7 11 8";
    char invalid[] = "af vtime 6 7 11 8 extra";
    char live[] = "af vlive", afstart[] = "af start", arm[] = "af arm";
    char physical_check[] = "af pcheck", report[] = "af vreport";
    char afstop[] = "af stop";
    char shadow_off[] = "af shadow 0";
    char zero[] = "zero", fault_report[] = "af vfault";
    char physical_mode[] = "af mode physical", shadow_mode[] = "af mode shadow";
    char authorize[] = "af authorize";
    char physical_timing[] = "af vtime 60 160 11 8";
    char default_timing[] = "af vtime 5 5 10 5";
#if defined(AF_LOW_STROKE_COMMISSIONING) && AF_LOW_STROKE_COMMISSIONING == 1U
    assert(ProductionPhysicalCommissioningReady());
#else
    assert(!ProductionPhysicalCommissioningReady());
#endif
    guarded_line(physical_mode);
    guarded_line(authorize);
    assert(g_afPhysicalRequested && !g_afPhysicalAuthorized);
    guarded_line(afstart);
    assert(!g_virtualDiagnosticSession && gpio_edge_count == 0U);
    guarded_line(shadow_mode);
    assert(!g_afPhysicalRequested && !g_afPhysicalAuthorized);
    guarded_line(configure);
    assert(g_virtualDiagnosticConfig.high_us == 6U && g_virtualDiagnosticConfig.low_us == 7U);
    guarded_line(invalid);
    assert(g_virtualDiagnosticConfig.dir_hold_us == 8U);
    g_virtualDiagnosticConfig.high_us = 5U;
    g_virtualDiagnosticConfig.low_us = 5U;
    g_virtualDiagnosticConfig.dir_setup_us = 10U;
    g_virtualDiagnosticConfig.dir_hold_us = 5U;
    guarded_line(physical_check);
    assert(!g_virtualDiagnosticSession);
    g_homed = 1U;
    g_travelSteps = 700U;
    guarded_line(physical_check);
    assert(!g_virtualDiagnosticSession);
    g_travelSteps = 1000U;
    g_stepsPerMm = 39.0f;
    guarded_line(physical_check);
    assert(!g_virtualDiagnosticSession);
    g_stepsPerMm = 40.0f;
    g_positionSteps = 301;
    guarded_line(physical_check);
    assert(!g_virtualDiagnosticSession);
    g_positionSteps = 100;
    upper_limit = 1U;
    guarded_line(physical_check);
    assert(!g_virtualDiagnosticSession);
    upper_limit = 0U;
    guarded_line(physical_check);
    assert(g_virtualPhysicalCheck && g_virtualDiagnosticSession &&
           g_virtualDiagnosticState.position_steps == -100 &&
           fabs(g_virtualLiveTrajectory.position_mm + 2.5) < 0.0001);
    guarded_line(afstart);
    guarded_line(arm);
    for (uint32_t i = 0U; i < 20U; i++)
    {
        uint32_t scheduled = timer2.CNT;
        g_practicalAdaptiveFourier.raw_fourier_m = 0.004f;
        VirtualLivePublish(scheduled, scheduled, i);
        for (uint32_t j = 0U; j < 100U; j++)
            advance_timer(50U);
        assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_OK && g_positionSteps == 100);
    }
    upper_limit = 1U;
    advance_timer(50U);
    assert(g_virtualFaultSnapshot.valid &&
           g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_PHYSICAL_INTERLOCK &&
           g_virtualFaultSnapshot.detail == 1U);
    while (g_virtualDiagnosticRunning)
        advance_timer(50U);
    VirtualLiveService();
    assert(g_virtualDiagnosticEnd == 3U && g_positionSteps == 100 &&
           g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_FAULTED);
    uart_output[0] = '\0';
    guarded_line(report);
    assert(strstr(uart_output, "physical_check authorized=0") &&
           strstr(uart_output, "initial_commanded_steps=100 gpio_edges=0"));
    guarded_line(exit);
    upper_limit = 0U;
    g_homed = 0U;
    g_positionSteps = 0;
    for (uint32_t fault = 0U; fault < 6U; fault++)
    {
        g_homed = 1U;
        g_travelSteps = 1000U;
        g_stepsPerMm = 40.0f;
        g_positionSteps = -100;
        guarded_line(physical_check);
        assert(g_virtualDiagnosticSession && g_virtualDiagnosticState.position_steps == 100);
        guarded_line(afstart);
        guarded_line(arm);
        VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
        if (fault == 0U) lower_limit = 1U;
        if (fault == 1U) g_homed = 0U;
        if (fault == 2U) g_travelSteps--;
        if (fault == 3U) g_stepsPerMm = 39.0f;
        if (fault == 4U) g_positionSteps++;
        if (fault == 5U) g_closedLoopFault = 1U;
        advance_timer(50U);
        assert(g_virtualFaultSnapshot.valid &&
               g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_PHYSICAL_INTERLOCK &&
               g_virtualFaultSnapshot.detail == (fault == 0U ? 2U :
                                                 fault == 5U ? 8U : 4U));
        while (g_virtualDiagnosticRunning)
            advance_timer(50U);
        VirtualLiveService();
        assert(g_virtualDiagnosticEnd == 3U &&
               g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_FAULTED);
        guarded_line(exit);
        lower_limit = 0U;
        g_closedLoopFault = 0U;
    }
    g_homed = 1U;
    g_travelSteps = 760U;
    g_stepsPerMm = 40.0f;
    g_positionSteps = -300;
    guarded_line(physical_check);
    assert(g_virtualDiagnosticSession && g_virtualDiagnosticState.position_steps == 300);
    guarded_line(afstart);
    guarded_line(arm);
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    for (uint32_t i = 0U; i < 50U; i++)
        advance_timer(50U);
    guarded_line(afstop);
    for (uint32_t i = 0U; i < 2000U && g_virtualDiagnosticRunning; i++)
        advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 2U &&
           g_virtualDiagnosticState.fault == AF_VIRTUAL_OK && g_positionSteps == -300);
    guarded_line(exit);
    g_travelSteps = 758U;
    guarded_line(physical_check);
    assert(!g_virtualDiagnosticSession);
    g_homed = 0U;
    g_positionSteps = 0;
    fake_motion = 1U;
    guarded_line(start);
    assert(!g_virtualDiagnosticSession && !g_virtualDiagnosticRunning);
    fake_motion = 0U;
    fake_af = 1U;
    guarded_line(start);
    assert(!g_virtualDiagnosticSession && !g_virtualDiagnosticRunning);
    fake_af = 0U;
    timer7.CR1 = TIM_CR1_CEN;
    guarded_line(start);
    assert(!g_virtualDiagnosticSession && !g_virtualDiagnosticRunning);
    timer7.CR1 = 0U;
    for (uint32_t owner = TIM6_TRAJECTORY_OWNER_SINE;
         owner <= TIM6_TRAJECTORY_OWNER_RETURN_ZERO; owner++)
    {
        g_tim6TrajectoryOwner = owner;
        guarded_line(start);
        assert(!g_virtualDiagnosticSession && g_tim6TrajectoryOwner == owner);
        assert(UartConsoleMotionIdle() == 0U);
    }
    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_NONE;
    owner_on_disable = TIM6_TRAJECTORY_OWNER_SINE;
    guarded_line(start);
    assert(!g_virtualDiagnosticSession &&
           g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_SINE);
    assert((timer6.CR1 & TIM_CR1_CEN) == 0U);
    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_NONE;
    /* E-stop arrives just before the interrupt-protected timer reservation. */
    estop_on_disable = 1U;
    guarded_line(start);
    assert(g_estopLatched && g_estopPending);
    assert(!g_virtualDiagnosticSession && !g_virtualDiagnosticRunning);
    assert(g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_NONE);
    assert((timer6.CR1 & TIM_CR1_CEN) == 0U);
    g_estopLatched = g_estopPending = 0U;
    g_practicalAdaptiveFourier.config.shadow_mode = 0U;
    guarded_line(live);
    assert(!g_virtualDiagnosticSession);
    g_practicalAdaptiveFourier.config.shadow_mode = 1U;
    g_practicalAdaptiveFourier.config.stroke_mm = 15.001f;
    guarded_line(live);
    assert(!g_virtualDiagnosticSession);
    g_practicalAdaptiveFourier.config.stroke_mm = 7.5f;
    g_virtualDiagnosticConfig.min_step_period_us = 350U;
    guarded_line(live);
    assert(g_virtualDiagnosticSession &&
           fabs(g_virtualLiveTrajectory.limits.max_velocity_mm_s - 25000.0 / 350.0) < 0.001);
    guarded_line(exit);
    g_virtualDiagnosticConfig.min_step_period_us = 200U;
    g_virtualDiagnosticConfig.high_us = 0U;
    uart_output[0] = '\0';
    guarded_line(live);
    assert(!g_virtualDiagnosticSession && (timer6.CR1 & TIM_CR1_CEN) == 0U);
    assert(strstr(uart_output, "invalid timing configuration"));
    g_virtualDiagnosticConfig.high_us = 5U;
    guarded_line(start);
    assert(g_virtualDiagnosticRunning);
    timer6.CR1 = 0U;
    g_estopLatched = 1U;
    VirtualStepDiagnosticSchedule();
    assert((timer6.CR1 & TIM_CR1_CEN) == 0U);
    g_estopLatched = 0U;
    VirtualStepDiagnosticSchedule();
    assert((timer6.CR1 & TIM_CR1_CEN) != 0U);
    g_virtualDiagnosticState.fault = AF_VIRTUAL_ESTOP;
    g_virtualDiagnosticEnd = 3U;
    VirtualStepDiagnosticStop();
    guarded_line(exit);
    assert(!g_virtualDiagnosticSession && !g_virtualDiagnosticRunning);
    guarded_line(start);
    assert(g_virtualDiagnosticSession && g_virtualDiagnosticRunning);
    assert(g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_VIRTUAL_DIAGNOSTIC);
    guarded_line(forbidden);
    assert(normal_dispatch == 0U);
    while (g_virtualDiagnosticRunning)
        advance_timer(50U);
    assert(g_virtualDiagnosticEnd == 1U && g_virtualDiagnosticState.fault == AF_VIRTUAL_OK);
    assert(g_virtualDiagnosticTicks >= 20000U && g_virtualDiagnosticEdgeCount > 5000U);
    assert(g_virtualDiagnosticReversalSeen && g_virtualDiagnosticEdgesRecorded == 12U);
    assert(g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_NONE && legacy_timer_calls == 0U);
    guarded_line(forbidden);
    assert(normal_dispatch == 0U);
    g_uartRxHead = 7U;
    guarded_line(exit);
    assert(!g_virtualDiagnosticSession && g_uartRxTail == 7U && g_uartDiscardLine);

    guarded_line(start);
    assert(g_virtualDiagnosticRunning);
    advance_timer(50U);
    g_uartRxOverflowCount++;
    advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U);
    assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_INVALID_INPUT);
    guarded_line(exit);

    guarded_line(start);
    assert(g_virtualDiagnosticRunning);
    advance_timer(151U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U);
    assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_TICK_LATE);
    guarded_line(exit);

    guarded_line(start);
    guarded_line(stop);
    while (g_virtualDiagnosticRunning)
        advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 2U);
    assert(g_virtualDiagnosticSession && legacy_timer_calls == 0U);
    guarded_line(exit);

    g_virtualDiagnosticConfig.high_us = 1000U;
    g_virtualDiagnosticConfig.min_step_period_us = 1005U;
    guarded_line(start);
    while (!g_virtualDiagnosticState.high)
        advance_timer(50U);
    g_uartRxOverflowCount++;
    advance_timer(50U);
    assert(g_virtualDiagnosticRunning && g_virtualDiagnosticState.fault == AF_VIRTUAL_INVALID_INPUT);
    while (g_virtualDiagnosticRunning)
        advance_timer(50U);
    assert(!g_virtualDiagnosticState.high && g_virtualDiagnosticEnd == 3U);
    guarded_line(exit);

    g_virtualDiagnosticConfig.high_us = 5U;
    g_virtualDiagnosticConfig.min_step_period_us = 200U;
    guarded_line(live);
    assert(g_virtualDiagnosticSession && g_virtualDiagnosticLive && !g_virtualDiagnosticRunning);
    uart_output[0] = '\0';
    guarded_line(zero);
    assert(strstr(uart_output, "exit virtual session"));
    assert(fabs(g_virtualLiveTrajectory.limits.max_velocity_mm_s - 80.0) < 0.001);
    {
        uint32_t before = af_command_dispatch;
        guarded_line(shadow_off);
        assert(af_command_dispatch == before && g_practicalAdaptiveFourier.config.shadow_mode);
    }
    guarded_line(forbidden);
    assert(normal_dispatch == 0U);
    guarded_line(afstart);
    guarded_line(arm);
    for (uint32_t i = 0U; i < 50U; i++)
    {
        uint32_t scheduled = timer2.CNT;
        g_practicalAdaptiveFourier.raw_fourier_m = 0.004f * sinf((float)i * 0.08f);
        VirtualLivePublish(scheduled, scheduled, i);
        assert(g_virtualDiagnosticRunning);
        for (uint32_t j = 0U; j < 100U; j++)
            advance_timer(50U);
        assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_OK);
        assert(fabsf(g_virtualLiveVelocityMmS) <= 80.001f);
    }
    for (uint32_t i = 50U; i < 190U; i++)
    {
        uint32_t scheduled = timer2.CNT;
        g_practicalAdaptiveFourier.raw_fourier_m = i < 120U ? 0.0075f : -0.0075f;
        VirtualLivePublish(scheduled, scheduled, i);
        for (uint32_t j = 0U; j < 100U; j++)
            advance_timer(50U);
        assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_OK);
    }
    assert(g_virtualLivePeakPlannedVelocity > 79.9f &&
           g_virtualLivePeakPlannedVelocity <= 80.001f);
    assert(g_virtualDiagnosticEdgeCount > 0U);
    guarded_line(afstop);
    for (uint32_t i = 0U; i < 2000U && g_virtualDiagnosticRunning; i++)
        advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 2U);
    assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_OK && legacy_timer_calls == 0U);
    guarded_line(afstart);
    guarded_line(arm);
    assert(g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_NORMAL_TERMINATION);
    guarded_line(exit);

    /* A live sensor/PLL fault requests controlled virtual braking and latches. */
    guarded_line(live);
    guarded_line(afstart);
    guarded_line(arm);
    for (uint32_t i = 0U; i < 8U; i++)
    {
        uint32_t scheduled = timer2.CNT;
        g_practicalAdaptiveFourier.raw_fourier_m = 0.004f;
        VirtualLivePublish(scheduled, scheduled, i);
        for (uint32_t j = 0U; j < 100U; j++)
            advance_timer(50U);
    }
    g_practicalAdaptiveFourier.lifecycle = PRACTICAL_AF_FAULTED;
    fake_af = 0U;
    VirtualLiveService();
    assert(g_virtualLiveBrakeReason == 2U);
    assert(g_virtualFaultSnapshot.valid && g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_SHADOW);
    for (uint32_t i = 0U; i < 2000U && g_virtualDiagnosticRunning; i++)
        advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U);
    guarded_line(exit);

    /* UART errors are detected in the timer path and propagated to shadow. */
    guarded_line(live);
    guarded_line(afstart);
    guarded_line(arm);
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    g_uartErrors++;
    advance_timer(50U);
    VirtualLiveService();
    assert(g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_FAULTED);
    assert(g_virtualFaultSnapshot.valid && g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_UART);
    for (uint32_t i = 0U; i < 2000U && g_virtualDiagnosticRunning; i++)
        advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U);
    guarded_line(exit);

    /* A late timer is not repaired with a catch-up burst. */
    guarded_line(live);
    guarded_line(afstart);
    guarded_line(arm);
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    advance_timer(151U);
    assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_TICK_LATE);
    assert(g_virtualFaultSnapshot.valid && g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_TICK);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U);
    VirtualLiveService();
    guarded_line(exit);

    guarded_line(live);
    guarded_line(afstart);
    guarded_line(arm);
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    for (uint32_t i = 0U; i < 210U && g_virtualDiagnosticRunning; i++)
        advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U);
    assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_STALE);
    assert(g_virtualFaultSnapshot.valid &&
           g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_PLAN_MISSING);
    VirtualLiveService();
    assert(g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_FAULTED);
    uart_output[0] = '\0';
    guarded_line(fault_report);
    assert(strstr(uart_output, "virtual_fault source=") &&
           strstr(uart_output, "virtual_fault_state desired="));
    guarded_line(exit);

    guarded_line(live);
    guarded_line(afstart);
    guarded_line(arm);
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    advance_timer(50U);
    g_virtualDiagnosticState.position_steps = 4;
    advance_timer(50U);
    assert(!g_virtualDiagnosticRunning &&
           g_virtualDiagnosticState.fault == AF_VIRTUAL_POSITION_ERROR);
    assert(g_virtualFaultSnapshot.valid &&
           g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_SCHEDULER &&
           g_virtualFaultSnapshot.desiredSteps == 0 &&
           g_virtualFaultSnapshot.positionSteps == 4);
    VirtualLiveService();
    assert(g_practicalAdaptiveFourier.fault_status == ADAPTIVE_PLL_INPUT_REJECTED);
    VirtualDiagnosticCaptureFault(VIRTUAL_SOURCE_UART, 0U, timer2.CNT, 0U,
                                  timer2.CNT, 0U, 0, 0.0f, 0.0f, 0.0f, 0.0f);
    assert(g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_SCHEDULER);
    uart_output[0] = '\0';
    guarded_line(fault_report);
    assert(strstr(uart_output, "source=step_scheduler code=4") &&
           strstr(uart_output, "desired=0 commanded=4"));
    guarded_line(exit);

    /* First-fault data is reset at entry, and publication failures are distinct. */
    guarded_line(live);
    assert(!g_virtualFaultSnapshot.valid);
    guarded_line(afstart);
    guarded_line(arm);
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    VirtualLivePublish(timer2.CNT + 5000U, timer2.CNT, 2U);
    assert(g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_PUBLISH_SEQUENCE &&
           g_virtualFaultSnapshot.detail == 2U && g_virtualFaultSnapshot.planIndex == 0U);
    VirtualLiveService();
    for (uint32_t i = 0U; i < 2000U && g_virtualDiagnosticRunning; i++)
        advance_timer(50U);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U);
    guarded_line(exit);

    guarded_line(live);
    assert(!g_virtualFaultSnapshot.valid);
    guarded_line(afstart);
    guarded_line(arm);
    g_practicalAdaptiveFourier.raw_fourier_m = NAN;
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    assert(g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_PUBLISH_PLAN &&
           g_virtualFaultSnapshot.planIndex == UINT32_MAX);
    VirtualLiveService();
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U &&
           g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_FAULTED);
    guarded_line(exit);

    guarded_line(live);
    assert(!g_virtualFaultSnapshot.valid);
    guarded_line(afstart);
    guarded_line(arm);
    g_practicalAdaptiveFourier.raw_fourier_m = 0.0f;
    VirtualLivePublish(timer2.CNT - 5000U, timer2.CNT, 0U);
    assert(g_virtualFaultSnapshot.source == VIRTUAL_SOURCE_PUBLISH_LATE &&
           g_virtualFaultSnapshot.planIndex == UINT32_MAX);
    VirtualLiveService();
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U &&
           g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_FAULTED);
    guarded_line(exit);

    guarded_line(live);
    guarded_line(afstart);
    guarded_line(afstop);
    guarded_line(afstart);
    guarded_line(arm);
    assert(g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_NORMAL_TERMINATION);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 2U);
    guarded_line(exit);
    assert(legacy_timer_calls == 0U);

    /* Exercise the real UART poller while no live plan or timer is running. */
    g_uartDiscardLine = g_lastRxWasCr = 0U;
    for (uint32_t repeat = 0U; repeat < 3U; repeat++)
    {
        uint32_t pending_before = clear_pending_calls;
        uart_output[0] = '\0';
        timer6.SR = TIM_SR_UIF;
        receive_line("af vlive\r\n");
        assert(strstr(uart_output, "virtual live initializing\r\n"));
        assert(strstr(uart_output, "virtual live prepared:"));
        assert(strstr(uart_output, "> "));
        assert(timer6.SR == 0U && clear_pending_calls > pending_before);
        assert(g_virtualDiagnosticSession && !g_virtualDiagnosticRunning);
        assert((timer6.CR1 & TIM_CR1_CEN) == 0U);
        advance_timer(50U);
        assert(g_virtualDiagnosticSession && !g_virtualDiagnosticRunning);
        assert(g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_VIRTUAL_DIAGNOSTIC);
        assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_OK && g_virtualDiagnosticTicks == 0U);
        uart_output[0] = '\0';
        receive_line("af status\r\n");
        assert(strstr(uart_output, "af status") && strstr(uart_output, "af_status mocked"));
        assert(strstr(uart_output, "> "));
        receive_line("af vexit\r\n");
        assert(!g_virtualDiagnosticSession);
        receive_line("\r\n");
    }
    receive_line("af vlive\r\n");
    uart_output[0] = '\0';
    receive_line("af start\r\n");
    assert(fake_af && strstr(uart_output, "af start") && strstr(uart_output, "> "));
    uart_output[0] = '\0';
    receive_line("af arm\r\n");
    assert(g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_ARMED_SHADOW &&
           strstr(uart_output, "af arm"));
    /* E-stop arrives during planning, before publication can start TIM6.
     * Mock latch only, so the assertion tests the final guard independently
     * of the E-stop callback's separate cancellation logic. */
    estop_on_disable = 1U;
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    assert(g_estopLatched && g_estopPending);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    assert(!g_virtualDiagnosticRunning && !(timer6.CR1 & TIM_CR1_CEN));
    /* Model cleanup/explicit restart for subsequent independent tests. */
    g_estopLatched = g_estopPending = 0U;
    practical_af_stop(&g_practicalAdaptiveFourier);
    VirtualStepDiagnosticStop();
    receive_line("af vexit\r\n");
    receive_line("\r\n");
    receive_line("af vlive\r\n");
    receive_line("af start\r\n");
    receive_line("af arm\r\n");
    VirtualLivePublish(timer2.CNT, timer2.CNT, 0U);
    for (uint32_t i = 0U; i < 100U; i++)
        advance_timer(50U);
    receive_line("af stop\r\n");
    for (uint32_t i = 0U; i < 2000U && g_virtualDiagnosticRunning; i++)
        advance_timer(50U);
    assert(!g_virtualDiagnosticRunning);
    receive_line("af vexit\r\n");
    assert(!g_virtualDiagnosticSession && legacy_timer_calls == 0U);
    for (uint32_t i = 0U; i < 8U; i++)
    {
        float phase = (float)i * 0.7853981634f;
        const uint32_t ticks[] = {50U, 52U, 55U, 59U};
        for (uint32_t j = 0U; j < sizeof(ticks) / sizeof(ticks[0]); j++)
        {
            assert(waveform_trial(5.854f, phase, ticks[j]) == AF_VIRTUAL_OK);
            assert(waveform_trial(7.288f, phase, ticks[j]) == AF_VIRTUAL_OK);
        }
    }
    assert(waveform_max_irqs <= 40000U && waveform_max_short_streak <= 2U);
    printf("waveform cases=64 max_irqs_per_second=%lu max_short_streak=%lu\n",
           (unsigned long)waveform_max_irqs, (unsigned long)waveform_max_short_streak);
    assert(gpio_edge_count == 0U);
    commissioning_ready = 1U;
    simulate_gpio_delay = 1U;
    physical_waveform_trial(0.0f, 2U);
    physical_waveform_trial(1.570796327f, 2U);
    physical_waveform_trial(0.0f, 17U);
    guarded_line(physical_timing);
    assert(g_virtualDiagnosticConfig.min_step_period_us == 220U);
    physical_waveform_trial(0.0f, 2U);
    guarded_line(default_timing);
    for (uint32_t fault = 0U; fault < 10U; fault++)
        physical_fault_trial(fault);
    physical_emergency_high_test();
    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_PARAMETRIC;
    guarded_line(physical_mode);
    guarded_line(authorize);
    assert(!g_afPhysicalRequested && !g_afPhysicalAuthorized &&
           g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_PARAMETRIC);
    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_NONE;
    g_homed = 1U;
    g_travelSteps = 1000U;
    g_stepsPerMm = 40.0f;
    g_positionSteps = 0;
    guarded_line(physical_mode);
    estop_on_disable = 1U;
    guarded_line(authorize);
    assert(g_estopLatched && g_estopPending);
    assert(!g_afPhysicalAuthorized && !g_afPhysicalRequested);
    assert(!g_virtualDiagnosticSession);
    g_estopLatched = g_estopPending = 0U;
    guarded_line(physical_mode);
    guarded_line(authorize);
    assert(g_afPhysicalAuthorized);
    /* Invalid geometry must reject a fresh request and clear stale authorization. */
    g_travelSteps = 700U;
    guarded_line(authorize);
    assert(!g_afPhysicalAuthorized && !g_virtualDiagnosticSession);
    g_travelSteps = 1000U;
    g_practicalAdaptiveFourier.config.stroke_mm = NAN;
    guarded_line(authorize);
    assert(!g_afPhysicalAuthorized);
    g_practicalAdaptiveFourier.config.stroke_mm = 7.5f;
    g_positionSteps = 301;
    guarded_line(authorize);
    assert(!g_afPhysicalAuthorized);
    g_positionSteps = 0;
    g_stepsPerMm = 39.0f;
    guarded_line(authorize);
    assert(!g_afPhysicalAuthorized);
    g_stepsPerMm = 40.0f;
    guarded_line(authorize);
    assert(g_afPhysicalAuthorized);
    g_travelSteps = 700U;
    PhysicalAuthorizationService();
    assert(!g_afPhysicalAuthorized && !g_afPhysicalRequested);
    g_travelSteps = 1000U;
    guarded_line(physical_mode);
    guarded_line(authorize);
    assert(g_afPhysicalAuthorized);
    g_pendulumAngleSafetyAvailable = 0U;
    PhysicalAuthorizationService();
    assert(!g_afPhysicalAuthorized && !g_afPhysicalRequested);
    g_pendulumAngleSafetyAvailable = 1U;
    guarded_line(physical_mode);
    guarded_line(authorize);
    guarded_line(afstart);
    assert(g_afPhysicalAuthorized && !g_virtualDiagnosticRunning);
    lower_limit = 1U;
    VirtualLiveService();
    assert(!g_afPhysicalAuthorized && !fake_af &&
           g_closedLoopFault == 2U && g_closedLoopFaultPending &&
           g_virtualFaultSnapshot.detail == 2U);
    assert(!g_homed);
    physical_exit();
    lower_limit = g_closedLoopFault = g_closedLoopFaultPending = 0U;
    normal_termination_plan_cleanup();
    /* Exercise the actual production/commissioning gate in both builds. */
    commissioning_ready = 2U;
    g_practicalAdaptiveFourier.config.shadow_mode = 1U;
    g_practicalAdaptiveFourier.config.stroke_mm = 0.5f;
    g_practicalAdaptiveFourier.config.duration_ms = 15000U;
    guarded_line(default_timing);
#if defined(AF_LOW_STROKE_COMMISSIONING) && AF_LOW_STROKE_COMMISSIONING == 1U
    assert(ProductionPhysicalCommissioningReady());
    g_practicalAdaptiveFourier.config.stroke_mm = 0.525f;
    assert(ProductionPhysicalCommissioningReady());
    g_practicalAdaptiveFourier.config.stroke_mm = 15.0f;
    assert(ProductionPhysicalCommissioningReady());
    g_practicalAdaptiveFourier.config.stroke_mm = 15.001f;
    assert(!ProductionPhysicalCommissioningReady());
    g_practicalAdaptiveFourier.config.stroke_mm = 0.0f;
    assert(!ProductionPhysicalCommissioningReady());
    g_practicalAdaptiveFourier.config.stroke_mm = NAN;
    assert(!ProductionPhysicalCommissioningReady());
    g_practicalAdaptiveFourier.config.stroke_mm = 0.5f;
    g_practicalAdaptiveFourier.config.duration_ms = 30000U;
    assert(!ProductionPhysicalCommissioningReady());
    g_practicalAdaptiveFourier.config.duration_ms = 15000U;
    g_virtualDiagnosticConfig.high_us = 4U;
    assert(!ProductionPhysicalCommissioningReady());
    g_virtualDiagnosticConfig.high_us = 5U;
    g_virtualDiagnosticConfig.low_us = 4U;
    assert(!ProductionPhysicalCommissioningReady());
    g_virtualDiagnosticConfig.low_us = 5U;
    g_virtualDiagnosticConfig.dir_setup_us = 9U;
    assert(!ProductionPhysicalCommissioningReady());
    g_virtualDiagnosticConfig.dir_setup_us = 10U;
    g_virtualDiagnosticConfig.dir_hold_us = 4U;
    assert(!ProductionPhysicalCommissioningReady());
    g_virtualDiagnosticConfig.dir_hold_us = 5U;
    g_virtualDiagnosticConfig.min_step_period_us = 199U;
    assert(!ProductionPhysicalCommissioningReady());
    g_virtualDiagnosticConfig.min_step_period_us = 200U;
    g_practicalAdaptiveFourier.config.shadow_mode = 0U;
    assert(!ProductionPhysicalCommissioningReady());
    g_practicalAdaptiveFourier.config.shadow_mode = 1U;
    g_homed = 1U;
    g_travelSteps = 1000U;
    g_positionSteps = 1;
    guarded_line(physical_mode);
    guarded_line(authorize);
    assert(!g_afPhysicalAuthorized);
    g_positionSteps = 0;
    physical_waveform_trial(0.0f, 2U);
    assert(labs((long)g_positionSteps) <= 20L);
    g_practicalAdaptiveFourier.config.stroke_mm = 15.0f;
    g_homed = 1U;
    g_positionSteps = 0;
    g_travelSteps = 1359U;
    assert(!PhysicalGeometryReady());
    guarded_line(physical_mode);
    guarded_line(authorize);
    assert(!g_afPhysicalAuthorized);
    g_travelSteps = 1360U;
    assert(PhysicalGeometryReady());
    guarded_line(authorize);
    assert(g_afPhysicalAuthorized);
    guarded_line(afstart);
    assert(g_virtualDiagnosticSession && g_afPhysicalOutput && fake_af);
    assert(g_virtualLiveTrajectory.limits.min_position_mm == -15.0 &&
           g_virtualLiveTrajectory.limits.max_position_mm == 15.0);
    VirtualStepDiagnosticStop();
    practical_af_stop(&g_practicalAdaptiveFourier);
    physical_exit();
#else
    assert(!ProductionPhysicalCommissioningReady());
#endif
    printf("physical mock waveform cases incl. profile checks gpio_edges=%lu\n", (unsigned long)gpio_edge_count);
    return 0;
}
