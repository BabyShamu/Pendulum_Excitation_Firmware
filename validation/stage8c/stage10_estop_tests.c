#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct { uint32_t CR1, SR; } FakeTimer;
static FakeTimer timer6, timer7;
#define TIM6 (&timer6)
#define TIM7 (&timer7)
typedef struct { uint32_t CNT; } FakeTimer2;
static FakeTimer2 timer2;
#define TIM2 (&timer2)
#define TIM_CR1_CEN 1U
#define TIM_SR_UIF 1U
#define TIM6_DAC_IRQn 1U
#define TIM7_DAC_IRQn 2U
#define TIM6_TRAJECTORY_OWNER_NONE 0U
#define TIM6_TRAJECTORY_OWNER_SINE 1U
#define TIM6_TRAJECTORY_OWNER_PARAMETRIC 2U
#define TIM6_TRAJECTORY_OWNER_RETURN_ZERO 3U
#define TIM6_TRAJECTORY_OWNER_VIRTUAL_DIAGNOSTIC 4U
#define TIM6_TRAJECTORY_OWNER_AF_PHYSICAL 5U
#define CLOSED_LOOP_PHASE_IDLE 0U
#define MANUAL_STOP_REASON_NONE 0U
#define RETURN_TO_ZERO_IDLE 0U
#define AF_VIRTUAL_INVALID_INPUT 1U
#define AF_VIRTUAL_ESTOP 6U
#define ADAPTIVE_PLL_INPUT_REJECTED 4U
#define ESTOP_PORT 1U
#define ESTOP_PIN 6U
#define STEP_PORT 2U
#define STEP_PIN 4U
#define GPIO_PIN_RESET 0U
#define STEP_STOP_REASON_NONE 0U
#define STEP_STOP_REASON_UPPER_LIMIT 1U
#define STEP_STOP_REASON_LOWER_LIMIT 2U
#define STEP_STOP_REASON_ANGLE_SENSOR 3U
#define STEP_STOP_REASON_PENDULUM_ANGLE 4U
#define STEP_STOP_REASON_INVALID_RATE 5U
#define STEP_STOP_REASON_ESTOP 6U
#define PENDULUM_ANGLE_LIMIT_DEG 90.0f

static volatile uint8_t g_estopLatched = 1U, g_estopPending = 1U, g_homed;
static volatile uint32_t g_estopGeneration;
static uint32_t g_travelSteps;
static volatile uint8_t g_virtualDiagnosticSession, g_virtualDiagnosticLive;
static volatile uint8_t g_virtualDiagnosticRunning, g_virtualDiagnosticEnd;
static volatile uint8_t g_virtualLiveBrakeReason, g_virtualLivePlanValid[2];
static volatile uint32_t g_virtualDiagnosticLastTickUs;
static uint32_t g_virtualLiveLastIndex;
static uint8_t g_virtualLiveHaveIndex;
static volatile float g_virtualLivePositionMm, g_virtualLiveVelocityMmS;
static volatile float g_virtualLiveAccelerationMmS2;
static volatile uint8_t g_afPhysicalAuthorized, g_afPhysicalRequested, g_afPhysicalOutput;
static uint8_t g_tim6TrajectoryOwner, g_closedLoopActuatorPhase;
static uint32_t g_tim6IrqCount, tim6_callbacks, tim7_callbacks;
static uint8_t g_manualStepPulseHigh, g_manualMotionDirection, g_manualMotionStopPending;
static uint8_t g_homingActive, g_run, g_sineRunning, g_parametricRunning;
static uint8_t g_parametricV2Enabled, g_v2TestRunning, g_parametricTestRunning;
static uint8_t g_parametricClosedLoopRunning, g_parametricClosedLoopExperimentMode;
static uint8_t g_phaseTrackedSineRunning, g_arv2Running, g_returnToZeroState;
static int32_t g_parametricV2TargetSteps, g_parametricClosedLoopTargetSteps, g_positionSteps;
static float g_parametricV2SpeedHz;
static struct { uint32_t fault, last_rise_us, last_fall_us; int32_t position_steps; uint8_t high; }
    g_virtualDiagnosticState;
