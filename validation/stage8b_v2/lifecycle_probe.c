#include "offline_pipeline.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

enum { CASES = 13, SEED = 400, AFTER = 260 };

typedef struct {
    const char *name;
    adaptive_pll_input_status_t expected;
} scenario_t;

static const scenario_t scenarios[CASES] = {
    {"zero_invalid", ADAPTIVE_PLL_INPUT_ZERO_INVALID},
    {"missing", ADAPTIVE_PLL_INPUT_MISSING},
    {"read_not_attempted", ADAPTIVE_PLL_INPUT_MISSING},
    {"sensor_failure", ADAPTIVE_PLL_INPUT_SENSOR_FAILURE},
    {"invalid", ADAPTIVE_PLL_INPUT_REJECTED},
    {"stale", ADAPTIVE_PLL_INPUT_STALE},
    {"nonfinite", ADAPTIVE_PLL_INPUT_NONFINITE},
    {"timing", ADAPTIVE_PLL_INPUT_TIMING_REJECTED},
    {"session", ADAPTIVE_PLL_INPUT_SESSION_DISCONTINUITY},
    {"session_metadata", ADAPTIVE_PLL_INPUT_SESSION_METADATA_DISCONTINUITY},
    {"schedule", ADAPTIVE_PLL_INPUT_SCHEDULE_DISCONTINUITY},
    {"attempt", ADAPTIVE_PLL_INPUT_ATTEMPT_DISCONTINUITY},
    {"timestamp", ADAPTIVE_PLL_INPUT_TIMESTAMP_DISCONTINUITY}
};

static adaptive_pll_firmware_input_t input_at(int n)
{
    adaptive_pll_firmware_input_t input = {0};
    input.sample_available = true;
    input.read_attempted = true;
    input.attempt_index_valid = true;
    input.sensor_read_succeeded = true;
    input.measurement_valid = true;
    input.measurement_fresh = true;
    input.zero_reference_valid = true;
    input.timing_accepted = true;
    input.session_index_valid = true;
    input.session_index = 1U;
    input.schedule_index = (uint32_t)n;
    input.attempt_index = (uint32_t)n;
    input.scheduled_time_us = (uint64_t)n * 5000U;
    input.measured_time_us = input.scheduled_time_us + 100U;
    input.theta_rad = (pll_real_t)(0.2 * cos(5.2 * n * 0.005));
    return input;
}

static void fault(adaptive_pll_firmware_input_t *input, int scenario)
{
    switch (scenario) {
    case 0: input->zero_reference_valid = false; break;
    case 1: input->sample_available = false; break;
    case 2: input->read_attempted = false; break;
    case 3: input->sensor_read_succeeded = false; break;
    case 4: input->measurement_valid = false; break;
    case 5: input->measurement_fresh = false; break;
    case 6: input->theta_rad = (pll_real_t)NAN; break;
    case 7: input->timing_accepted = false; break;
    case 8: input->session_index++; break;
    case 9: input->session_index_valid = false; break;
    case 10: input->schedule_index++; break;
    case 11: input->attempt_index++; break;
    case 12: input->measured_time_us -= 5000U; break;
    default: abort();
    }
}

static int normal_step(offline_state_t *pipeline, adaptive_pll_firmware_state_t *adapter,
                       int n, int post, offline_output_t *output)
{
    adaptive_pll_state_t before = adapter->estimator;
    adaptive_pll_firmware_input_t sample = input_at(n);
    adaptive_pll_firmware_output_t pll = adaptive_pll_firmware_update(adapter, &sample);
    offline_input_t input = {0};
    if (!pll.accepted || pll.status != ADAPTIVE_PLL_INPUT_ACCEPTED) return 1;
    pipeline->pll = before;
    input.time_s = n * 0.005;
    input.theta_rad = (double)sample.theta_rad;
    input.target_deg = post >= 240 ? 41 : (post >= 100 ? 25 : 40);
    input.stroke_mm = 7.5;
    input.mode = post >= 90 && post < 96 ? 0 : (post >= 180 && post < 230 ? 3 : 5);
    input.regulator_enabled = !((post >= 30 && post < 36) ||
                                (post >= 230 && post < 236));
    input.protection_enabled = 1;
    if (offline_step(pipeline, &input, output) != 0) return 2;
    if (output->phase != (double)pll.estimate.phi_rad ||
        output->frequency != (double)pll.estimate.omega_rad_s ||
        output->amplitude != (double)pll.estimate.amplitude_rad ||
        output->valid != (double)pll.estimate.valid) return 3;
    return 0;
}

