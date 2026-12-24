#undef predictive_governor_step
#undef exp
#undef log

predictive_governor_status_t predictive_governor_step(
    predictive_governor_state_t *state, const predictive_governor_input_t *input,
    predictive_governor_output_t *output)
{
    uint32_t start;
    uint32_t elapsed;
    unsigned int category;
    predictive_governor_status_t status;
    governor_profile_totals_t *total;
    memset(&governor_profile_current, 0, sizeof governor_profile_current);
    start = DWT->CYCCNT;
    status = governor_profile_step_inner(state, input, output);
    elapsed = DWT->CYCCNT - start;
    category = status != PREDICTIVE_GOVERNOR_OK ? 2U :
        (output->lambda < 1.0 ? 1U : 0U);
    total = &governor_profile_totals[category];
    ++total->calls;
    total->held += governor_profile_current.held;
    total->root_calls += governor_profile_current.root_calls;
    total->root_iterations += governor_profile_current.root_iterations;
    total->exp_calls += governor_profile_current.exp_calls;
    total->log_calls += governor_profile_current.log_calls;
    total->governor_cycles += elapsed;
    total->held_cycles += governor_profile_current.held_cycles;
    total->root_cycles += governor_profile_current.root_cycles;
    total->exp_cycles += governor_profile_current.exp_cycles;
    total->log_cycles += governor_profile_current.log_cycles;
    if (elapsed > total->max_governor_cycles) total->max_governor_cycles = elapsed;
    return status;
}
