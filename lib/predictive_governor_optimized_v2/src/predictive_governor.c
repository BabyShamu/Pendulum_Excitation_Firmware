#include "predictive_governor.h"

#include <float.h>
#include <math.h>
#include <stddef.h>
#include <string.h>

#if defined(__FAST_MATH__) || (defined(__FINITE_MATH_ONLY__) && __FINITE_MATH_ONLY__)
#error "predictive_governor requires finite-value checks"
#endif

#ifdef PREDICTIVE_GOVERNOR_SINGLE_PRECISION
#if FLT_RADIX != 2 || FLT_MANT_DIG != 24 || FLT_MAX_EXP != 128
#error "predictive_governor requires binary32 float"
#endif
#define GEXP expf
#define GLOG logf
#define GABS fabsf
#else
#if FLT_RADIX != 2 || DBL_MANT_DIG != 53 || DBL_MAX_EXP != 1024
#error "predictive_governor requires binary64 double"
#endif
#define GEXP exp
#define GLOG log
#define GABS fabs
#endif

typedef predictive_governor_real_t real_t;
#define R(x) ((real_t)(x))

#ifdef PREDICTIVE_GOVERNOR_SINGLE_PRECISION
_Static_assert(sizeof(real_t) == 4, "predictive_governor requires 4-byte float");
#else
_Static_assert(sizeof(real_t) == 8, "predictive_governor requires 8-byte double");
#endif

typedef struct
{
    real_t z_limit, radius, motor_limit, acceleration_limit, tau_a, tau_r;
    real_t a, b, a2, a3, b2, b3, ea, eb;
} config_t;

typedef struct
{
    real_t a, b, d, A, B;
    real_t ea, eb;
} response_t;

typedef struct
{
    real_t position, velocity, acceleration;
    bool feasible;
} peaks_t;

predictive_governor_status_t predictive_governor_init(predictive_governor_state_t *state)
{
    if (state == NULL)
    {
        return PREDICTIVE_GOVERNOR_INVALID_ARGUMENT;
    }
    memset(state, 0, sizeof(*state));
    return PREDICTIVE_GOVERNOR_OK;
}

static bool response_coefficients(const predictive_governor_state_t *state,
                                  real_t command, const config_t *cfg,
                                  response_t *r)
{
    real_t difference;
    r->a = cfg->a;
    r->b = cfg->b;
    r->ea = cfg->ea;
    r->eb = cfg->eb;
    difference = cfg->a - cfg->b;
    r->d = (r->a * r->a) * (state->regularizer_m - command) /
           (difference * difference);
    r->A = state->position_m - command - r->d;
    r->B = state->velocity_m_s + r->b * r->d + r->a * r->A;
    return isfinite(r->a) && isfinite(r->b) && isfinite(r->d) &&
           isfinite(r->A) && isfinite(r->B);
}

static bool held_response(real_t t, real_t command, const response_t *r,
                          real_t *z, real_t *v, real_t *regularizer,
                          real_t *acceleration, real_t initial_regularizer)
{
    real_t ea, eb;
    if (t == R(0))
    {
        ea = R(1);
        eb = R(1);
    }
    else if (t == R(1))
    {
        ea = r->ea;
        eb = r->eb;
    }
    else
    {
        ea = GEXP(-r->a * t);
        eb = GEXP(-r->b * t);
    }
    *z = command + r->d * eb + (r->A + r->B * t) * ea;
    *v = -r->b * r->d * eb + (r->B - r->a * (r->A + r->B * t)) * ea;
    *regularizer = command + (initial_regularizer - command) * eb;
    *acceleration = r->b * r->b * r->d * eb +
        (r->a * r->a * (r->A + r->B * t) - R(2) * r->a * r->B) * ea;
    return isfinite(*z) && isfinite(*v) && isfinite(*regularizer) &&
           isfinite(*acceleration);
}

static int sign_of(real_t x)
{
    return (x > R(0)) - (x < R(0));
}

