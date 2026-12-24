% Offline chart-equation evaluation using archived scheduler and simulation inputs.
here = fileparts(mfilename('fullpath'));
root = fileparts(fileparts(here));
thesis = fullfile(root, '..', '..', 'Thesis');
chartDir = getenv('ACTUATOR_COMPENSATION_CHART_DIR');
assert(~isempty(chartDir), 'Run this generator via run_matlab_reference.py.');
chartPath = fullfile(chartDir, 'Actuator_Compensation_and_Excitation_Scaling.m');
addpath(chartDir, '-begin');
referenceCleanup = onCleanup(@() rmpath(chartDir));
assert(strcmp(which('Actuator_Compensation_and_Excitation_Scaling'), chartPath));
schedule = readtable(fullfile(root, 'validation', 'fourier_scheduler', ...
    'matlab_interp2_reference.csv'));
resultDir = fullfile(thesis, '03_MATLAB', 'Validation', 'Results', ...
    'PracticalFourierSimscape_20261212_224026_219');
files = dir(fullfile(resultDir, '*_samples.csv'));
[~, order] = sort({files.name});
files = files(order);
assert(numel(files) == 16, 'Expected the 16 archived simulation cases.');

% Columns: origin, source row, mode, amplitude, stroke, frequency, valid,
% scheduler clamped, five input coefficients, four five-element reference
% arrays (double and float-input real/imaginary), and both time constants.
nSchedule = height(schedule);
frequencies = [2, 2 + 2^-22, 5.5, 12 - 2^-20, 12];
tauAs = [1 2.5 5 10 15 20 30 40] / 1000;
tauRs = [0.025 0.05 0.1 0.2 0.5] / 1000;
nVariations = numel(tauAs) * numel(tauRs) * 2 * 2 * 3;
rows = zeros(nSchedule * numel(frequencies) + numel(files) * 7 + nVariations, 35);
rows(:, 34) = 0.02;
rows(:, 35) = 0.0001;
count = 0;
for k = 1:numel(frequencies)
    idx = count + (1:nSchedule);
    rows(idx, 1) = 0;
    rows(idx, 2) = (1:nSchedule)';
    rows(idx, 3) = schedule.mode;
    rows(idx, 4) = schedule.amplitude_rad;
    rows(idx, 5) = schedule.stroke_mm;
    rows(idx, 6) = frequencies(k);
    rows(idx, 7) = 1;
    rows(idx, 8) = schedule.clamped;
    rows(idx, 9:13) = schedule{:, {'c1', 'c3', 'c5', 'c7', 'c9'}};
    count = count + nSchedule;
end
for mode = [3 5]
    for z = [7.5 20]
        candidates = find(schedule.mode == mode & schedule.stroke_mm == z);
        assert(~isempty(candidates), 'Scheduler fixture lacks a variation input.');
        [~, closest] = min(abs(schedule.amplitude_rad(candidates) - 0.8));
        sourceRow = candidates(closest);
        for tauA = tauAs
            for tauR = tauRs
                for w = [2 5.5 12]
                    count = count + 1;
                    rows(count, 1:8) = [-1, sourceRow, mode, ...
                        schedule.amplitude_rad(sourceRow), z, w, 1, ...
                        schedule.clamped(sourceRow)];
                    rows(count, 9:13) = schedule{sourceRow, {'c1', 'c3', 'c5', 'c7', 'c9'}};
                    rows(count, 34:35) = [tauA tauR];
                end
            end
        end
    end
end
sourceNames = strings(numel(files), 1);
for k = 1:numel(files)
    sourceNames(k) = string(files(k).name);
    match = regexp(files(k).name, '^L[12]_LP([35])_Z(7\.5|20)_(clean|combined)_samples\.csv$', ...
        'tokens', 'once');
    assert(~isempty(match), 'Unexpected archived simulation filename.');
    archived = readtable(fullfile(resultDir, files(k).name));
    validRows = find(archived.Valid ~= 0);
    assert(~isempty(validRows), 'Archived case contains no valid samples.');
    selected = [1; validRows(round(linspace(1, numel(validRows), 6)))];
    for j = 1:numel(selected)
        i = selected(j);
        count = count + 1;
        rows(count, 1:8) = [k, i, str2double(match{1}), archived.Amplitude_rad(i), ...
            str2double(match{2}), archived.Frequency_rad_s(i), ...
            archived.Valid(i), archived.ScheduleClamped(i)];
        rows(count, 9:13) = archived{i, {'c1_mm', 'c3_mm', 'c5_mm', 'c7_mm', 'c9_mm'}};
    end
end
assert(count == size(rows, 1));

for i = 1:count
    c = rows(i, 9:13);
    w = rows(i, 6);
    z = rows(i, 5);
    mode = rows(i, 3);
    valid = rows(i, 7) ~= 0;
    tauA = rows(i, 34);
    tauR = rows(i, 35);
    u = referenceCompensation(c, w, z, mode, valid, tauA, tauR);
    uq = referenceCompensation(double(single(c)), double(single(w)), ...
        double(single(z)), mode, valid, double(single(tauA)), double(single(tauR)));
    rows(i, 14:18) = real(u);
    rows(i, 19:23) = imag(u);
    rows(i, 24:28) = real(uq);
    rows(i, 29:33) = imag(uq);
end
names = {'origin', 'source_row', 'mode', 'amplitude_rad', 'stroke_mm', ...
    'frequency_rad_s', 'valid', 'scheduler_clamped', ...
    'c1', 'c3', 'c5', 'c7', 'c9', ...
    're1', 're3', 're5', 're7', 're9', ...
    'im1', 'im3', 'im5', 'im7', 'im9', ...
    'qre1', 'qre3', 'qre5', 'qre7', 'qre9', ...
    'qim1', 'qim3', 'qim5', 'qim7', 'qim9', 'tauA_s', 'tauR_s'};
writetable(array2table(rows, 'VariableNames', names), ...
    fullfile(here, 'matlab_reference.csv'));
writetable(table((1:numel(files))', sourceNames, ...
    'VariableNames', {'origin', 'filename'}), ...
    fullfile(here, 'matlab_reference_sources.csv'));
fprintf('Wrote %d MATLAB cases (%d archived rows, %d time-constant variations).\n', ...
    count, numel(files) * 7, nVariations);
clear referenceCleanup;

function u = referenceCompensation(c, w, z, mode, valid, tauA, tauR)
[u, ~] = Actuator_Compensation_and_Excitation_Scaling(c, w, valid, z, mode, ...
    6.366197723675814, 20, 314.15926535897927, tauA, tauR, 0.98);
end
