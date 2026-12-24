#include "adaptive_pll.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    if (argc != 3) {
        fprintf(stderr, "usage: adapter_replay INPUT.csv OUTPUT.csv\n");
        return 2;
    }

    FILE *input_file = fopen(argv[1], "r");
    if (input_file == NULL) {
        perror("open input");
        return 2;
    }
    FILE *output_file = fopen(argv[2], "w");
    if (output_file == NULL) {
        perror("open output");
        (void)fclose(input_file);
        return 2;
    }

    adaptive_pll_firmware_state_t adapter;
    adaptive_pll_state_t reference;
    adaptive_pll_firmware_reset(&adapter);
    adaptive_pll_reset(&reference);
    (void)fprintf(
        output_file,
        "row,status,accepted,valid,phase_rad,frequency_rad_s,amplitude_rad,"
        "acquisition_elapsed_s,actual_interval_us,reference_valid,"
        "reference_phase_rad,reference_frequency_rad_s,reference_amplitude_rad\n"
    );

    char line[512];
    size_t row = 0U;
    while (fgets(line, sizeof(line), input_file) != NULL) {
        unsigned int session_valid = 0U;
        unsigned int session_index = 0U;
        unsigned int schedule_index = 0U;
        unsigned int attempt_index = 0U;
        unsigned int sample_available = 0U;
        unsigned int read_attempted = 0U;
        unsigned int attempt_index_valid = 0U;
        unsigned int sensor_read_succeeded = 0U;
        unsigned int measurement_valid = 0U;
        unsigned int measurement_fresh = 0U;
        unsigned int zero_reference_valid = 0U;
        unsigned int timing_accepted = 0U;
        uint64_t scheduled_time_us = 0U;
        uint64_t measured_time_us = 0U;
        float theta_rad = 0.0f;
        const int fields = sscanf(
            line,
            "%u,%u,%u,%u,%" SCNu64 ",%" SCNu64 ",%f,"
            "%u,%u,%u,%u,%u,%u,%u,%u",
            &session_valid,
            &session_index,
            &schedule_index,
            &attempt_index,
            &scheduled_time_us,
            &measured_time_us,
            &theta_rad,
            &sample_available,
            &read_attempted,
            &attempt_index_valid,
            &sensor_read_succeeded,
            &measurement_valid,
            &measurement_fresh,
            &zero_reference_valid,
            &timing_accepted
        );
        if (fields != 15) {
            fprintf(stderr, "invalid input row %zu\n", row + 1U);
            (void)fclose(input_file);
            (void)fclose(output_file);
            return 2;
        }
        adaptive_pll_firmware_input_t input = {
            .sample_available = sample_available != 0U,
            .read_attempted = read_attempted != 0U,
            .attempt_index_valid = attempt_index_valid != 0U,
            .sensor_read_succeeded = sensor_read_succeeded != 0U,
            .measurement_valid = measurement_valid != 0U,
            .measurement_fresh = measurement_fresh != 0U,
            .zero_reference_valid = zero_reference_valid != 0U,
            .timing_accepted = timing_accepted != 0U,
            .session_index_valid = session_valid != 0U,
            .session_index = (uint32_t)session_index,
            .schedule_index = (uint32_t)schedule_index,
            .attempt_index = (uint32_t)attempt_index,
            .scheduled_time_us = scheduled_time_us,
            .measured_time_us = measured_time_us,
            .theta_rad = theta_rad,
        };
        const adaptive_pll_firmware_output_t candidate =
            adaptive_pll_firmware_update(&adapter, &input);
        adaptive_pll_output_t reference_output = {
            .phi_rad = 0.0f,
            .omega_rad_s = 0.0f,
            .valid = false,
            .amplitude_rad = 0.0f,
            .acquisition_elapsed_s = 0.0f,
        };
        if (candidate.accepted) {
            reference_output = adaptive_pll_step(&reference, theta_rad);
        } else {
            adaptive_pll_reset(&reference);
        }
        (void)fprintf(
            output_file,
            "%zu,%d,%u,%u,%.9g,%.9g,%.9g,%.9g,%" PRIu64 ",%u,"
            "%.9g,%.9g,%.9g\n",
            row,
            (int)candidate.status,
            candidate.accepted ? 1U : 0U,
            candidate.estimate.valid ? 1U : 0U,
            candidate.estimate.phi_rad,
            candidate.estimate.omega_rad_s,
            candidate.estimate.amplitude_rad,
            candidate.estimate.acquisition_elapsed_s,
            candidate.actual_interval_us,
            reference_output.valid ? 1U : 0U,
            reference_output.phi_rad,
            reference_output.omega_rad_s,
            reference_output.amplitude_rad
        );
        ++row;
    }

    const int input_error = ferror(input_file);
    const int output_error = ferror(output_file);
    (void)fclose(input_file);
    const int close_error = fclose(output_file);
    if (input_error != 0 || output_error != 0 || close_error != 0) {
        fprintf(stderr, "file I/O error during replay\n");
        return 2;
    }
    return 0;
}
