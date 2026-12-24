% The wrapper verifies the chart and creates a diagnostic-only instrumented copy.
here = fileparts(mfilename('fullpath'));
root = fileparts(fileparts(here));
chartDir = getenv('EXCITATION_SCALING_CHART_DIR');
assert(~isempty(chartDir), 'Run via run_matlab_reference.py.');
addpath(chartDir, '-begin');
cleanup = onCleanup(@() rmpath(chartDir));
assert(strcmp(which('Scaling_Instrumented'), fullfile(chartDir, 'Scaling_Instrumented.m')));
assert(strcmp(which('Actuator_Compensation_and_Excitation_Scaling'), ...
    fullfile(chartDir, 'Actuator_Compensation_and_Excitation_Scaling.m')));
T = readtable(fullfile(root, 'validation', 'actuator_compensation', 'matlab_reference.csv'));
assert(height(T) == 10192);
nominal = [6.366197723675814, 20, 314.15926535897927, 0.02, 0.0001, 0.98];
base = T(1,:);
base.origin = -2; base.mode = 5; base.amplitude_rad = 0;
base.stroke_mm = 7.5; base.frequency_rad_s = 5.5;
base.valid = 1; base.scheduler_clamped = 0;
base{1, {'c1','c3','c5','c7','c9'}} = [1 0 0 0 0];
base.tauA_s = nominal(4); base.tauR_s = nominal(5);
extra = T([],:);
caseRow = base; caseRow.source_row = 1;
caseRow{1, {'c1','c3','c5','c7','c9'}} = 0;
extra = [extra; caseRow]; %#ok<AGROW>
caseRow = base; caseRow.source_row = 2; caseRow.c1 = 1e-30;
extra = [extra; caseRow]; %#ok<AGROW>
caseRow = base; caseRow.source_row = 3;
caseRow.stroke_mm = double(single(1e-6)) + double(eps(single(1e-6)));
extra = [extra; caseRow]; %#ok<AGROW>
caseRow = base; caseRow.source_row = 4; caseRow.frequency_rad_s = 2 - 1e-8;
extra = [extra; caseRow]; %#ok<AGROW>
caseRow = base; caseRow.source_row = 5; caseRow.frequency_rad_s = 12 + 1e-7;
extra = [extra; caseRow]; %#ok<AGROW>
caseRow = base; caseRow.source_row = 6; caseRow.stroke_mm = 30 + 1e-7;
extra = [extra; caseRow]; %#ok<AGROW>
[~, ~, b, lim] = chart([20 0 0 0 0], 5.5, 7.5, 5, true, nominal);
tieStroke = 1000 * (b(3) * lim(2) / b(2) + 1e-9);
assert(tieStroke > 1e-6 && tieStroke < 30);
for k = -1:1
    caseRow = base; caseRow.source_row = 8 + k;
    caseRow.c1 = 20;
    caseRow.stroke_mm = tieStroke + k * 1e-6;
    extra = [extra; caseRow]; %#ok<AGROW>
end
[~, ~, b, lim] = chart([1 0 0 0 0], 5.5, 7.5, 5, true, nominal);
factor = min(nominal(6) * lim(b > 0) ./ b(b > 0));
for k = -1:1
    caseRow = base; caseRow.source_row = 11 + k;
    caseRow.c1 = factor * (1 + k * 1e-7);
    extra = [extra; caseRow]; %#ok<AGROW>
end
T = [T; extra];
names = {'origin','source_row','mode','amplitude_rad','stroke_mm', ...
    'frequency_rad_s','valid','scheduler_clamped','c1','c3','c5','c7','c9', ...
    'tauA_s','tauR_s','ure1','ure3','ure5','ure7','ure9', ...
    'uim1','uim3','uim5','uim7','uim9', ...
    'gain','b1','b2','b3','b4','lim1','lim2','lim3','lim4', ...
    'qgain','qb1','qb2','qb3','qb4','qlim1','qlim2','qlim3','qlim4'};
rows = zeros(height(T), numel(names));
for i = 1:height(T)
    c = T{i, {'c1','c3','c5','c7','c9'}};
    w = T.frequency_rad_s(i); z = T.stroke_mm(i); mode = T.mode(i);
    valid = T.valid(i) ~= 0;
    params = nominal; params(4:5) = [T.tauA_s(i), T.tauR_s(i)];
    [~, gain, b, lim] = chart(c, w, z, mode, valid, params);
    [uq, qgain, qb, qlim] = chart(double(single(c)), double(single(w)), ...
        double(single(z)), mode, valid, double(single(params)));
    rows(i, :) = [T.origin(i), T.source_row(i), mode, T.amplitude_rad(i), z, ...
        w, valid, T.scheduler_clamped(i), c, params(4:5), real(uq), imag(uq), ...
        gain, b, lim, qgain, qb, qlim];
end
writetable(array2table(rows, 'VariableNames', names), ...
    fullfile(here, 'matlab_reference.csv'));
fprintf('Wrote %d MATLAB chart cases, including %d synthetic boundary cases.\n', ...
    height(T), height(extra));
clear cleanup;

function [u, gain, b, lim] = chart(c, w, z, mode, valid, params)
[u, gain, b, lim] = Scaling_Instrumented(c, w, valid, z, mode, ...
    params(1), params(2), params(3), params(4), params(5), params(6));
[actualU, actualGain] = Actuator_Compensation_and_Excitation_Scaling( ...
    c, w, valid, z, mode, params(1), params(2), params(3), ...
    params(4), params(5), params(6));
assert(isequaln(u, actualU) && isequaln(gain, actualGain), ...
    'Instrumented and unchanged chart outputs differ.');
end