static bool stationary_times(real_t L, real_t M, real_t N, real_t k,
                             real_t roots[4])
{
    real_t cuts[3] = {R(0), R(1), R(1)};
    unsigned int count = 2, nr = 0, j, it;
    memset(roots, 0, 4 * sizeof(*roots));
    if (!isfinite(L) || !isfinite(M) || !isfinite(N) || !isfinite(k))
    {
        return false;
    }
    if (M != R(0) && N != R(0) && sign_of(M) == sign_of(N))
    {
        real_t denominator = k * N;
        real_t ratio;
        if (!isfinite(denominator)) return false;
        ratio = M / denominator;
        if (ratio > R(0) && ratio < R(1))
        {
            real_t t = -GLOG(ratio) / k;
            if (t > R(0) && t < R(1))
            {
                cuts[1] = t;
                count = 3;
            }
        }
    }
    for (j = 0; j + 1 < count; ++j)
    {
        real_t l = cuts[j], h = cuts[j + 1];
        real_t fl = L + M * l + N * GEXP(-k * l);
        real_t fh = L + M * h + N * GEXP(-k * h);
        if (!isfinite(fl) || !isfinite(fh))
        {
            return false;
        }
        if (fl == R(0))
        {
            roots[nr++] = l;
        }
        if (fh == R(0))
        {
            roots[nr++] = h;
        }
        if (sign_of(fl) * sign_of(fh) < 0)
        {
            real_t mid = (l + h) / R(2);
            for (it = 0; it < 52; ++it)
            {
                real_t exponential = GEXP(-k * mid);
                real_t fm = L + M * mid + N * exponential;
                real_t derivative;
                real_t candidate;
                if (!isfinite(fm))
                {
                    return false;
                }
                if (fm == R(0))
                {
                    l = mid;
                    h = mid;
                    break;
                }
                if (sign_of(fm) == sign_of(fl))
                {
                    l = mid;
                    fl = fm;
                }
                else
                {
                    h = mid;
                }
                derivative = M - N * k * exponential;
                candidate = (l + h) / R(2);
                if (derivative != R(0))
                {
                    real_t newton = mid - fm / derivative;
                    if (isfinite(newton) && newton > l && newton < h)
                    {
                        candidate = newton;
                    }
                }
                mid = candidate;
            }
            if (nr >= 4)
            {
                return false;
            }
            roots[nr++] = (l + h) / R(2);
        }
    }
    return true;
}

static bool peak_at_times(const predictive_governor_state_t *state,
                          real_t command, const response_t *r,
                          const real_t roots[4], int component, real_t *peak)
{
    unsigned int j;
    *peak = R(0);
    for (j = 0; j < 6; ++j)
    {
        real_t t = j == 0 ? R(0) : (j == 5 ? R(1) : roots[j - 1]);
        real_t z, v, reg, acc, value;
        if (!held_response(t, command, r, &z, &v, &reg, &acc,
                           state->regularizer_m))
        {
            return false;
        }
        value = component == 0 ? z : (component == 1 ? v : acc);
        if (GABS(value) > *peak)
        {
            *peak = GABS(value);
        }
    }
    return true;
}

