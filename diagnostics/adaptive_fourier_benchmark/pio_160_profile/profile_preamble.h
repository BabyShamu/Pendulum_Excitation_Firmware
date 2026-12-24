#include <math.h>
#include <stdint.h>
#include <string.h>
#include "stm32g474xx.h"
#include "governor_profile.h"

governor_profile_totals_t governor_profile_totals[3];
static governor_profile_totals_t governor_profile_current;

static double governor_profile_exp(double x)
{
    uint32_t start = DWT->CYCCNT;
    double value = exp(x);
    governor_profile_current.exp_cycles += (uint32_t)(DWT->CYCCNT - start);
    ++governor_profile_current.exp_calls;
    return value;
}

static double governor_profile_log(double x)
{
    uint32_t start = DWT->CYCCNT;
    double value = log(x);
    governor_profile_current.log_cycles += (uint32_t)(DWT->CYCCNT - start);
    ++governor_profile_current.log_calls;
    return value;
}

#define exp governor_profile_exp
#define log governor_profile_log
#define predictive_governor_step governor_profile_step_inner
