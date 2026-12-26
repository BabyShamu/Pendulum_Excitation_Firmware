#include "practical_adaptive_fourier.h"
#include "diag_scheduler.h"
#include "diag_timebase.h"
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static practical_af_state_t g_practicalAdaptiveFourier;
static diag_scheduler_t g_afScheduler;
static uint8_t g_afTimingReady = 1U, g_angleZeroValid = 1U, g_closedLoopFault, g_afTrace;
static uint8_t g_afDiagnosticPending, g_afConfigPending, g_liveTelemetry, g_recording;
static uint8_t g_afPhysicalOutput, g_afPhysicalAuthorized, g_afPhysicalRequested;
static uint8_t g_afPhysicalBraking;
static uint8_t g_virtualLiveBrakeReason;
static uint8_t PhysicalCommissioningReady(void) { return 0U; }
static uint16_t g_angleZeroRaw, g_afZeroRaw;
static uint32_t g_afAttempts, g_afMaxJitterUs, g_afDeadlineExceedances;
static uint32_t g_afMinIntervalUs, g_afMaxIntervalUs, g_afMaxStartLatenessUs;
static uint32_t g_afTelemetryDrops, g_afTimedSamples;
static uint32_t g_afControllerMaxCycles, g_afUpdateMaxCycles;
static uint32_t g_afClockHz = 160000000U, g_afTimerHz = 160000000U;
static uint32_t g_uartErrors, g_uartRxOverflowCount;
static int32_t g_positionSteps;
static float g_stepsPerMm = 40.0f;
static uint64_t g_afControllerCycles, g_afUpdateCycles, g_afPreviousSampleUs;
static uint32_t clock_ms, clock_fraction_us;
static char response[512], output[2048];
static unsigned format_calls;
#define PI_F 3.14159265358979323846f
#define AF_COMMAND_SLACK_US 250U
static void UartPrint(const char *text)
{
    snprintf(response, sizeof(response), "%s", text);
    if (strlen(output) + strlen(text) < sizeof(output))
        strcat(output, text);
}
static uint32_t HAL_GetTick(void) { return clock_ms; }
static uint64_t PracticalAfNowUs(void) { return (uint64_t)clock_ms * 1000U + clock_fraction_us; }
static uint8_t PivotMotionIsActive(void) { return 0U; }
static uint8_t PracticalAfIsActive(void)
{
    return g_practicalAdaptiveFourier.lifecycle >= PRACTICAL_AF_WAITING_FOR_MOTION &&
           g_practicalAdaptiveFourier.lifecycle <= PRACTICAL_AF_ARMED_SHADOW;
}
static void PrintPracticalAdaptiveFourierConfig(void) {}
static const char *PracticalAdaptiveFourierLifecycleName(practical_af_lifecycle_t state)
{
    return state == PRACTICAL_AF_ARMED_SHADOW ? "armed_shadow" : "other";
}
static int count_format(char *buffer, size_t size, const char *format, ...)
{
    int result;
    va_list args;
    ++format_calls;
    va_start(args, format);
    result = vsnprintf(buffer, size, format, args);
    va_end(args);
    return result;
}

#define snprintf count_format
#include "af_status.inc"
#include "af_report.inc"
#undef snprintf
#include "af_foreground.inc"

#include "af_parser.inc"

static void command(const char *input, const char *expected)
{
    char buffer[128];
    snprintf(buffer, sizeof(buffer), "%s", input);
    response[0] = '\0';
    assert(ProcessPracticalAdaptiveFourierCommand(buffer) == 1U);
    if (strstr(response, expected) == NULL)
        fprintf(stderr, "command '%s': expected '%s', got '%s'\n", input, expected, response);
    assert(strstr(response, expected) != NULL);
}

