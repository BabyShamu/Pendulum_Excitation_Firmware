% Charts are extracted and hash checked by the Python wrapper.
here = fileparts(mfilename('fullpath'));
chartDir = getenv('AMPLITUDE_CHART_DIR');
assert(~isempty(chartDir));
addpath(chartDir, '-begin');
cleanup = onCleanup(@() rmpath(chartDir));
root = fileparts(fileparts(here));
archive = fullfile(fileparts(fileparts(root)), 'Thesis', '03_MATLAB', ...
    'Validation', 'Results');
paths = {'AmplitudeRegulation_P_20261223_124450_228', ...
         'AmplitudeRegulation_PI_20261223_125633_620'};
R = zeros(0, 18);
maxGainError = 0;
for seq = 1:4
    clear Amplitude_Regulator Diagnostic_Amplitude_Regulator
    if seq <= 2
        T = load(fullfile(archive, paths{seq}, 'Trace.mat'));
        if seq == 1, cfg = T.cfgP; else, cfg = T.cfg; end
        n = numel(T.S.Amplitude_Error_rad.y);
    elseif seq == 3
        n = 1200;
    else
        n = 200;
    end
    for k = 1:n
        if seq <= 2
            valid = T.S.PLL_Valid.y(k) > 0.5;
            a = deg2rad(40) - T.S.Amplitude_Error_rad.y(k);
            enabled = true; target = 40; kp = cfg.Kp; ki = cfg.Ki;
            rate = cfg.RateLimit; ts = cfg.Ts;
            logged = [T.S.Amplitude_Error_rad.y(k), ...
                T.S.Amplitude_Regulation_Requested.y(k), ...
                T.S.Amplitude_Regulation_Factor.y(k)];
            kappa = T.S.Practical_Kappa.y(k);
            gain = T.S.Practical_Effective_Gain.y(k);
        else
            valid = true; enabled = true; target = 40;
            kp = 1/deg2rad(15); ki = 0.25; rate = 1; ts = 0.005;
            logged = [nan nan nan];
            kappa = nan; gain = nan;
            if seq == 3
                a = deg2rad(20 + 30*sin(k/110));
                a = max(0,a);
                if k >= 301 && k <= 350, valid = false; end
                if k >= 601 && k <= 800, target = 25; end
                if k >= 1001, a = deg2rad(60); end
            else
                a = deg2rad(20);
                if k <= 20, enabled = false; end
                if k >= 81 && k <= 90, a = nan; end
                if k >= 121 && k <= 130, ki = 0; end
                if k >= 151 && k <= 160, a = -1; end
            end
        end
        [err, req, rho] = Amplitude_Regulator(a,enabled,target,kp,ki,rate,ts,valid);
        [e2, r2, p2, integral, previous] = Diagnostic_Amplitude_Regulator(a,enabled,target,kp,ki,rate,ts,valid);
        assert(isequaln([err req rho], [e2 r2 p2]), 'Instrumented regulator mismatch');
        R(end+1,:) = [seq,k,a,enabled,target,kp,ki,rate,ts,valid,err,req,rho,integral,previous,logged(3),kappa,gain]; %#ok<SAGROW>
        if seq <= 2
            assert(max(abs([err req rho]-logged)) < 1e-10, ...
                'Archived mismatch at sequence %d sample %d',seq,k);
            maxGainError = max(maxGainError,abs(rho*kappa-gain));
        end
    end
end
writeFixture(fullfile(here,'matlab_reference.csv'), R, ...
    'sequence,step,a,enabled,target,kp,ki,rate,ts,valid,error,requested,rho,integral,previous,logged_rho,kappa,gain');
assert(maxGainError < 1e-10, 'Archived effective gain mismatch');

