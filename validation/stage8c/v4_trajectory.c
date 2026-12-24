#include "v4_trajectory.h"

#include <math.h>
#include <stddef.h>
#include <string.h>

int v4_init(v4_trajectory_t *state, const v4_limits_t *limits, double position_mm)
{
    if (state == NULL || limits == NULL || !isfinite(position_mm) ||
        !isfinite(limits->min_position_mm) || !isfinite(limits->max_position_mm) ||
        !isfinite(limits->max_velocity_mm_s) ||
        !isfinite(limits->max_acceleration_mm_s2) || !isfinite(limits->period_s) ||
        limits->min_position_mm >= limits->max_position_mm ||
        limits->max_velocity_mm_s <= 0.0 ||
        limits->max_acceleration_mm_s2 <= 0.0 || limits->period_s <= 0.0 ||
        position_mm < limits->min_position_mm || position_mm > limits->max_position_mm)
        return 1;
    state->limits = *limits;
    state->position_mm = position_mm;
    state->velocity_mm_s = 0.0;
    state->fault = V4_FAULT_NONE;
    return 0;
}

static void segment(v4_output_t *out, double *x, double *v, double a, double dt)
{
    v4_segment_t *s;
    if (dt <= 0.0) return;
    s = &out->segments[out->count++];
    s->duration_s = dt;
    s->position_mm = *x;
    s->velocity_mm_s = *v;
    s->acceleration_mm_s2 = a;
    *x += *v * dt + 0.5 * a * dt * dt;
    *v += a * dt;
}

int v4_step(v4_trajectory_t *state, double target_mm, int sensor_valid,
            int command_fresh, int deadline_met, v4_output_t *output)
{
    double x, v, a, vmax, stop, direction, peak_sq, peak, t_acc, t_cruise, t_dec;
    double remaining, duration;
    const v4_limits_t *cfg;
    if (state == NULL || output == NULL) return 1;
    memset(output, 0, sizeof(*output));
    cfg = &state->limits;
    x = state->position_mm;
    v = state->velocity_mm_s;
    a = cfg->max_acceleration_mm_s2;
    vmax = cfg->max_velocity_mm_s;
    if (state->fault == V4_FAULT_NUMERIC) {
        output->fault = state->fault;
        output->position_mm = x;
        output->velocity_mm_s = v;
        return 3;
    }
    if (state->fault == V4_FAULT_DEADLINE || !deadline_met) {
        state->fault = V4_FAULT_DEADLINE;
        output->fault = state->fault;
        output->position_mm = x;
        output->velocity_mm_s = v;
        return 2;
    }
    if (!sensor_valid && state->fault == V4_FAULT_NONE)
        state->fault = V4_FAULT_INVALID_SENSOR;
    if (!command_fresh && state->fault == V4_FAULT_NONE)
        state->fault = V4_FAULT_STALE_COMMAND;
    if (!isfinite(target_mm) && state->fault == V4_FAULT_NONE)
        state->fault = V4_FAULT_INVALID_COMMAND;
    /* Select the acceleration direction relative to the full-braking endpoint. */
    stop = x + v * fabs(v) / (2.0 * a);
    if (state->fault != V4_FAULT_NONE)
        target_mm = stop;
    else if (target_mm > cfg->max_position_mm)
        target_mm = cfg->max_position_mm;
    else if (target_mm < cfg->min_position_mm)
        target_mm = cfg->min_position_mm;
    remaining = cfg->period_s;
    direction = target_mm >= stop ? 1.0 : -1.0;
    /* Two constant-acceleration phases meet at the peak speed. */
    peak_sq = a * fabs(target_mm - stop);
    if (direction * v >= 0.0) peak_sq += v * v;
    if (!isfinite(peak_sq) || peak_sq < 0.0) goto numerical_failure;
    peak = sqrt(peak_sq);
    t_cruise = peak > vmax ? (peak_sq - vmax * vmax) / (a * vmax) : 0.0;
    if (peak > vmax) peak = vmax;
    t_acc = (peak - direction * v) / a;
    t_dec = peak / a;
    if (t_acc < 0.0 || !isfinite(t_acc) || !isfinite(t_dec) ||
        !isfinite(t_cruise)) goto numerical_failure;
    duration = fmin(remaining, t_acc);
    segment(output, &x, &v, direction * a, duration);
    remaining -= duration;
    duration = fmin(remaining, t_cruise);
    segment(output, &x, &v, 0.0, duration);
    remaining -= duration;
    duration = fmin(remaining, t_dec);
    segment(output, &x, &v, -direction * a, duration);
    remaining -= duration;
    if (remaining > 0.0) {
        x = target_mm;
        v = 0.0;
        segment(output, &x, &v, 0.0, remaining);
    }
    if (!isfinite(x) || !isfinite(v)) goto numerical_failure;
    state->position_mm = output->position_mm = x;
    state->velocity_mm_s = output->velocity_mm_s = v;
    output->fault = state->fault;
    return 0;

numerical_failure:
    state->fault = V4_FAULT_NUMERIC;
    memset(output, 0, sizeof(*output));
    output->fault = state->fault;
    output->position_mm = state->position_mm;
    output->velocity_mm_s = state->velocity_mm_s;
    return 3;
}