static void test_parser(void)
{
    assert(practical_af_init(&g_practicalAdaptiveFourier) == 0);
    command("af target 40", "accepted");
    assert(g_practicalAdaptiveFourier.config.target_deg == 40.0);
    command("af stroke 7.5", "accepted");
    assert(g_practicalAdaptiveFourier.config.stroke_mm == 7.5f);
    command("af duration 15", "accepted");
    assert(g_practicalAdaptiveFourier.config.duration_ms == 15000U);
    command("af shadow 1", "enabled");
    command("af target", "rejected");
    command("af target nan", "rejected");
    command("af target 91", "rejected");
    command("af target 40 extra", "rejected");
    command("af stroke inf", "rejected");
    command("af stroke -1", "rejected");
    command("af duration 16", "usage");
    command("af duration 15 extra", "usage");
    command("af shadow 2", "usage");
    command("af shadow", "usage");
    command("af lp3 extra", "unexpected");
    command("af lp3", "accepted");
    assert(g_practicalAdaptiveFourier.config.mode == 3);
    command("af lp5", "accepted");
    command("af trace 1", "enabled");
    assert(g_afTrace == 1U);
    g_angleZeroValid = 0U;
    command("af start", "rejected");
    g_angleZeroValid = 1U;
    g_liveTelemetry = 1U;
    command("af start", "rejected");
    g_liveTelemetry = 0U;
    g_recording = 1U;
    command("af start", "rejected");
    g_recording = 0U;
    command("af start", "accepted");
    output[0] = '\0';
    format_calls = 0U;
    command("af status", "protection=0");
    assert(strstr(output, "motion_authorized=0") && format_calls == 0U);
    g_afPhysicalRequested = 1U;
    command("af status", "authorized=0 commissioning_locked=1");
    g_afPhysicalRequested = 0U;
    command("af diag", "captured");
    assert(g_afDiagnosticPending && format_calls == 0U);
    command("af diag", "already pending");
    command("af config", "deferred");
    assert(g_afConfigPending);
    command("af rearm", "rejected");
    command("af start", "rejected");
    command("af shadow 0", "rejected");
    command("af stop", "normal");
    output[0] = '\0';
    PrintPracticalAdaptiveFourierDiagnostics();
    assert(!g_afDiagnosticPending);
    assert(strstr(output, "build=" FIRMWARE_ID));
    assert(strstr(output, "commanded_position_mm="));
    assert(!strstr(output, "actual_position_mm="));
    g_afConfigPending = 0U;
    command("af start", "accepted");
    g_practicalAdaptiveFourier.lifecycle = PRACTICAL_AF_READY;
    g_practicalAdaptiveFourier.pll_valid = true;
    g_practicalAdaptiveFourier.measurement_valid = true;
    g_afAttempts = 1U;
    g_afPreviousSampleUs = PracticalAfNowUs();
    command("af arm", "shadow armed");
    assert(g_practicalAdaptiveFourier.lifecycle == PRACTICAL_AF_ARMED_SHADOW &&
           !g_practicalAdaptiveFourier.motion_authorized);
    command("af stop", "normal");

    /* The parser shares the controller with the physical session. */
    g_afPhysicalOutput = 1U;
    command("af start", "PHYSICAL session");
    g_practicalAdaptiveFourier.lifecycle = PRACTICAL_AF_READY;
    g_practicalAdaptiveFourier.pll_valid = true;
    g_practicalAdaptiveFourier.measurement_valid = true;
    g_afAttempts = 1U;
    g_afPreviousSampleUs = PracticalAfNowUs();
    command("af arm", "pivot may move now");
    assert(!strstr(response, "inhibited"));
    output[0] = 0;
    command("af status", "authorized=0");
    assert(strstr(output, "armed_physical") && strstr(output, "shadow=0"));
    command("af stop", "normal");
    g_afPhysicalOutput = 0U;
}

static practical_af_output_t feed(practical_af_state_t *state, uint32_t index,
                                  uint32_t now_ms, float theta, int64_t offset_us,
                                  bool sensor_ok)
{
    practical_af_sample_t sample = {
        .theta_rad = theta,
        .theta_valid = sensor_ok,
        .sensor_read_succeeded = sensor_ok,
        .measurement_fresh = true,
        .zero_reference_valid = true,
        .timing_accepted = true,
        .measured_time_us = (uint64_t)((int64_t)(index + 1U) * 5000 + offset_us),
        .scheduled_time_us = (uint64_t)(index + 1U) * 5000U,
        .schedule_index = index,
        .attempt_index = index,
        .now_ms = now_ms
    };
    return practical_af_step(state, &sample);
}