static bool held_feasible(const predictive_governor_state_t *state, real_t command,
                          const config_t *cfg, peaks_t *p)
{
    response_t r;
    real_t roots[4], k, tail, a2, a3, b2, b3;
    if (!response_coefficients(state, command, cfg, &r))
    {
        return false;
    }
    k = r.b - r.a;
    a2 = cfg->a2; a3 = cfg->a3;
    b2 = cfg->b2; b3 = cfg->b3;
    if (!isfinite(cfg->radius * cfg->motor_limit)) return false;
    if (!stationary_times(R(3) * a2 * r.B - a3 * r.A, -a3 * r.B,
                          -b3 * r.d, k, roots) ||
        !peak_at_times(state, command, &r, roots, 2, &p->acceleration))
    {
        return false;
    }
    tail = b2 * GABS(r.d) * r.eb +
           (GABS(a2 * r.A - R(2) * r.a * r.B) + a2 * GABS(r.B)) * r.ea;
    if (!isfinite(tail)) return false;
    if (tail > p->acceleration) p->acceleration = tail;
    if (!stationary_times(r.B - r.a * r.A, -r.a * r.B, -r.b * r.d, k, roots) ||
        !peak_at_times(state, command, &r, roots, 0, &p->position))
    {
        return false;
    }
    tail = GABS(command) + GABS(r.d) * r.eb + (GABS(r.A) + GABS(r.B)) * r.ea;
    if (!isfinite(tail)) return false;
    if (tail > p->position) p->position = tail;
    if (!stationary_times(a2 * r.A - R(2) * r.a * r.B, a2 * r.B,
                          b2 * r.d, k, roots) ||
        !peak_at_times(state, command, &r, roots, 1, &p->velocity))
    {
        return false;
    }
    tail = r.b * GABS(r.d) * r.eb +
           (GABS(r.B - r.a * r.A) + r.a * GABS(r.B)) * r.ea;
    if (tail > p->velocity) p->velocity = tail;
    if (!isfinite(p->position) || !isfinite(p->velocity) ||
        !isfinite(p->acceleration) || !isfinite(tail))
    {
        return false;
    }
    p->feasible = p->position <= cfg->z_limit - R(1e-9) &&
        p->velocity <= cfg->radius * cfg->motor_limit - R(1e-8) &&
        p->acceleration <= cfg->acceleration_limit - R(1e-7) &&
        GABS(command) <= cfg->z_limit - R(1e-9);
    return true;
}

