function reference_pipeline(inputFile, lookupFile, chartDir, outputFile)
% Offline chart composition; numerical outputs are not actuator commands.
assert(~isfile(outputFile), 'Refusing to overwrite an existing output.');
addpath(chartDir, '-begin');
cleanup = onCleanup(@() rmpath(chartDir));
data = readtable(inputFile);
required = {'time_s','theta_rad','target_deg','mode','stroke_mm', ...
    'regulator_enabled','protection_enabled','reset'};
assert(all(ismember(required, data.Properties.VariableNames)), 'Missing input columns.');
assert(height(data) > 0, 'Empty input sequence.');
assert(all(isfinite(data.time_s)) && all(isfinite(data.theta_rad)), ...
    'Only finite, recorded angle inputs are supported by this replay.');
assert(all(abs(diff(data.time_s)-0.005) < 1e-8), 'Expected a 5 ms sample grid.');
assert(all(ismember(data.mode,[0 3 5])), 'Unsupported reference mode.');
assert(all(ismember(data.regulator_enabled,[0 1])) && ...
    all(ismember(data.protection_enabled,[0 1])) && ...
    all(ismember(data.reset,[0 1])), 'Expected boolean configuration fields.');
assert(data.reset(1) == 1, 'First sample must initialize the chart instances.');
lookup = load(lookupFile, 'schedules');
lp3 = lookup.schedules.LP3;
lp5 = lookup.schedules.LP5;
assert(isequal(lp3.fundamentalAmplitude_rad, lp5.fundamentalAmplitude_rad));
assert(isequal(lp3.excitationAmplitude_mm, lp5.excitationAmplitude_mm));
Agrid = lp3.fundamentalAmplitude_rad;
Zgrid = lp3.excitationAmplitude_mm;
table3 = lp3.physicalCoefficients_mm;
table5 = lp5.physicalCoefficients_mm;

names = {'time_s','theta_rad','target_deg','mode','stroke_mm', ...
    'regulator_enabled','protection_enabled','reset', ...
    'phase_rad','frequency_rad_s','pll_valid','amplitude_rad','elapsed_s', ...
    'c1_mm','c3_mm','c5_mm','c7_mm','c9_mm','scheduler_clamped', ...
    'u1_real_m','u3_real_m','u5_real_m','u7_real_m','u9_real_m', ...
    'u1_imag_m','u3_imag_m','u5_imag_m','u7_imag_m','u9_imag_m', ...
    'scaling_gain','reg_error_rad','reg_requested','reg_gain', ...
    'combined_gain','raw_m','ramp','governed_mm','governor_lambda', ...
    'peak_stroke_mm','peak_speed_rad_s','peak_acceleration_m_s2', ...
    'fallback_feasible','protection_stop','protection_dwell_s'};
rows = zeros(height(data), numel(names));
Ts = 0.005;
rp = 6.366197723675814;
vmax = 20;
amax = 314.15926535897927;
tauA = 0.02;
tauR = 0.0001;
margin = 0.98;
rampTime = 1;
kp = 1 / deg2rad(15);
ki = 0;
rate = 1;
threshold = deg2rad(3);
confirmation = 1;
for k = 1:height(data)
    if data.reset(k)
        clear RefPLL RefRegulator RefGovernor RefProtection
    end
    theta = data.theta_rad(k);
    mode = data.mode(k);
    stroke = data.stroke_mm(k);
    [phi,omega,valid,amplitude,elapsed] = RefPLL(theta,Ts);
    [C,clamped] = RefScheduler(amplitude,stroke,mode,Agrid,Zgrid,table3,table5);
    [U,scale] = RefCompensationScaling(C,omega,valid,stroke,mode, ...
        rp,vmax,amax,tauA,tauR,margin);
    [err,requested,rho] = RefRegulator(amplitude,logical(data.regulator_enabled(k)), ...
        data.target_deg(k),kp,ki,rate,Ts,valid);
    combined = scale * rho;
    [raw,ramp] = RefWaveform(amplitude,phi,omega,valid,elapsed,U,combined, ...
        stroke,mode,rampTime);
    [cmd,lambda,pz,pv,pa,fallback] = RefGovernor(raw,stroke,mode, ...
        rp,vmax,amax,tauA,tauR,Ts,rampTime,margin);
    [stop,dwell] = RefProtection(theta,logical(data.protection_enabled(k)), ...
        threshold,Ts,confirmation);
    rows(k,:) = [data{k,required},phi,omega,valid,amplitude,elapsed, ...
        C,clamped,real(U),imag(U),scale,err,requested,rho,combined, ...
        raw,ramp,cmd,lambda,pz,pv,pa,fallback,stop,dwell];
end
fid = fopen(outputFile, 'w');
assert(fid >= 0, 'Cannot create reference output.');
fileCleanup = onCleanup(@() fclose(fid));
fprintf(fid, '%s\n', strjoin(names, ','));
formatString = [repmat('%.17g,', 1, numel(names)-1) '%.17g\n'];
fprintf(fid, formatString, rows');
fprintf('REFERENCE_PIPELINE rows=%d output=%s\n', height(data), outputFile);
end
