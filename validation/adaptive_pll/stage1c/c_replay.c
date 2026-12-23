#include "adaptive_pll.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CSV_LINE_CAPACITY 4096
#define CSV_FIELD_CAPACITY 32
#define GRID_TOLERANCE_S 1e-8

#if PLL_SINGLE_PRECISION
#define PRINT_REAL "%.9g"
#define PRECISION_LABEL "single"
#define PLL_COS_TEST(value) cosf(value)
#else
#define PRINT_REAL "%.17g"
#define PRECISION_LABEL "double"
#define PLL_COS_TEST(value) cos(value)
#endif

#define PLL_SAMPLE_TIME_TEST ((pll_real_t)0.005)
#define PLL_PI_TEST ((pll_real_t)3.14159265358979323846264338327950288)
#define PLL_MIN_OMEGA_TEST ((pll_real_t)2.0)
#define PLL_MAX_OMEGA_TEST ((pll_real_t)12.0)
#define PLL_MIN_AMPLITUDE_TEST (PLL_PI_TEST / (pll_real_t)180.0)
#define PLL_MAX_AMPLITUDE_TEST PLL_PI_TEST

static void strip_line_ending(char *line)
{
    size_t length = strlen(line);
    while (length > 0
           && (line[length - 1] == '\n' || line[length - 1] == '\r')) {
        line[--length] = '\0';
    }
}

static size_t split_fields(
    char *line,
    char *fields[CSV_FIELD_CAPACITY],
    size_t capacity
)
{
    size_t count = 0;
    char *cursor = line;

    while (cursor != NULL) {
        if (count == capacity) {
            return capacity + 1;
        }
        fields[count++] = cursor;
        char *separator = strchr(cursor, ',');
        if (separator == NULL) {
            cursor = NULL;
        } else {
            *separator = '\0';
            cursor = separator + 1;
        }
    }
    return count;
}

static bool parse_finite_double(const char *text, double *value)
{
    char *end = NULL;
    const double parsed = strtod(text, &end);
    if (end == text || end == NULL) {
        return false;
    }
    while (end != NULL && isspace((unsigned char)*end)) {
        ++end;
    }
    if (*end != '\0' || !isfinite(parsed)) {
        return false;
    }
    *value = parsed;
    return true;
}

static bool output_is_zero(adaptive_pll_output_t output)
{
    return !output.valid
           && output.phi_rad == (pll_real_t)0.0
           && output.omega_rad_s == (pll_real_t)0.0
           && output.amplitude_rad == (pll_real_t)0.0
           && output.acquisition_elapsed_s == (pll_real_t)0.0;
}

static bool outputs_are_equal(
    adaptive_pll_output_t left,
    adaptive_pll_output_t right
)
{
    return left.phi_rad == right.phi_rad
           && left.omega_rad_s == right.omega_rad_s
           && left.valid == right.valid
           && left.amplitude_rad == right.amplitude_rad
           && left.acquisition_elapsed_s == right.acquisition_elapsed_s;
}

static size_t run_sine(
    adaptive_pll_state_t *state,
    pll_real_t amplitude,
    pll_real_t omega,
    adaptive_pll_output_t *outputs,
    size_t sample_count
)
{
    size_t first_valid = sample_count;
    for (size_t index = 0; index < sample_count; ++index) {
        const pll_real_t time =
            (pll_real_t)index * PLL_SAMPLE_TIME_TEST;
        const pll_real_t theta =
            amplitude * PLL_COS_TEST(omega * time);
        outputs[index] = adaptive_pll_step(state, theta);
        if (outputs[index].valid && first_valid == sample_count) {
            first_valid = index;
        }
    }
    return first_valid;
}

static bool self_test_initialization(void)
{
    adaptive_pll_state_t state;
    adaptive_pll_reset(&state);
    return state.sample_count == (pll_real_t)0.0
           && !state.locked
           && output_is_zero(adaptive_pll_step(&state, (pll_real_t)0.0));
}

static bool self_test_acquisition_and_phase(void)
{
    adaptive_pll_state_t state;
    adaptive_pll_output_t outputs[800];
    adaptive_pll_reset(&state);

    const pll_real_t amplitude =
        PLL_PI_TEST * (pll_real_t)20.0 / (pll_real_t)180.0;
    const size_t first_valid = run_sine(
        &state,
        amplitude,
        (pll_real_t)5.5,
        outputs,
        sizeof(outputs) / sizeof(outputs[0])
    );

    return first_valid == 172
           && outputs[first_valid].valid
           && outputs[first_valid].acquisition_elapsed_s == (pll_real_t)0.0
           && outputs[799].phi_rad > (pll_real_t)2.0 * PLL_PI_TEST;
}

