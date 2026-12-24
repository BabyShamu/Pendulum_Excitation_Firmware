#include "diag_pll_integration.h"
#include "offline_pipeline.h"
#include "pll_bridge.h"
#include "workload.h"
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

void v4_model_reset(void);
int v4_model_step(double command);
uint32_t v4_model_violations(unsigned i);

int main(void)
{
    offline_state_t controller;
    offline_input_t in;
    offline_output_t out;
    diag_pll_state_t pll;
    unsigned valid = 0;
    uint32_t hash = 2166136261U;
    assert(offline_reset(&controller) == 0);
    v4_pll_use_external(NULL);
    v4_model_reset();
    for (uint32_t n = 0; n < 3000; ++n) {
        benchmark_input(n, &in);
        assert(offline_step(&controller, &in, &out) == 0);
        valid += out.valid != 0;
        if (!out.valid) assert(out.command == 0);
        assert(v4_model_step(out.raw) == 0);
        uint8_t bytes[8];
        memcpy(bytes, &out.command, sizeof(bytes));
        for (unsigned j = 0; j < sizeof(bytes); ++j) hash = (hash ^ bytes[j]) * 16777619U;
    }
    assert(valid == 2818);
    assert(hash == 0x6CA6595FU);
    assert(v4_model_violations(0) == 0);
    assert(v4_model_violations(1) == 0);
    assert(v4_model_violations(2) == 438);
    assert(offline_reset(&controller) == 0);
    diag_pll_reset(&pll, 60);
    for (uint32_t n = 0; n < 1000; ++n) {
        diag_pll_input_t input = {
            .attempted = true, .sensor_read_succeeded = true, .measurement_valid = true,
            .zero_reference_valid = true, .session_index = 1, .schedule_index = n,
            .attempt_index = n, .scheduled_time_us = 1000U + n * 5000U,
            .actual_time_us = 1000U + n * 5000U,
            .theta_rad = (float)(0.6 * cos(5.2 * n * 0.005)),
        };
        diag_pll_result_t estimate = diag_pll_update(&pll, &input);
        assert(estimate.accepted);
        adaptive_pll_state_t before = controller.pll;
        memset(&in, 0, sizeof(in));
        in.theta_rad = input.theta_rad; in.target_deg = 25; in.stroke_mm = 7.5;
        in.mode = 5; in.regulator_enabled = in.protection_enabled = 1;
        v4_pll_use_external(&estimate.estimate);
        assert(offline_step(&controller, &in, &out) == 0);
        v4_pll_use_external(NULL);
        assert(memcmp(&before, &controller.pll, sizeof(before)) == 0);
        assert(out.phase == estimate.estimate.phi_rad);
        assert(out.frequency == estimate.estimate.omega_rad_s);
        assert(out.valid == estimate.estimate.valid);
        if (!out.valid) assert(out.command == 0);
    }
    puts("V4 synthetic model and single-PLL bridge passed");
    return 0;
}