predictive_governor_status_t predictive_governor_step(
    predictive_governor_state_t *state, const predictive_governor_input_t *in,
    predictive_governor_output_t *out)
{
    config_t cfg;
    peaks_t peaks, lo_peaks;
    response_t response;
    real_t command, lambda, lo, hi, z, v, reg, acc;
    unsigned int j;
    if (out == NULL) return PREDICTIVE_GOVERNOR_INVALID_ARGUMENT;
    memset(out, 0, sizeof(*out));
    if (state == NULL || in == NULL) return PREDICTIVE_GOVERNOR_INVALID_ARGUMENT;
    if (in->mode == 0)
    {
        predictive_governor_init(state);
        out->lambda = R(1);
        out->fallback_feasible = true;
        return PREDICTIVE_GOVERNOR_OK;
    }
    if (in->mode != 3 && in->mode != 5) return PREDICTIVE_GOVERNOR_REFERENCE_MODE_ASSERT;
    if (!isfinite(in->stroke_mm) || !isfinite(in->pulley_radius_mm) ||
        !isfinite(in->motor_speed_limit_rad_s) || !isfinite(in->motor_acceleration_limit_rad_s2) ||
        !isfinite(in->actuator_tau_s) || !isfinite(in->regularizer_tau_s) ||
        !isfinite(in->sample_time_s) || !isfinite(in->ramp_time_s) ||
        !isfinite(in->margin) || !isfinite(state->position_m) ||
        !isfinite(state->velocity_m_s) || !isfinite(state->regularizer_m) ||
        !isfinite(state->previous_command_m)) return PREDICTIVE_GOVERNOR_NONFINITE_INPUT;
    cfg.z_limit = in->stroke_mm / R(1000);
    cfg.radius = in->pulley_radius_mm / R(1000);
    cfg.motor_limit = in->motor_speed_limit_rad_s;
    cfg.acceleration_limit = in->motor_acceleration_limit_rad_s2 * in->pulley_radius_mm / R(1000);
    cfg.tau_a = in->actuator_tau_s; cfg.tau_r = in->regularizer_tau_s;
    cfg.a = R(1) / cfg.tau_a;
    cfg.b = R(1) / cfg.tau_r;
    cfg.a2 = cfg.a * cfg.a; cfg.a3 = cfg.a2 * cfg.a;
    cfg.b2 = cfg.b * cfg.b; cfg.b3 = cfg.b2 * cfg.b;
    cfg.ea = GEXP(-cfg.a);
    cfg.eb = GEXP(-cfg.b);
    if (in->stroke_mm < R(0) || in->stroke_mm > R(30) || in->pulley_radius_mm <= R(0) ||
        cfg.motor_limit <= R(0) || cfg.acceleration_limit <= R(0) ||
        cfg.tau_a <= cfg.tau_r || cfg.tau_r <= R(0) || in->sample_time_s <= R(0) ||
        in->ramp_time_s <= R(0) || in->margin <= R(0) || in->margin > R(1))
        return PREDICTIVE_GOVERNOR_REFERENCE_PARAMETER_ASSERT;
    if (!isfinite(cfg.z_limit) || !isfinite(cfg.radius) || !isfinite(cfg.acceleration_limit))
        return PREDICTIVE_GOVERNOR_NUMERICAL_FAILURE;
    if (in->stroke_mm <= R(1e-6))
    {
        if (state->position_m != R(0) || state->velocity_m_s != R(0) ||
            state->regularizer_m != R(0) || state->previous_command_m != R(0))
            return PREDICTIVE_GOVERNOR_REFERENCE_ZERO_STATE_ASSERT;
        out->lambda = R(1); out->fallback_feasible = true;
        return PREDICTIVE_GOVERNOR_OK;
    }
    if (!in->raw_available) return PREDICTIVE_GOVERNOR_INPUT_UNAVAILABLE;
    if (!isfinite(in->raw_m)) return PREDICTIVE_GOVERNOR_NONFINITE_INPUT;
    if (!(R(1) / cfg.tau_r - R(1) / cfg.tau_a > R(0)) ||
        !(R(1) >= R(1) / (R(1) / cfg.tau_a)))
        return PREDICTIVE_GOVERNOR_REFERENCE_HORIZON_ASSERT;
    if (!held_feasible(state, state->previous_command_m, &cfg, &peaks))
        return PREDICTIVE_GOVERNOR_NUMERICAL_FAILURE;
    if (!peaks.feasible) return PREDICTIVE_GOVERNOR_REFERENCE_FALLBACK_ASSERT;
    lo_peaks = peaks;
    if (!held_feasible(state, in->raw_m, &cfg, &peaks))
        return PREDICTIVE_GOVERNOR_NUMERICAL_FAILURE;
    command = in->raw_m;
    lambda = R(1);
    if (!peaks.feasible)
    {
        lo = R(0); hi = R(1);
        for (j = 0; j < 28; ++j)
        {
            real_t mid = (lo + hi) / R(2);
            real_t candidate = state->previous_command_m + mid *
                (in->raw_m - state->previous_command_m);
            if (!held_feasible(state, candidate, &cfg, &peaks))
                return PREDICTIVE_GOVERNOR_NUMERICAL_FAILURE;
            if (peaks.feasible)
            {
                lo = mid;
                lo_peaks = peaks;
            }
            else
            {
                hi = mid;
            }
        }
        lambda = lo;
        command = state->previous_command_m + lambda * (in->raw_m - state->previous_command_m);
        if (!lo_peaks.feasible) return PREDICTIVE_GOVERNOR_REFERENCE_SELECTED_ASSERT;
        peaks = lo_peaks;
    }
    if (!response_coefficients(state, command, &cfg, &response) ||
        !held_response(in->sample_time_s, command, &response, &z, &v, &reg, &acc,
                       state->regularizer_m))
        return PREDICTIVE_GOVERNOR_NUMERICAL_FAILURE;
    out->command_mm = R(1000) * command;
    out->lambda = lambda;
    out->peak_stroke_mm = R(1000) * peaks.position;
    out->peak_motor_speed_rad_s = peaks.velocity / cfg.radius;
    out->peak_acceleration_m_s2 = peaks.acceleration;
    if (!isfinite(out->command_mm) || !isfinite(out->peak_stroke_mm) ||
        !isfinite(out->peak_motor_speed_rad_s) || !isfinite(out->peak_acceleration_m_s2))
    {
        memset(out, 0, sizeof(*out));
        return PREDICTIVE_GOVERNOR_NUMERICAL_FAILURE;
    }
    out->fallback_feasible = true;
    state->position_m = z;
    state->velocity_m_s = v;
    state->regularizer_m = reg;
    state->previous_command_m = command;
    return PREDICTIVE_GOVERNOR_OK;
}