static bool self_test_reset_repeatability(void)
{
    adaptive_pll_state_t state;
    adaptive_pll_output_t first[800];
    adaptive_pll_output_t second[800];
    const pll_real_t amplitude =
        PLL_PI_TEST * (pll_real_t)20.0 / (pll_real_t)180.0;

    adaptive_pll_reset(&state);
    (void)run_sine(&state, amplitude, (pll_real_t)5.5, first, 800);
    adaptive_pll_reset(&state);
    (void)run_sine(&state, amplitude, (pll_real_t)5.5, second, 800);

    for (size_t index = 0; index < 800; ++index) {
        if (!outputs_are_equal(first[index], second[index])) {
            return false;
        }
    }
    return true;
}

static bool self_test_low_amplitude(void)
{
    adaptive_pll_state_t state;
    adaptive_pll_output_t output;
    adaptive_pll_reset(&state);
    const pll_real_t amplitude = PLL_MIN_AMPLITUDE_TEST / (pll_real_t)2.0;

    for (size_t index = 0; index < 1200; ++index) {
        const pll_real_t time = (pll_real_t)index * PLL_SAMPLE_TIME_TEST;
        const pll_real_t theta =
            amplitude * PLL_COS_TEST((pll_real_t)5.5 * time);
        output = adaptive_pll_step(&state, theta);
        if (output.valid || !output_is_zero(output)) {
            return false;
        }
    }
    return true;
}

static bool frequency_stays_out_of_range(pll_real_t frequency)
{
    adaptive_pll_state_t state;
    adaptive_pll_output_t output;
    adaptive_pll_reset(&state);
    const pll_real_t amplitude =
        PLL_PI_TEST * (pll_real_t)20.0 / (pll_real_t)180.0;

    for (size_t index = 0; index < 2400; ++index) {
        const pll_real_t time = (pll_real_t)index * PLL_SAMPLE_TIME_TEST;
        const pll_real_t theta =
            amplitude * PLL_COS_TEST(frequency * time);
        output = adaptive_pll_step(&state, theta);
        if (output.valid) {
            return false;
        }
    }
    return true;
}

static bool self_test_frequency_bounds(void)
{
    return frequency_stays_out_of_range((pll_real_t)1.0)
           && frequency_stays_out_of_range((pll_real_t)13.0);
}

static bool self_test_amplitude_bound(void)
{
    adaptive_pll_state_t state;
    adaptive_pll_output_t output;
    adaptive_pll_reset(&state);

    for (size_t index = 0; index < 800; ++index) {
        const pll_real_t time = (pll_real_t)index * PLL_SAMPLE_TIME_TEST;
        const pll_real_t theta =
            (pll_real_t)4.0 * PLL_COS_TEST((pll_real_t)5.5 * time);
        output = adaptive_pll_step(&state, theta);
        if (output.valid
            && (output.amplitude_rad > PLL_MAX_AMPLITUDE_TEST
                || output.amplitude_rad < PLL_MIN_AMPLITUDE_TEST)) {
            return false;
        }
    }
    return output.valid
           && output.amplitude_rad == PLL_MAX_AMPLITUDE_TEST;
}

static bool self_test_frequency_state_bounds(void)
{
    adaptive_pll_state_t state;
    adaptive_pll_output_t output;
    adaptive_pll_reset(&state);
    const pll_real_t amplitude =
        PLL_PI_TEST * (pll_real_t)20.0 / (pll_real_t)180.0;

    for (size_t index = 0; index < 1600; ++index) {
        const pll_real_t time = (pll_real_t)index * PLL_SAMPLE_TIME_TEST;
        const pll_real_t theta =
            amplitude * PLL_COS_TEST((pll_real_t)5.5 * time);
        output = adaptive_pll_step(&state, theta);
        if (output.valid
            && (output.omega_rad_s < PLL_MIN_OMEGA_TEST
                || output.omega_rad_s > PLL_MAX_OMEGA_TEST)) {
            return false;
        }
    }
    return output.valid;
}

static int run_self_tests(void)
{
    const struct {
        const char *name;
        bool (*run)(void);
    } tests[] = {
        {"initialization_and_preacquisition_zero", self_test_initialization},
        {"acquisition_and_unwrapped_phase", self_test_acquisition_and_phase},
        {"repeatable_reset", self_test_reset_repeatability},
        {"low_amplitude_no_acquisition", self_test_low_amplitude},
        {"out_of_range_frequency_rejected", self_test_frequency_bounds},
        {"amplitude_upper_bound", self_test_amplitude_bound},
        {"frequency_state_bounds", self_test_frequency_state_bounds},
    };
    size_t passed = 0;
    size_t failed = 0;

    for (size_t index = 0; index < sizeof(tests) / sizeof(tests[0]); ++index) {
        const bool success = tests[index].run();
        printf("%s %s\n", success ? "PASS" : "FAIL", tests[index].name);
        if (success) {
            ++passed;
        } else {
            ++failed;
        }
    }
    printf("C self-tests (%s): %zu passed, %zu failed\n",
           PRECISION_LABEL,
           passed,
           failed);
    return failed == 0 ? 0 : 1;
}