typedef enum
{
    VIRTUAL_SOURCE_NONE = 0,
    VIRTUAL_SOURCE_PLAN_MISSING = 3,
    VIRTUAL_SOURCE_ESTOP = 14
} VirtualFaultSource;
static uint32_t captured_fault_source;
static uint32_t g_practicalAdaptiveFourier;
static uint8_t input_open, exti_pending, step_high, fake_af, inject_on_report;
static uint8_t g_stepStopReason, g_closedLoopFault, g_latestAngleSampleValid;
static float g_latestAngleRelativeDeg;
static uint8_t trip_on_delay;
static uint32_t physical_stops, virtual_stops, af_faults;
static char output[2048];

#define __HAL_GPIO_EXTI_GET_IT(pin) ((void)(pin), exti_pending)
#define __HAL_GPIO_EXTI_CLEAR_IT(pin) do { (void)(pin); exti_pending = 0U; } while (0)
static uint32_t __get_PRIMASK(void) { return 0U; }
static void __disable_irq(void) {}
static void __enable_irq(void) {}
static uint8_t ActiveState(uint8_t on) { return on; }
static uint8_t HAL_GPIO_ReadPin(uint32_t port, uint32_t pin)
{
    if (port == ESTOP_PORT && pin == ESTOP_PIN)
        return input_open;
    assert(port == STEP_PORT && pin == STEP_PIN);
    return step_high;
}
static void HAL_GPIO_WritePin(uint32_t port, uint32_t pin, uint8_t value)
{ assert(port == STEP_PORT && pin == STEP_PIN); step_high = value; }
static void HAL_NVIC_ClearPendingIRQ(uint32_t irq)
{ (void)irq; timer6.SR = timer7.SR = 0U; }
static void ParametricV2OnTimer(void) { tim6_callbacks++; }
static void VirtualStepDiagnosticOnTimer(void) { tim6_callbacks++; }
static void ClosedLoopActuatorOnTimer(void) { tim6_callbacks++; }
static void ManualStepTimerOnTimer(void) { tim7_callbacks++; }
static void VirtualDiagnosticCaptureFault(VirtualFaultSource source, uint32_t detail,
                                          uint32_t now, uint32_t interval, uint32_t commandUs,
                                          uint32_t planIndex, int32_t desired,
                                          float position, float velocity, float acceleration,
                                          float target)
{
    (void)detail; (void)now; (void)interval; (void)commandUs; (void)planIndex;
    (void)desired; (void)position; (void)velocity; (void)acceleration; (void)target;
    if (captured_fault_source == VIRTUAL_SOURCE_NONE)
        captured_fault_source = (uint32_t)source;
}
void EXTI9_5_IRQHandler(void);
static void UartPrint(const char *text)
{
    assert(strlen(output) + strlen(text) < sizeof(output));
    strcat(output, text);
    if (inject_on_report != 0U && strstr(text, "estop latched:") != NULL)
    {
        inject_on_report = 0U;
        input_open = exti_pending = 1U;
        EXTI9_5_IRQHandler();
        input_open = 0U;
    }
}
static uint8_t PracticalAfIsActive(void) { return fake_af; }
static void practical_af_fault(uint32_t *state, uint32_t reason)
{ (void)state; assert(reason == ADAPTIVE_PLL_INPUT_REJECTED); af_faults++; fake_af = 0U; }
static void PhysicalEmergencyStop(uint32_t detail)
{ assert(detail == 256U); physical_stops++; g_tim6TrajectoryOwner = 0U; }
static void VirtualStepDiagnosticStop(void)
{ virtual_stops++; g_tim6TrajectoryOwner = 0U; }
static uint8_t PendulumAngleSafetyPoll(uint8_t motion)
{ (void)motion; return 1U; }
static uint8_t UpperLimitPressed(void) { return 0U; }
static uint8_t LowerLimitPressed(void) { return 0U; }

#include "stage101_estop.inc"
#include "stage101_estop_irq.inc"

static void DelayUs(uint32_t us)
{
    (void)us;
    if (trip_on_delay != 0U)
    {
        trip_on_delay = 0U;
        input_open = exti_pending = 1U;
        EXTI9_5_IRQHandler();
    }
}