static uint32_t acquire(practical_af_state_t *state, uint32_t start_ms)
{
    uint32_t i;
    for (i = 0; i < 1000U && state->lifecycle != PRACTICAL_AF_READY; ++i)
    {
        practical_af_output_t out = feed(state, i, start_ms + i * 5U,
                                         0.4f * cosf((float)i * 0.02f), 0, true);
        assert(!out.motion_authorized && out.motion_authorized_m == 0.0f);
        assert(state->lifecycle != PRACTICAL_AF_FAULTED);
        assert(state->pll.adapter.estimator.sample_count == (float)(i + 1U));
    }
    assert(state->lifecycle == PRACTICAL_AF_READY && state->pll_valid);
    return i;
}

static void test_lifecycle_and_timing(void)
{
    practical_af_state_t state;
    uint32_t i;
    assert(practical_af_init(&state) == 0);
    assert(practical_af_start(&state, 0) == 0);
    assert(practical_af_arm_shadow(&state, 0) != 0);
    i = acquire(&state, 0);
    assert(state.valid_pll_samples > 0 && state.controller_errors == 0);
    assert(practical_af_arm_shadow(&state, 20000U) == 0);
    assert(practical_af_rearm(&state) != 0);
    feed(&state, i++, 20005U, 0.3f, 0, true);
    assert(state.lifecycle == PRACTICAL_AF_ARMED_SHADOW);
    feed(&state, i++, 34999U, 0.3f, 0, true);
    assert(state.lifecycle == PRACTICAL_AF_ARMED_SHADOW);
    feed(&state, i++, 35000U, 0.3f, 0, true);
    assert(state.lifecycle == PRACTICAL_AF_NORMAL_TERMINATION);
    assert(practical_af_start(&state, 0) == 0);
    feed(&state, 0, 5, 0.2f, 0, true);
    feed(&state, 1, 10, 0.2f, 61, true);
    assert(state.lifecycle == PRACTICAL_AF_FAULTED && state.timing_rejections == 1);
    practical_af_stop(&state);
    assert(state.lifecycle == PRACTICAL_AF_FAULTED);
    assert(practical_af_start(&state, 0) != 0);
    assert(practical_af_rearm(&state) == 0);
    assert(practical_af_start(&state, 0) == 0);
    feed(&state, 0, 5, 0.2f, 0, false);
    assert(state.lifecycle == PRACTICAL_AF_FAULTED && state.sensor_rejections == 1);
    assert(practical_af_rearm(&state) == 0);
    assert(practical_af_start(&state, 0) == 0);
    feed(&state, 0, 5, 0.2f, 0, true);
    feed(&state, 2, 15, 0.2f, 0, true);
    assert(state.lifecycle == PRACTICAL_AF_FAULTED);
    assert(state.fault_status == ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY);
    assert(state.timing_rejections == 1 && state.sensor_rejections == 0);
    assert(practical_af_rearm(&state) == 0);
    assert(practical_af_start(&state, 0) == 0);
    feed(&state, 0, 5, 0.2f, 0, true);
    feed(&state, 1, 10, 0.2f, 60, true);
    assert(state.lifecycle != PRACTICAL_AF_FAULTED);
    feed(&state, 2, 15, 0.2f, 121, true);
    assert(state.lifecycle == PRACTICAL_AF_FAULTED && state.timing_rejections == 1);
    assert(practical_af_rearm(&state) == 0);
    assert(practical_af_start(&state, 0) == 0);
    i = acquire(&state, 0);
    assert(practical_af_arm_shadow(&state, i * 5U) == 0);
    adaptive_pll_reset(&state.pll.adapter.estimator);
    feed(&state, i, i * 5U, 0.0f, 0, true);
    assert(state.lifecycle == PRACTICAL_AF_FAULTED && !state.pll_valid);
    assert(practical_af_rearm(&state) == 0);
    assert(practical_af_start(&state, 0) == 0);
    i = acquire(&state, 0);
    assert(practical_af_arm_shadow(&state, i * 5U) == 0);
    feed(&state, i, i * 5U, 0.0f, 0, false);
    assert(state.lifecycle == PRACTICAL_AF_FAULTED && state.sensor_rejections == 1);
    assert(state.motion_authorized_m == 0.0f && state.raw_fourier_m == 0.0f);
}

