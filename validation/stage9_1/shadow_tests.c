#include "practical_adaptive_fourier.h"
#include "diag_scheduler.h"
#include "diag_timebase.h"
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static practical_af_state_t g_practicalAdaptiveFourier;
static diag_scheduler_t g_afScheduler;
static uint8_t g_afTimingReady = 1U, g_angleZeroValid = 1U, g_closedLoopFault, g_afTrace;
static uint16_t g_angleZeroRaw, g_afZeroRaw;
static uint32_t g_afAttempts, g_afMaxJitterUs, g_afDeadlineExceedances;
static uint32_t g_afMinIntervalUs, g_afMaxIntervalUs, g_afMaxStartLatenessUs;
static uint32_t g_afTelemetryDrops, g_afTimedSamples;
static uint32_t g_afControllerMaxCycles, g_afUpdateMaxCycles;
static uint64_t g_afControllerCycles, g_afUpdateCycles, g_afPreviousSampleUs;
static uint32_t clock_ms;
static char response[512];
static void UartPrint(const char *text) { snprintf(response, sizeof(response), "%s", text); }
static uint32_t HAL_GetTick(void) { return clock_ms; }
static uint64_t PracticalAfNowUs(void) { return (uint64_t)clock_ms * 1000U; }
static uint8_t PivotMotionIsActive(void) { return 0U; }
static uint8_t PracticalAfIsActive(void)
{
    return g_practicalAdaptiveFourier.lifecycle >= PRACTICAL_AF_WAITING_FOR_MOTION &&
           g_practicalAdaptiveFourier.lifecycle <= PRACTICAL_AF_ARMED_SHADOW;
}
static void PrintPracticalAdaptiveFourierStatus(void) {}
static void PrintPracticalAdaptiveFourierConfig(void) {}
static void PrintPracticalAdaptiveFourierDiagnostics(void) {}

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
    command("af start", "accepted");
    command("af rearm", "rejected");
    command("af start", "rejected");
    command("af shadow 0", "rejected");
    command("af stop", "normal");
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

int main(void)
{
    test_parser();
    test_lifecycle_and_timing();
    test_low_amplitude_latch();
    test_scheduler_and_timebase();
    return 0;
}