#include "stage101_estop_step.inc"
#include "stage101_estop_home.inc"

static void command(char *line)
{
#include "stage101_estop_commands.inc"
}

int main(void)
{
    char status[] = "estop status", ack[] = "estop ack", start[] = "af start";
    input_open = 1U;
    command(status);
    assert(strstr(output, "input=open latched=1 home=0"));
    output[0] = '\0';
    command(ack);
    assert(strstr(output, "ack rejected: input open"));
    assert(g_estopLatched && !EstopTryStepHigh() && !step_high);

    input_open = 0U;
    output[0] = '\0';
    command(ack);
    assert(strstr(output, "acknowledged: home required") && !g_estopLatched);
    assert(EstopTryStepHigh() && step_high);

    g_virtualLivePlanValid[0] = 1U;
    output[0] = '\0';
    command(status);
    assert(strstr(output, "pending_plans=1"));
    g_virtualLivePlanValid[1] = 1U;
    output[0] = '\0';
    command(status);
    assert(strstr(output, "pending_plans=2"));

    input_open = exti_pending = 1U;
    EXTI9_5_IRQHandler();
    input_open = 0U;
    inject_on_report = 1U;
    output[0] = '\0';
    command(ack);
    assert(g_estopLatched && strstr(output, "ack rejected: input open or event pending"));
    command(ack);
    assert(!g_estopLatched);

    g_homingActive = 1U;
    g_positionSteps = 25;
    exti_pending = 1U;
    assert(!CompleteHome(100U) && !g_homed && !g_homingActive);
    assert(g_positionSteps == 25 && g_travelSteps == 0U);
    EXTI9_5_IRQHandler();
    command(ack);
    assert(!g_estopLatched);
    g_homingActive = 1U;
    assert(CompleteHome(100U) && g_homed && !g_homingActive);
    assert(g_positionSteps == 0 && g_travelSteps == 100U);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);

    g_homed = g_afPhysicalAuthorized = g_afPhysicalRequested = 1U;
    g_virtualLivePlanValid[0] = g_virtualLivePlanValid[1] = 1U;
    g_run = g_sineRunning = g_parametricRunning = g_homingActive = 1U;
    g_manualMotionDirection = g_manualStepPulseHigh = 1U;
    g_parametricClosedLoopRunning = g_phaseTrackedSineRunning = g_arv2Running = 1U;
    g_returnToZeroState = 1U;
    g_positionSteps = 42;
    g_parametricV2TargetSteps = g_parametricClosedLoopTargetSteps = 100;
    timer6.CR1 = timer7.CR1 = TIM_CR1_CEN;
    g_tim6TrajectoryOwner = 1U;
    timer6.SR = timer7.SR = 1U;
    input_open = exti_pending = 1U;
    EXTI9_5_IRQHandler();
    assert(g_estopLatched && g_estopPending && !g_homed && !step_high);
    assert(!g_afPhysicalAuthorized && !g_afPhysicalRequested);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    assert(!(timer6.CR1 & TIM_CR1_CEN) && !(timer7.CR1 & TIM_CR1_CEN));
    assert(timer6.SR == 0U && timer7.SR == 0U);
    assert(g_tim6TrajectoryOwner == TIM6_TRAJECTORY_OWNER_NONE);
    EstopService();
    assert(!g_run && !g_sineRunning && !g_parametricRunning && !g_homingActive);
    assert(!g_manualMotionDirection && !g_manualStepPulseHigh);
    assert(!g_parametricClosedLoopRunning && !g_phaseTrackedSineRunning && !g_arv2Running);
    assert(!g_tim6TrajectoryOwner && !g_returnToZeroState && g_positionSteps == 42);
    assert(g_parametricV2TargetSteps == 42 && g_parametricClosedLoopTargetSteps == 42);

    input_open = 0U;
    assert(!EstopTryStepHigh() && !step_high);
    output[0] = '\0';
    command(start);
    assert(strstr(output, "af rejected: estop latched"));
    command(ack);
    assert(!g_estopLatched && !g_homed && !g_run);
    exti_pending = 1U;
    assert(!EstopTryStepHigh() && g_estopLatched && g_estopPending);
    EXTI9_5_IRQHandler();
    command(ack);
    assert(!g_estopLatched && !g_homed);

    g_afPhysicalOutput = 1U;
    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_AF_PHYSICAL;
    fake_af = 1U;
    input_open = 1U;
    assert(!EstopTryStepHigh() && g_estopLatched);
    EstopService();
    assert(physical_stops == 1U && af_faults == 1U && !fake_af);
    g_afPhysicalOutput = 0U;
    input_open = 0U;
    command(ack);

    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_VIRTUAL_DIAGNOSTIC;
    g_virtualDiagnosticSession = g_virtualDiagnosticLive = 1U;
    g_virtualDiagnosticRunning = 1U;
    g_virtualLivePlanValid[0] = g_virtualLivePlanValid[1] = 1U;
    fake_af = 1U;
    input_open = exti_pending = 1U;
    EXTI9_5_IRQHandler();
    assert(captured_fault_source == VIRTUAL_SOURCE_ESTOP);
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U);
    assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_ESTOP);
    assert(!g_virtualLivePlanValid[0] && !g_virtualLivePlanValid[1]);
    captured_fault_source = VIRTUAL_SOURCE_PLAN_MISSING;
    EstopTrip();
    assert(captured_fault_source == VIRTUAL_SOURCE_PLAN_MISSING);
    EstopService();
    assert(virtual_stops == 1U && af_faults == 2U && !fake_af);
    assert(g_virtualDiagnosticEnd == 3U && g_virtualDiagnosticState.fault == AF_VIRTUAL_ESTOP);
    output[0] = '\0';
    command(status);
    assert(strstr(output, "estop input=open latched=1 home=0"));
    assert(strstr(output, "step_active=0 tim6_cen=0 tim7_cen=0 owner=0"));
    assert(strstr(output, "af_authorized=0 af_requested=0 pending_plans=0"));
    assert(!StepOne(1000U, 1U, 1U) && g_stepStopReason == STEP_STOP_REASON_ESTOP);
    timer6.CR1 = timer7.CR1 = TIM_CR1_CEN;
    timer6.SR = timer7.SR = TIM_SR_UIF;
    TIM6_DAC_IRQHandler();
    TIM7_DAC_IRQHandler();
    assert(!tim6_callbacks && !tim7_callbacks);
    assert(!(timer6.CR1 & TIM_CR1_CEN) && !(timer7.CR1 & TIM_CR1_CEN));
    input_open = 0U;
    command(ack);
    fake_af = 1U;
    input_open = exti_pending = 1U;
    EXTI9_5_IRQHandler();
    EstopService();
    assert(af_faults == 3U && !fake_af);
    input_open = 0U;
    command(ack);
    g_homed = 1U;
    trip_on_delay = 1U;
    assert(StepOne(1000U, 1U, 1U));
    assert(!step_high && !g_homed && g_estopLatched);
    assert(!StepOne(1000U, 1U, 1U) && g_stepStopReason == STEP_STOP_REASON_ESTOP);

    input_open = 0U;
    command(ack);
    g_virtualDiagnosticSession = 1U;
    g_virtualDiagnosticLive = 0U;
    g_virtualDiagnosticRunning = 1U;
    g_virtualDiagnosticEnd = 0U;
    g_virtualDiagnosticState.fault = 0U;
    captured_fault_source = VIRTUAL_SOURCE_NONE;
    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_VIRTUAL_DIAGNOSTIC;
    timer6.CR1 = TIM_CR1_CEN;
    input_open = exti_pending = 1U;
    EXTI9_5_IRQHandler();
    assert(!g_virtualDiagnosticRunning && g_virtualDiagnosticEnd == 3U);
    assert(g_virtualDiagnosticState.fault == AF_VIRTUAL_ESTOP);
    assert(captured_fault_source == VIRTUAL_SOURCE_ESTOP);
    EstopService();
    assert(!g_tim6TrajectoryOwner && !(timer6.CR1 & TIM_CR1_CEN));
    puts("estop monitor tests passed");
    return 0;
}
