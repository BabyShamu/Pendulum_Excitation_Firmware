#ifndef ADAPTIVE_PLL_H
#define ADAPTIVE_PLL_H

#include <stdbool.h>

#ifndef PLL_SINGLE_PRECISION
#define PLL_SINGLE_PRECISION 0
#endif

#if PLL_SINGLE_PRECISION
typedef float pll_real_t;
#else
typedef double pll_real_t;
#endif

typedef struct {
    bool locked;
    bool has_last_cross;
    pll_real_t last_cross;
    pll_real_t last_direction;
    pll_real_t peak;
    bool has_previous_theta;
    pll_real_t previous_theta;
    pll_real_t phase_state;
    pll_real_t frequency_state;
    pll_real_t amplitude_state;
    pll_real_t sample_count;
    pll_real_t acquisition_time;
} adaptive_pll_state_t;

typedef struct {
    pll_real_t phi_rad;
    pll_real_t omega_rad_s;
    bool valid;
    pll_real_t amplitude_rad;
    pll_real_t acquisition_elapsed_s;
} adaptive_pll_output_t;

void adaptive_pll_reset(adaptive_pll_state_t *state);

/* theta_rad must be finite; invalid-input behavior is not defined by the reference. */
adaptive_pll_output_t adaptive_pll_step(
    adaptive_pll_state_t *state,
    pll_real_t theta_rad
);

#endif
