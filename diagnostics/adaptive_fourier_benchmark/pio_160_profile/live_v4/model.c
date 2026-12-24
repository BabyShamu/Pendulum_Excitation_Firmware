#include <stdint.h>
#define predictive_governor_init v4_model_unused_init
#define predictive_governor_step v4_model_unused_step
#include "predictive_governor.c"

static predictive_governor_state_t model;
static const config_t config = {0.0075, 0.006366197723675814, 20.0, 2.0, 0.02, 0.0001};
static uint32_t violations[3];
static double maximum[3];

void v4_model_reset(void)
{
    memset(&model, 0, sizeof(model));
    memset(violations, 0, sizeof(violations));
    memset(maximum, 0, sizeof(maximum));
}

int v4_model_step(double command)
{
    peaks_t peaks;
    response_t response;
    real_t z, v, reg, acc;
    if (!held_feasible(&model, command, &config, &peaks) ||
        !response_coefficients(&model, command, &config, &response) ||
        !held_response(0.005, command, &response, &z, &v, &reg, &acc,
                       model.regularizer_m)) return 1;
    const double values[3] = {peaks.position, peaks.velocity, peaks.acceleration};
    const double limits[3] = {config.z_limit, config.radius * config.motor_limit,
                              config.acceleration_limit};
    for (unsigned i = 0; i < 3; ++i) {
        if (values[i] > maximum[i]) maximum[i] = values[i];
        if (values[i] > limits[i]) ++violations[i];
    }
    model.position_m = z;
    model.velocity_m_s = v;
    model.regularizer_m = reg;
    model.previous_command_m = command;
    return 0;
}

uint32_t v4_model_violations(unsigned i) { return violations[i]; }
double v4_model_maximum(unsigned i) { return maximum[i]; }