L = zeros(0,11);
for seq = 1:5
    clear Low_Amplitude_Protection Diagnostic_Low_Amplitude_Protection
    for k = 1:450
        enable = true; threshold = deg2rad(3); ts = 0.005; confirmation = 1;
        switch seq
            case 1
                theta = 0;
            case 2
                theta = threshold;
                if k == 150, theta = threshold + eps(threshold); end
            case 3
                theta = 0;
                if k == 150, theta = nan; end
                if k == 360, enable = false; end
            case 4
                theta = 0;
                if k == 1, confirmation = 0; end
                if k == 2, theta = 1; end
                if k == 4, enable = false; end
            otherwise
                theta = threshold + (-1)^k * eps(threshold);
                confirmation = 0.0125;
        end
        [stop, duration] = Low_Amplitude_Protection(theta,enable,threshold,ts,confirmation);
        [s2, d2, nLow, tripped] = Diagnostic_Low_Amplitude_Protection(theta,enable,threshold,ts,confirmation);
        assert(isequaln([double(stop) duration], [double(s2) d2]), 'Instrumented protection mismatch');
        L(end+1,:) = [seq,k,theta,enable,threshold,ts,confirmation,double(stop),duration,nLow,double(tripped)]; %#ok<SAGROW>
    end
end
writeFixture(fullfile(here,'protection_reference.csv'), L, ...
    'sequence,step,theta,enabled,threshold,ts,confirmation,stop,duration,samples,tripped');
invalidReg = [0.2 0 3.8 0.25 1 0.005 1 1; ...
              0.2 -1 3.8 0.25 1 0.005 1 1; ...
              0.2 nan 3.8 0.25 1 0.005 1 1; ...
              0.2 40 -1 0.25 1 0.005 1 1; ...
              0.2 40 3.8 -1 1 0.005 1 1; ...
              0.2 40 3.8 0.25 0 0.005 1 1; ...
              0.2 40 3.8 0.25 1 0 1 1; ...
              0.2 0 3.8 0.25 1 0.005 0 0];
V = zeros(size(invalidReg,1),9);
for k = 1:size(invalidReg,1)
    clear Amplitude_Regulator
    p = invalidReg(k,:);
    status = 0;
    try
        Amplitude_Regulator(p(1),logical(p(7)),p(2),p(3),p(4),p(5),p(6),logical(p(8)));
    catch ME
        if ~strcmp(ME.identifier,'MATLAB:assertion:failed') || ...
                ~strcmp(ME.stack(1).file,fullfile(chartDir,'Amplitude_Regulator.m'))
            rethrow(ME);
        end
        status = 1;
    end
    V(k,:) = [p status];
end
writeFixture(fullfile(here,'invalid_regulator_reference.csv'),V, ...
    'a,target,kp,ki,rate,ts,enabled,valid,asserted');
invalidLow = [0 0 0.005 1 1; 0 nan 0.005 1 1; 0 0.1 0 -1 1; ...
              0 0.1 0.005 -1 1; 0 0 0.005 1 0];
V = zeros(size(invalidLow,1),6);
for k = 1:size(invalidLow,1)
    clear Low_Amplitude_Protection
    p = invalidLow(k,:);
    status = 0;
    try
        Low_Amplitude_Protection(p(1),logical(p(5)),p(2),p(3),p(4));
    catch ME
        if ~strcmp(ME.identifier,'MATLAB:assertion:failed') || ...
                ~strcmp(ME.stack(1).file,fullfile(chartDir,'Low_Amplitude_Protection.m'))
            rethrow(ME);
        end
        status = 1;
    end
    V(k,:) = [p status];
end
writeFixture(fullfile(here,'invalid_protection_reference.csv'),V, ...
    'theta,threshold,ts,confirmation,enabled,asserted');
fprintf('Generated %d regulator samples and %d protection samples.\n',size(R,1),size(L,1));
fprintf('Archived effective gain maximum absolute error: %.17g\n',maxGainError);
clear cleanup;

function writeFixture(path, rows, header)
fid = fopen(path, 'w');
assert(fid >= 0, 'Cannot write fixture: %s',path);
closer = onCleanup(@() fclose(fid));
fprintf(fid, '%s\n', header);
format = [repmat('%.17g,',1,size(rows,2)-1) '%.17g\n'];
fprintf(fid, format, rows');
clear closer;
end
