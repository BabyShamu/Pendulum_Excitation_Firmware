#include "af_virtual_steps.h"
#include "af_virtual_plan.h"
#include "af_virtual_metrics.h"

#include <assert.h>
#include <math.h>
#include <stdint.h>

static af_virtual_config_t config(void)
{
    af_virtual_config_t cfg = {5U, 5U, 10U, 5U, 20U, 1000U, 1000U, 2U};
    return cfg;
}

static void reversal(void)
{
    af_virtual_state_t s;
    af_virtual_config_t c = config();
    assert(af_virtual_init(&s, &c, 0, 0) == 0);
    assert(af_virtual_tick(&s, 0, 1, 0, 1) == AF_VIRTUAL_DIR_POSITIVE);
    assert(af_virtual_tick(&s, 10, 1, 10, 1) == AF_VIRTUAL_STEP_RISE);
    assert(af_virtual_tick(&s, 15, 1, 15, 1) == AF_VIRTUAL_STEP_FALL);
    assert(af_virtual_tick(&s, 16, 0, 16, 1) == AF_VIRTUAL_NO_EDGE);
    assert(af_virtual_tick(&s, 20, 0, 20, 1) == AF_VIRTUAL_DIR_NEGATIVE);
    assert(af_virtual_tick(&s, 29, 0, 29, 1) == AF_VIRTUAL_NO_EDGE);
    assert(af_virtual_tick(&s, 30, 0, 30, 1) == AF_VIRTUAL_STEP_RISE);
    assert(s.position_steps == 0);
    assert(af_virtual_tick(&s, 35, 0, 35, 1) == AF_VIRTUAL_STEP_FALL);
    assert(af_virtual_tick(&s, 40, 0, 40, 1) == AF_VIRTUAL_NO_EDGE);
}

static void fault_latches(void)
{
    af_virtual_state_t s;
    af_virtual_config_t c = config();
    assert(af_virtual_init(&s, &c, 0, 0) == 0);
    assert(af_virtual_tick(&s, 0, 1, 0, 1) == AF_VIRTUAL_DIR_POSITIVE);
    assert(af_virtual_tick(&s, 10, 1, 10, 1) == AF_VIRTUAL_STEP_RISE);
    assert(af_virtual_tick(&s, 15, 1, 15, 0) == AF_VIRTUAL_STEP_FALL);
    assert(s.fault == AF_VIRTUAL_INVALID_INPUT);
    assert(af_virtual_tick(&s, 100, 2, 100, 1) == AF_VIRTUAL_NO_EDGE);
    assert(s.position_steps == 1);

    assert(af_virtual_init(&s, &c, 0, 0) == 0);
    assert(af_virtual_tick(&s, 1001, 1, 1001, 1) == AF_VIRTUAL_NO_EDGE);
    assert(s.fault == AF_VIRTUAL_TICK_LATE);

    assert(af_virtual_init(&s, &c, 0, 0) == 0);
    assert(af_virtual_tick(&s, 1000, 1, 0, 1) == AF_VIRTUAL_DIR_POSITIVE);
    assert(af_virtual_tick(&s, 1001, 1, 0, 1) == AF_VIRTUAL_NO_EDGE);
    assert(s.fault == AF_VIRTUAL_STALE);

    assert(af_virtual_init(&s, &c, 0, 0) == 0);
    assert(af_virtual_tick(&s, 1, 3, 1, 1) == AF_VIRTUAL_NO_EDGE);
    assert(s.fault == AF_VIRTUAL_POSITION_ERROR);

    assert(af_virtual_init(&s, &c, 0, 0) == 0);
    s.fault = AF_VIRTUAL_ESTOP;
    assert(af_virtual_tick(&s, 1, 1, 1, 1) == AF_VIRTUAL_NO_EDGE);
    assert(s.fault == AF_VIRTUAL_ESTOP && s.position_steps == 0);
}

static void clock_wrap_and_config(void)
{
    af_virtual_state_t s;
    af_virtual_config_t c = config();
    assert(af_virtual_init(&s, &c, 0, UINT32_MAX - 9U) == 0);
    assert(af_virtual_tick(&s, UINT32_MAX - 9U, 1, UINT32_MAX - 9U, 1) ==
           AF_VIRTUAL_DIR_POSITIVE);
    assert(af_virtual_tick(&s, 0, 1, 0, 1) == AF_VIRTUAL_STEP_RISE);
    assert(af_virtual_tick(&s, 5, 1, 5, 1) == AF_VIRTUAL_STEP_FALL);
    c.min_step_period_us = 9;
    assert(af_virtual_init(&s, &c, 0, 0) != 0);
    assert(s.fault == AF_VIRTUAL_INVALID_CONFIG);
}

static void continuous_plan(void)
{
    v4_limits_t limits = {-7.5, 7.5, 127.324, 2000, 0.005};
    v4_trajectory_t trajectory;
    af_virtual_plan_t plan;
    float position, velocity, acceleration;
    assert(v4_init(&trajectory, &limits, 0) == 0);
    assert(af_virtual_prepare_plan(&trajectory, 7.5, UINT32_MAX - 1000U,
                                   UINT32_MAX - 6000U, 1, &plan) == 0);
    assert(af_virtual_evaluate_plan(&plan, UINT32_MAX - 1000U,
                                    &position, &velocity, &acceleration) == 0);
    assert(fabsf(position) < 1e-6f && fabsf(velocity) < 1e-6f);
    assert(fabsf(acceleration) <= 2000.0f);
    assert(af_virtual_evaluate_plan(&plan, 3998U, &position, &velocity,
                                    &acceleration) == 0);
    assert(fabsf(position - (float)trajectory.position_mm) < 0.001f);
    assert(af_virtual_evaluate_plan(&plan, 3999U, &position, &velocity,
                                    &acceleration) != 0);
}

static void synchronous_metrics(void)
{
    af_virtual_metrics_t metrics;
    af_virtual_metrics_result_t result;
    uint32_t i;
    af_virtual_metrics_reset(&metrics);
    for (i = 0U; i < 1000U; i++)
    {
        float phase = (float)i * (6.28318530717958647692f / 1000.0f);
        float raw = cosf(phase) + 0.3f * cosf(2.0f * phase);
        float actual = cosf(phase - 0.1f) + 0.3f * cosf(2.0f * phase - 0.2f);
        assert(af_virtual_metrics_add(&metrics, i * 5000U, phase, raw, actual,
                                      actual, 1.0f, 2.0f) == 0);
    }
    assert(af_virtual_metrics_result(&metrics, &result) == 0);
    assert(result.spectral_valid);
    assert(fabsf(result.lag_deg[0] - 5.72958f) < 0.02f);
    assert(fabsf(result.distortion[0] - 0.3f) < 0.002f);
    assert(fabsf(result.distortion[1] - 0.3f) < 0.002f);
    assert(result.rms_error[2] == 0.0f && result.max_error[2] == 0.0f);
    assert(af_virtual_metrics_add(&metrics, 6000000U, 0, 0, 0, 0, 0, 0) != 0);
}

int main(void)
{
    reversal();
    fault_latches();
    clock_wrap_and_config();
    continuous_plan();
    synchronous_metrics();
    return 0;
}