static int apply_policy(offline_state_t *pipeline, int policy, offline_output_t *output)
{
    amplitude_regulator_input_t ri = {0};
    amplitude_regulator_output_t ro;
    predictive_governor_input_t gi = {0};
    predictive_governor_output_t go;
    if (policy == 1) return 0;
    if (policy == 2) {
        return amplitude_regulator_init(&pipeline->regulator) != AMPLITUDE_REGULATOR_OK ||
               predictive_governor_init(&pipeline->governor) != PREDICTIVE_GOVERNOR_OK;
    }
    ri.target_deg = 40;
    ri.kp = 1.0 / (15.0 * 3.14159265358979323846 / 180.0);
    ri.rate_limit_per_s = 1;
    ri.sample_time_s = 0.005;
    ri.enabled = true;
    ri.valid = false;
    if (amplitude_regulator_step(&pipeline->regulator, &ri, &ro) != AMPLITUDE_REGULATOR_OK)
        return 1;
    gi.raw_m = 0;
    gi.stroke_mm = 7.5;
    gi.pulley_radius_mm = 6.366197723675814;
    gi.motor_speed_limit_rad_s = 20;
    gi.motor_acceleration_limit_rad_s2 = 314.15926535897927;
    gi.actuator_tau_s = 0.02;
    gi.regularizer_tau_s = 0.0001;
    gi.sample_time_s = 0.005;
    gi.ramp_time_s = 1;
    gi.margin = 0.98;
    gi.mode = 5;
    gi.raw_available = true;
    if (predictive_governor_step(&pipeline->governor, &gi, &go) != PREDICTIVE_GOVERNOR_OK)
        return 2;
    output->rho = ro.rho;
    output->command = go.command_mm;
    output->lambda = go.lambda;
    return 0;
}

static void emit(const char *scenario, int policy, int n, int status, int has_output,
                 const offline_state_t *state, const offline_output_t *output)
{
    printf("%s,%d,%d,%d,%d,%.17g,%.17g,%.17g,%.17g,%.17g,%.17g,%.17g,%.17g,%.17g\n",
           scenario, policy, n, status, has_output, output->valid, output->phase,
           output->rho, output->command, output->lambda, state->regulator.integral,
           state->regulator.previous_rho, state->governor.position_m,
           state->governor.previous_command_m);
}

int main(void)
{
    offline_state_t seed;
    adaptive_pll_firmware_state_t adapter;
    offline_output_t output = {0};
    int n, scenario, policy;
    if (offline_reset(&seed) != 0) return 1;
    adaptive_pll_firmware_reset(&adapter);
    for (n = 0; n < SEED; n++) {
        if (normal_step(&seed, &adapter, n, -1, &output) != 0) return 2;
    }
    if (!output.valid || seed.regulator.previous_rho == 0) return 3;
    puts("scenario,policy,sample,adapter_status,has_output,valid,phase,rho,governed_mm,lambda,integral,previous_rho,governor_position_m,governor_previous_command_m");
    for (scenario = 0; scenario < CASES; scenario++) {
        for (policy = 0; policy < 3; policy++) {
            offline_state_t state = seed;
            adaptive_pll_firmware_state_t instance = adapter;
            adaptive_pll_firmware_input_t sample = input_at(SEED);
            adaptive_pll_firmware_output_t rejected;
            fault(&sample, scenario);
            rejected = adaptive_pll_firmware_update(&instance, &sample);
            if (rejected.accepted || rejected.status != scenarios[scenario].expected ||
                instance.estimator.locked || instance.has_last_sample) return 4;
            state.pll = instance.estimator;
            output = (offline_output_t){0};
            if (apply_policy(&state, policy, &output) != 0) return 5;
            emit(scenarios[scenario].name, policy, SEED, rejected.status, policy == 0,
                 &state, &output);
            for (n = 0; n < AFTER; n++) {
                if (normal_step(&state, &instance, SEED + n + 1, n, &output) != 0) return 6;
                emit(scenarios[scenario].name, policy, SEED + n + 1, 0, 1, &state, &output);
            }
        }
    }
    return ferror(stdout) ? 7 : 0;
}
