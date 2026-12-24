#include "pll_bridge.h"
#include <stddef.h>

static const adaptive_pll_output_t *external_output;

void v4_pll_use_external(const adaptive_pll_output_t *output)
{
    external_output = output;
}

adaptive_pll_output_t v4_diagnostic_pll_step(adaptive_pll_state_t *state, pll_real_t theta)
{
    if (external_output != NULL) return *external_output;
    return adaptive_pll_step(state, theta);
}
