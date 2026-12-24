#include "diag_pll_integration.h"
#include "diag_protocol.h"

#include <stdint.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv)
{
    FILE *input_file;
    FILE *output_file;
    diag_pll_state_t state;
    char line[512];
    uint32_t timing_tolerance_us = DIAG_TIMING_TOLERANCE_US;
    uint32_t line_index = 0U;

    if (argc != 3)
    {
        fprintf(stderr, "usage: replay_capture input.csv output.csv\n");
        return 2;
    }
    input_file = fopen(argv[1], "r");
    output_file = fopen(argv[2], "w");
    if (input_file == NULL || output_file == NULL)
    {
        fprintf(stderr, "could not open replay input or output\n");
        if (input_file != NULL)
        {
            fclose(input_file);
        }
        if (output_file != NULL)
        {
            fclose(output_file);
        }
        return 2;
    }

    diag_pll_reset(&state, timing_tolerance_us);
    while (fgets(line, sizeof(line), input_file) != NULL)
    {
        unsigned reset;
        unsigned attempted;
        unsigned sensor_ok;
        unsigned measurement_valid;
        unsigned zero_valid;
        unsigned session_index;
        unsigned schedule_index;
        unsigned attempt_index;
        unsigned status_recorded;
        unsigned valid_recorded;
        unsigned tolerance;
        unsigned long long scheduled_time_us;
        unsigned long long actual_time_us;
        float theta_rad;
        float phase_recorded;
        float frequency_recorded;
        float amplitude_recorded;
        int parsed;
        diag_pll_result_t result;
        diag_pll_input_t input;

        if (line_index == 0U && strncmp(line, "reset,", 6U) == 0)
        {
            continue;
        }
        parsed = sscanf(
            line,
            "%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%llu,%llu,%f,%f,%f,%f,%u",
            &reset, &attempted, &sensor_ok, &measurement_valid, &zero_valid,
            &session_index, &schedule_index, &attempt_index, &status_recorded,
            &valid_recorded, &scheduled_time_us, &actual_time_us, &theta_rad,
            &phase_recorded, &frequency_recorded, &amplitude_recorded,
            &tolerance);
        if (parsed != 17)
        {
            fprintf(stderr, "invalid replay input at line %u\n", line_index + 1U);
            fclose(input_file);
            fclose(output_file);
            return 3;
        }
        if (reset != 0U)
        {
            timing_tolerance_us = tolerance;
            diag_pll_reset(&state, timing_tolerance_us);
        }
        input = (diag_pll_input_t){
            .attempted = attempted != 0U,
            .sensor_read_succeeded = sensor_ok != 0U,
            .measurement_valid = measurement_valid != 0U,
            .zero_reference_valid = zero_valid != 0U,
            .session_index = (uint32_t)session_index,
            .schedule_index = (uint32_t)schedule_index,
            .attempt_index = (uint32_t)attempt_index,
            .scheduled_time_us = (uint64_t)scheduled_time_us,
            .actual_time_us = (uint64_t)actual_time_us,
            .theta_rad = (pll_real_t)theta_rad,
        };
        result = diag_pll_update(&state, &input);
        if (fprintf(output_file,
                    "%u,%u,%u,%u,%.9g,%.9g,%.9g,%.9g,%llu\n",
                    line_index,
                    (unsigned)result.status,
                    result.accepted ? 1U : 0U,
                    result.estimate.valid ? 1U : 0U,
                    (double)result.estimate.phi_rad,
                    (double)result.estimate.omega_rad_s,
                    (double)result.estimate.amplitude_rad,
                    (double)result.actual_interval_us,
                    (unsigned long long)result.reset_event) < 0)
        {
            fclose(input_file);
            fclose(output_file);
            return 4;
        }
        (void)status_recorded;
        (void)valid_recorded;
        line_index++;
    }
    fclose(input_file);
    if (fclose(output_file) != 0)
    {
        return 4;
    }
    return 0;
}