static void read_failure(practical_af_state_t *state, uint32_t i)
{
    practical_af_sample_t sample = {
        .measurement_fresh = true, .zero_reference_valid = true,
        .timing_accepted = true, .transport_failure = true,
        .schedule_index = i, .attempt_index = i, .now_ms = i * 5U,
        .scheduled_time_us = (uint64_t)(i + 1U) * 5000U,
        .measured_time_us = (uint64_t)(i + 1U) * 5000U
    };
    practical_af_output_t out = practical_af_step(state, &sample);
    assert(!out.motion_authorized && !out.pll_valid && out.raw_fourier_m == 0.0f);
    assert(!state->measurement_valid && !state->pll_valid && !state->motion_authorized);
    assert(state->raw_fourier_m == 0.0f && state->motion_authorized_m == 0.0f);
}

static void test_transport_relock(void)
{
    practical_af_state_t s;
    assert(practical_af_init(&s) == 0);
    s.config.stroke_mm = 0.5f;
    assert(practical_af_start(&s, 0) == 0);
    uint32_t i = acquire(&s, 0);
    read_failure(&s, i++);
    assert(s.lifecycle == PRACTICAL_AF_ACQUIRING_PLL && !s.pll.adapter.estimator.sample_count);
    assert(practical_af_arm_shadow(&s, i * 5U) != 0);
    read_failure(&s, i++);
    assert(s.prearm_failure_streak == 2U);
    for (; i < 2000U && s.lifecycle != PRACTICAL_AF_READY; ++i)
        feed(&s, i, i * 5U, 0.4f * cosf((float)i * 0.02f), 0, true);
    assert(s.lifecycle == PRACTICAL_AF_READY && s.prearm_relocks == 1U);
    assert(s.prearm_read_recoveries == 1U && !s.prearm_failure_streak);
    assert(s.sensor_rejections == 2U && !s.prearm_limit_faults);
    assert(practical_af_arm_shadow(&s, i * 5U) == 0);
    read_failure(&s, i);
    assert(s.lifecycle == PRACTICAL_AF_FAULTED && s.prearm_read_failures == 2U);
    assert(practical_af_rearm(&s) == 0 && practical_af_start(&s, 0) == 0);
    assert(!s.prearm_read_failures && !s.prearm_relocks);
    for (i = 0; i < 3U; ++i) read_failure(&s, i);
    assert(s.lifecycle == PRACTICAL_AF_FAULTED && s.prearm_limit_faults == 1U);
    assert(practical_af_rearm(&s) == 0 && practical_af_start(&s, 0) == 0);
    for (i = 0; i < 10U; i += 2U)
    {
        read_failure(&s, i);
        feed(&s, i + 1U, (i + 1U) * 5U, 0.3f, 0, true);
    }
    assert(s.lifecycle == PRACTICAL_AF_ACQUIRING_PLL &&
           s.prearm_read_failures == 5U && s.prearm_read_recoveries == 5U &&
           !s.prearm_failure_streak && !s.prearm_limit_faults);
    for (; i < 2000U && s.lifecycle != PRACTICAL_AF_READY; ++i)
        feed(&s, i, i * 5U, 0.4f * cosf((float)i * 0.02f), 0, true);
    assert(s.lifecycle == PRACTICAL_AF_READY && s.pll_valid &&
           !s.motion_authorized && s.prearm_relocks == 1U);
    practical_af_stop(&s);
    assert(practical_af_start(&s, 0) == 0);
    read_failure(&s, 0U);
    feed(&s, 1U, 5U, 0.3f, 61, true);
    assert(s.lifecycle == PRACTICAL_AF_FAULTED && s.timing_rejections == 1U);
}