static int replay_csv(const char *input_path, const char *output_path)
{
    FILE *input = fopen(input_path, "r");
    if (input == NULL) {
        fprintf(stderr, "cannot open input: %s\n", input_path);
        return 2;
    }
    FILE *output = fopen(output_path, "w");
    if (output == NULL) {
        fprintf(stderr, "cannot open output: %s\n", output_path);
        (void)fclose(input);
        return 2;
    }

    char line[CSV_LINE_CAPACITY];
    if (fgets(line, sizeof(line), input) == NULL) {
        fprintf(stderr, "empty CSV: %s\n", input_path);
        (void)fclose(output);
        (void)fclose(input);
        return 2;
    }
    strip_line_ending(line);
    char *header_fields[CSV_FIELD_CAPACITY];
    const size_t header_count =
        split_fields(line, header_fields, CSV_FIELD_CAPACITY);
    if (header_count > CSV_FIELD_CAPACITY) {
        fprintf(stderr, "too many CSV columns: %s\n", input_path);
        (void)fclose(output);
        (void)fclose(input);
        return 2;
    }

    if ((unsigned char)header_fields[0][0] == 0xEF
        && (unsigned char)header_fields[0][1] == 0xBB
        && (unsigned char)header_fields[0][2] == 0xBF) {
        const size_t remaining = strlen(header_fields[0] + 3);
        memmove(header_fields[0], header_fields[0] + 3, remaining + 1);
    }

    size_t time_column = header_count;
    size_t theta_column = header_count;
    for (size_t index = 0; index < header_count; ++index) {
        if (strcmp(header_fields[index], "Time_s") == 0) {
            time_column = index;
        } else if (strcmp(header_fields[index], "Theta_rad") == 0) {
            theta_column = index;
        }
    }
    if (time_column == header_count || theta_column == header_count) {
        fprintf(stderr, "required Time_s/Theta_rad columns missing: %s\n",
                input_path);
        (void)fclose(output);
        (void)fclose(input);
        return 2;
    }

    (void)fprintf(
        output,
        "sample_index,time_s,theta_input_rad,theta_used_rad,phi_rad,"
        "omega_rad_s,valid,amplitude_rad,acquisition_elapsed_s\n"
    );

    adaptive_pll_state_t state;
    adaptive_pll_reset(&state);
    size_t sample_index = 0;
    size_t line_number = 1;
    while (fgets(line, sizeof(line), input) != NULL) {
        ++line_number;
        strip_line_ending(line);
        char *fields[CSV_FIELD_CAPACITY];
        const size_t field_count =
            split_fields(line, fields, CSV_FIELD_CAPACITY);
        if (field_count != header_count) {
            fprintf(stderr, "CSV field count mismatch at line %zu\n",
                    line_number);
            (void)fclose(output);
            (void)fclose(input);
            return 2;
        }

        double time_s = 0.0;
        double theta_input = 0.0;
        if (!parse_finite_double(fields[time_column], &time_s)
            || !parse_finite_double(fields[theta_column], &theta_input)) {
            fprintf(stderr, "nonfinite or invalid input at line %zu\n",
                    line_number);
            (void)fclose(output);
            (void)fclose(input);
            return 2;
        }

        const double expected_time =
            (double)sample_index * 0.005;
        if (fabs(time_s - expected_time) > GRID_TOLERANCE_S) {
            fprintf(stderr,
                    "off-grid timestamp at sample %zu: %.17g (expected %.17g)\n",
                    sample_index,
                    time_s,
                    expected_time);
            (void)fclose(output);
            (void)fclose(input);
            return 2;
        }

        const pll_real_t theta_used = (pll_real_t)theta_input;
        const adaptive_pll_output_t estimate =
            adaptive_pll_step(&state, theta_used);
        (void)fprintf(
            output,
            "%zu,%.17g,%.17g," PRINT_REAL "," PRINT_REAL "," PRINT_REAL
            ",%d," PRINT_REAL "," PRINT_REAL "\n",
            sample_index,
            time_s,
            theta_input,
            (double)theta_used,
            (double)estimate.phi_rad,
            (double)estimate.omega_rad_s,
            estimate.valid ? 1 : 0,
            (double)estimate.amplitude_rad,
            (double)estimate.acquisition_elapsed_s
        );
        ++sample_index;
    }

    const bool success = !ferror(input) && !ferror(output);
    if (fclose(input) != 0 || fclose(output) != 0 || !success) {
        fprintf(stderr, "I/O failure during replay: %s\n", input_path);
        return 2;
    }
    return 0;
}

int main(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "--self-test") == 0) {
        return run_self_tests();
    }
    if (argc != 3) {
        fprintf(stderr,
                "usage: %s --self-test | <input-samples.csv> <output.csv>\n",
                argv[0]);
        return 2;
    }
    return replay_csv(argv[1], argv[2]);
}
