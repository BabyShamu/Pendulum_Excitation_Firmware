#include "af_virtual_steps.h"

#include <stddef.h>
#include <string.h>

int af_virtual_init(af_virtual_state_t *state, const af_virtual_config_t *config,
                    int32_t initial_steps, uint32_t now_us)
{
    if (state == NULL || config == NULL)
        return 1;
    memset(state, 0, sizeof(*state));
    if (config->high_us == 0U || config->low_us == 0U ||
        config->dir_setup_us == 0U || config->dir_hold_us == 0U ||
        config->min_step_period_us == 0U || config->max_tick_us == 0U ||
        config->max_command_age_us == 0U || config->max_error_steps == 0U ||
        config->high_us > UINT32_MAX - config->low_us ||
        config->min_step_period_us < config->high_us + config->low_us ||
        config->high_us >= 0x80000000U || config->low_us >= 0x80000000U ||
        config->dir_setup_us >= 0x80000000U || config->dir_hold_us >= 0x80000000U ||
        config->min_step_period_us >= 0x80000000U ||
        config->max_tick_us >= 0x80000000U ||
        config->max_command_age_us >= 0x80000000U)
    {
        state->fault = AF_VIRTUAL_INVALID_CONFIG;
        return 1;
    }
    state->config = *config;
    state->position_steps = initial_steps;
    state->last_tick_us = now_us;
    state->have_tick = 1U;
    return 0;
}

af_virtual_edge_t af_virtual_tick(af_virtual_state_t *state, uint32_t now_us,
                                  int32_t desired_steps, uint32_t command_us,
                                  int input_valid)
{
    int64_t error;
    int8_t wanted;
    if (state == NULL)
        return AF_VIRTUAL_NO_EDGE;
    if (state->fault == AF_VIRTUAL_OK)
    {
        if (!input_valid)
            state->fault = AF_VIRTUAL_INVALID_INPUT;
        else if (state->have_tick && now_us - state->last_tick_us > state->config.max_tick_us)
            state->fault = AF_VIRTUAL_TICK_LATE;
        else if (now_us - command_us > state->config.max_command_age_us)
            state->fault = AF_VIRTUAL_STALE;
        else
        {
            error = (int64_t)desired_steps - state->position_steps;
            if (error > (int64_t)state->config.max_error_steps ||
                error < -(int64_t)state->config.max_error_steps)
                state->fault = AF_VIRTUAL_POSITION_ERROR;
        }
    }
    state->last_tick_us = now_us;
    state->have_tick = 1U;

    if (state->high)
    {
        if (now_us - state->last_rise_us >= state->config.high_us)
        {
            state->high = 0U;
            state->have_fall = 1U;
            state->last_fall_us = now_us;
            return AF_VIRTUAL_STEP_FALL;
        }
        return AF_VIRTUAL_NO_EDGE;
    }
    if (state->fault != AF_VIRTUAL_OK)
        return AF_VIRTUAL_NO_EDGE;

    error = (int64_t)desired_steps - state->position_steps;
    if (error == 0)
        return AF_VIRTUAL_NO_EDGE;
    wanted = error > 0 ? 1 : -1;
    if (state->direction != wanted)
    {
        if (state->have_fall && now_us - state->last_fall_us < state->config.dir_hold_us)
            return AF_VIRTUAL_NO_EDGE;
        state->direction = wanted;
        state->last_dir_us = now_us;
        return wanted > 0 ? AF_VIRTUAL_DIR_POSITIVE : AF_VIRTUAL_DIR_NEGATIVE;
    }
    if (now_us - state->last_dir_us < state->config.dir_setup_us ||
        (state->have_fall && now_us - state->last_fall_us < state->config.low_us) ||
        (state->have_rise && now_us - state->last_rise_us < state->config.min_step_period_us))
        return AF_VIRTUAL_NO_EDGE;

    state->position_steps += wanted;
    state->high = 1U;
    state->have_rise = 1U;
    state->last_rise_us = now_us;
    return AF_VIRTUAL_STEP_RISE;
}
