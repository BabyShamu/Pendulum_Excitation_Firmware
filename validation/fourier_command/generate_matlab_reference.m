% The Python wrapper extracts and verifies the unchanged model chart.
here = fileparts(mfilename('fullpath'));
root = fileparts(fileparts(here));
chartDir = getenv('FOURIER_COMMAND_CHART_DIR');
assert(~isempty(chartDir), 'Run via run_matlab_reference.py.');
addpath(chartDir, '-begin');
cleanup = onCleanup(@() rmpath(chartDir));
assert(strcmp(which('Fourier_Command_Generator'), ...
    fullfile(chartDir, 'Fourier_Command_Generator.m')));

T = readtable(fullfile(root, 'validation', 'excitation_scaling', 'matlab_reference.csv'));
assert(height(T) == 10204);
rows = zeros(0, 27);
for i = 1:height(T)
    phase = mod(i * 0.7548776662466927, 160) - 80;
    elapsed = mod(i, 151) / 100;
    u = T{i, {'ure1','ure3','ure5','ure7','ure9'}} + ...
        1i * T{i, {'uim1','uim3','uim5','uim7','uim9'}};
    rows(end+1,:) = entry(0, i, T.mode(i), T.amplitude_rad(i), phase, ...
        T.frequency_rad_s(i), T.valid(i), elapsed, T.stroke_mm(i), 1, ...
        T.gain(i), T.qgain(i), u, NaN); %#ok<SAGROW>
end

archive = fullfile(fileparts(fileparts(root)), 'Thesis', '03_MATLAB', ...
    'Validation', 'Results', 'PracticalFourierSimscape_20261212_224026_219');
files = dir(fullfile(archive, '*_samples.csv'));
assert(numel(files) == 16);
for k = 1:numel(files)
    A = readtable(fullfile(archive, files(k).name));
    firstValid = find(A.Valid ~= 0, 1);
    assert(~isempty(firstValid));
    acquisition = A.Time_s(firstValid);
    if contains(files(k).name, 'LP3'), mode = 3; else, mode = 5; end
    if contains(files(k).name, 'Z7.5'), z = 7.5; else, z = 20; end
    indices = unique([1; firstValid; (1:20:height(A))'; height(A)]);
    for j = indices'
        c = A{j, {'c1_mm','c3_mm','c5_mm','c7_mm','c9_mm'}} / 1000;
        om = 2 * A.Frequency_rad_s(j) * [1 3 5 7 9];
        u = c .* (1 + 1i * om * 0.02).^2 .* (1 + 1i * om * 0.0001);
        elapsed = max(0, A.Time_s(j) - acquisition);
        rows(end+1,:) = entry(k, j, mode, A.Amplitude_rad(j), A.Phase_rad(j), ...
            A.Frequency_rad_s(j), A.Valid(j), elapsed, z, 1, ...
            A.Scale(j), A.Scale(j), u, A.RawCommand_mm(j)/1000); %#ok<SAGROW>
    end
end

% Paired periods, ramp endpoints, large unwrapped phases and narrowing gates.
phases = [0, pi, -pi, pi-1e-7, pi+1e-7, 1e3+0.123456, 1e5+0.123456, 1e7+0.123456, ...
    0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4];
times = [ones(1,8), -1, 0, 1e-8, 1-1e-7, 1, 1+1e-7, 0.5, 0.5];
for k = 1:numel(phases)
    w = 5.5; z = 7.5;
    if k == 15, w = 2 - 1e-8; end
    if k == 16, w = 12 + 1e-7; end
    u = [0.004+0.001i, -0.002+0.0003i, 0.001-0.0002i, ...
        0.0005+0.0004i, -0.0001+0.0001i];
    rows(end+1,:) = entry(-1, k, 5, 0.5, phases(k), w, 1, times(k), ...
        z, 1, 0.8, 0.8, u, NaN); %#ok<SAGROW>
end

names = {'source','source_row','mode','amplitude','phase','frequency','valid', ...
    'elapsed','stroke','ramp_time','gain','qgain', ...
    're1','re3','re5','re7','re9','im1','im3','im5','im7','im9', ...
    'raw','ramp','qraw','qramp','archive_raw'};
writetable(array2table(rows, 'VariableNames', names), ...
    fullfile(here, 'matlab_reference.csv'));
fprintf('Wrote %d MATLAB waveform chart cases.\n', size(rows,1));
clear cleanup;

function row = entry(source, index, mode, a, phi, w, valid, elapsed, z, rt, gain, qgain, u, archived)
[raw,ramp] = Fourier_Command_Generator(a,phi,w,logical(valid),elapsed,u,gain,z,mode,rt);
uq = double(single(real(u))) + 1i*double(single(imag(u)));
[qraw,qramp] = Fourier_Command_Generator(double(single(a)),double(single(phi)), ...
    double(single(w)),logical(valid),double(single(elapsed)),uq,double(single(qgain)), ...
    double(single(z)),mode,double(single(rt)));
row = [source,index,mode,a,phi,w,valid,elapsed,z,rt,gain,qgain,real(u),imag(u), ...
    raw,ramp,qraw,qramp,archived];
end
