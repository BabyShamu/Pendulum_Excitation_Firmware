#include <math.h>
#include <stdint.h>
#include <stdlib.h>

#define DIR_UP 0U
#define DIR_DOWN 1U
#define STEP_PORT 0
#define STEP_PIN 0
#define DIR_PORT 0
#define DIR_PIN 1
#define TIM6_TRAJECTORY_OWNER_NONE 0U
#define TIM6_TRAJECTORY_OWNER_SINE 1U
#define TIM6_TRAJECTORY_OWNER_PARAMETRIC 2U
#define TIM6_TRAJECTORY_OWNER_RETURN_ZERO 3U
#define CLOSED_LOOP_PHASE_IDLE 0U
#define CLOSED_LOOP_PHASE_DIR_SETUP 1U
#define CLOSED_LOOP_PHASE_STEP_HIGH 2U
#define CLOSED_LOOP_PHASE_INTERSTEP 3U
#define CLOSED_LOOP_STEP_PULSE_US 5U
#define CLOSED_LOOP_DIR_SETUP_US 10U
#define PARAMETRIC_V2_START_HZ 150.0f

static uint8_t g_tim6TrajectoryOwner, g_parametricRunning, g_parametricV2Enabled;
static uint8_t g_closedLoopFault, g_pendulumAngleSafetyAvailable, g_closedLoopActuatorPhase;
static uint8_t g_dir, upper_limit, lower_limit, sensor_waiting_pending;
static int32_t g_parametricV2TargetSteps, g_positionSteps;
static float g_parametricV2SpeedHz, g_parametricV2MaxHz, g_parametricV2AccelHzS;
static uint32_t scheduled_us, g_closedLoopKickCount;

static uint8_t SensorWaitingHasPendingTarget(void) { return sensor_waiting_pending; }
static uint8_t UpperLimitPressed(void) { return upper_limit; }
static uint8_t LowerLimitPressed(void) { return lower_limit; }
static uint8_t ActiveState(uint8_t on) { return on; }
static void HAL_GPIO_WritePin(int port, int pin, int state)
{ (void)port; (void)pin; (void)state; }
static uint8_t EstopTryStepHigh(void)
{ HAL_GPIO_WritePin(STEP_PORT, STEP_PIN, ActiveState(1U)); return 1U; }
static void ClosedLoopTimerScheduleUs(uint32_t value) { scheduled_us = value; }
static void ClosedLoopActuatorStop(void)
{ g_closedLoopActuatorPhase = CLOSED_LOOP_PHASE_IDLE; scheduled_us = 0; }
static void ClosedLoopActuatorFault(uint8_t fault)
{ g_closedLoopFault = fault; ClosedLoopActuatorStop(); }
static uint8_t ClosedLoopActuatorIsActive(void)
{ return g_tim6TrajectoryOwner != TIM6_TRAJECTORY_OWNER_NONE; }
static uint32_t __get_PRIMASK(void) { return 0; }
static void __disable_irq(void) {}
static void __enable_irq(void) {}

#include "trajectory_under_test.inc"

void audit_reset(float max_hz, float accel)
{
    g_tim6TrajectoryOwner = TIM6_TRAJECTORY_OWNER_PARAMETRIC;
    g_parametricRunning = g_parametricV2Enabled = g_pendulumAngleSafetyAvailable = 1;
    g_closedLoopFault = g_closedLoopActuatorPhase = g_dir = upper_limit = lower_limit = 0;
    sensor_waiting_pending = 0;
    g_parametricV2TargetSteps = g_positionSteps = 0;
    g_parametricV2SpeedHz = 0;
    g_parametricV2MaxHz = max_hz;
    g_parametricV2AccelHzS = accel;
    scheduled_us = g_closedLoopKickCount = 0;
}

void audit_target(int32_t target)
{
    g_parametricV2TargetSteps = target;
    ClosedLoopActuatorKick();
}

void audit_event(void)
{
    scheduled_us = 0;
    ParametricV2OnTimer();
}

void audit_upper_limit(uint8_t pressed) { upper_limit = pressed; }
void audit_sensor_available(uint8_t available) { g_pendulumAngleSafetyAvailable = available; }
void audit_sensor_waiting_pending(uint8_t pending) { sensor_waiting_pending = pending; }
uint32_t audit_delay(void) { return scheduled_us; }
uint8_t audit_fault(void) { return g_closedLoopFault; }
int32_t audit_position(void) { return g_positionSteps; }
float audit_speed(void) { return g_parametricV2SpeedHz; }
uint8_t audit_direction(void) { return g_dir; }