static void test_low_amplitude_latch(void)
{
    practical_af_state_t state;
    uint32_t i;
    assert(practical_af_init(&state) == 0);
    assert(practical_af_start(&state, 0) == 0);
    i = acquire(&state, 0);
    assert(practical_af_arm_shadow(&state, i * 5U) == 0);
    for (uint32_t j = 0; j < 220U && state.lifecycle == PRACTICAL_AF_ARMED_SHADOW; ++j, ++i)
        feed(&state, i, i * 5U, 0.0f, 0, true);
    assert(state.lifecycle == PRACTICAL_AF_INHIBITED && state.protection_stop);
    practical_af_stop(&state);
    assert(state.lifecycle == PRACTICAL_AF_INHIBITED);
    assert(practical_af_start(&state, 0) != 0);
    assert(practical_af_rearm(&state) == 0);
    assert(!state.protection_stop && state.lifecycle == PRACTICAL_AF_IDLE);
}

static void test_scheduler_and_timebase(void)
{
    diag_scheduler_t scheduler;
    diag_timebase_t timebase;
    uint64_t scheduled;
    uint32_t index, lateness;
    diag_scheduler_init(&scheduler, 10000U, 5000U);
    assert(diag_scheduler_take(&scheduler, 9999U, &scheduled, &index, &lateness) ==
           DIAG_SCHEDULE_WAIT);
    assert(diag_scheduler_take(&scheduler, 10020U, &scheduled, &index, &lateness) ==
           DIAG_SCHEDULE_READ);
    assert(scheduled == 10000U && index == 0U && lateness == 20U);
    assert(diag_scheduler_take(&scheduler, 20000U, &scheduled, &index, &lateness) ==
           DIAG_SCHEDULE_MISSED);
    assert(scheduled == 15000U && index == 1U && lateness == 5000U);
    diag_timebase_reset(&timebase);
    assert(diag_timebase_update(&timebase, UINT32_MAX - 2U) == UINT32_MAX - 2U);
    assert(diag_timebase_update(&timebase, 2U) == (uint64_t)UINT32_MAX + 3U);
}

static void test_deferred_report_and_foreground(void)
{
    assert(practical_af_init(&g_practicalAdaptiveFourier) == 0);
    assert(practical_af_start(&g_practicalAdaptiveFourier, 0) == 0);
    g_practicalAdaptiveFourier.lifecycle = PRACTICAL_AF_ARMED_SHADOW;
    g_practicalAdaptiveFourier.raw_fourier_m = 0.002f;
    g_afTimedSamples = 10U;
    g_afScheduler.period_us = 5000U;
    g_afScheduler.next_slot_us = 10000U;
    clock_ms = 9U;
    clock_fraction_us = 750U;
    assert(PracticalAfForegroundAllowed() == 1U);
    clock_fraction_us = 751U;
    assert(PracticalAfForegroundAllowed() == 0U);
    clock_ms = 10U;
    clock_fraction_us = 0U;
    assert(PracticalAfForegroundAllowed() == 0U);
    output[0] = '\0';
    format_calls = 0U;
    command("af status", "motion_authorized=0");
    assert(format_calls == 0U);
    command("af diag", "captured");
    assert(g_afDiagnosticPending && format_calls == 0U);
    g_afTimedSamples = 20U;
    command("af diag", "already pending");
    assert(strstr(response, "already pending") != NULL && format_calls == 0U);
    command("af stop", "normal");
    assert(PracticalAfForegroundAllowed() == 1U);
    PrintPracticalAdaptiveFourierDiagnostics();
    assert(!g_afDiagnosticPending && format_calls == 4U);
    assert(strstr(output, "af_diag lifecycle=armed_shadow") != NULL);
    assert(strstr(output, "af_counts samples=10 ") != NULL);
}

int main(void)
{
    test_transport_relock();
    test_parser();
    test_lifecycle_and_timing();
    test_low_amplitude_latch();
    test_scheduler_and_timebase();
    test_deferred_report_and_foreground();
    return 0;
}
