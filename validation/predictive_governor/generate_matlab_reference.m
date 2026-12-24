% The wrapper verifies the chart and creates temporary diagnostic copies.
here = fileparts(mfilename('fullpath'));
root = fileparts(fileparts(here));
chartDir = getenv('PREDICTIVE_GOVERNOR_CHART_DIR');
assert(~isempty(chartDir), 'Run via run_matlab_reference.py.');
addpath(chartDir, '-begin');
cleanup = onCleanup(@() rmpath(chartDir));
assert(strcmp(which('Reference_Governor'), fullfile(chartDir, 'Reference_Governor.m')));
archive = fullfile(fileparts(fileparts(root)), 'Thesis', '03_MATLAB', ...
    'Validation', 'Results', 'PracticalFourierSimscape_20261212_224026_219');
files = {'L1_LP3_Z7.5_clean_samples.csv','L1_LP3_Z20_clean_samples.csv', ...
    'L1_LP5_Z7.5_clean_samples.csv','L1_LP5_Z20_clean_samples.csv'};
params = [7.5, 5, 6.366197723675814, 20, 314.15926535897927, ...
    0.02, 0.0001, 0.005, 1, 0.98];
rows = zeros(0, 41);
for seq = 1:5
    clear Reference_Governor Diagnostic_Governor Quantized_Governor
    state = zeros(1,4); qstate = state;
    if seq <= 4
        A = readtable(fullfile(archive, files{seq}));
        assert(height(A) >= 600);
        count = 600;
        if contains(files{seq}, 'LP3'), mode = 3; else, mode = 5; end
        if contains(files{seq}, 'Z7.5'), z = 7.5; else, z = 20; end
    else
        count = 10;
    end
    for k = 1:count
        p = params;
        archived = nan(1,6);
        if seq <= 4
            p(1:2) = [z, mode];
            raw = A.RawCommand_mm(k)/1000;
            archived = [A.GovernedCommand_mm(k), A.GovernorLambda(k), ...
                A.PredictedStroke_mm(k), A.PredictedMotorSpeed_rad_s(k), ...
                A.PredictedAcceleration_m_s2(k), A.FallbackFeasible(k)];
        else
            raw = 0;
            switch k
                case 1, p(2) = 0;
                case 2, p(1) = 0;
                case 3, p(2) = 2;
                case 4, p(1) = 30 + 1e-7;
                case 5, raw = 0.005;
                case 6, p(1) = 0;
                case 7, p(1) = 0.0001;
                case 8, p(6) = 1.1;
                case 9, p(2) = 0;
                case 10, p(1) = 0;
            end
        end
        [status, output, state] = actual(raw, p, state);
        [qstatus, qoutput, qstate] = quantized(double(single(raw)), ...
            double(single(p)), qstate);
        if seq <= 4
            assert(status == 0 && qstatus == 0, 'Archived sequence assertion at %d:%d', seq, k);
        else
            assert(status == ismember(k,[3 4 6 7 8]), 'Unexpected original assertion at %d', k);
            assert(qstatus == ismember(k,[3 6 7 8]), 'Unexpected narrowed assertion at %d', k);
        end
        rows(end+1,:) = [seq,k,raw,p,status,output,state,qstatus,qoutput,qstate,archived]; %#ok<SAGROW>
    end
end
% Isolated nominal acceleration, synthetic speed, and synthetic stroke/command
% transitions. Every probe is preceded by a recorded disabled-mode reset.
for seq = 6:8
    clear Reference_Governor Diagnostic_Governor Quantized_Governor
    p = params;
    if seq == 7
        p(1) = 30; p(4) = 1; p(5) = 1e6;
    elseif seq == 8
        p(4) = 1000; p(5) = 1e6;
    end
    threshold = find_transition(p);
    state = zeros(1,4); qstate = state;
    deltas = [-1e-9, -1e-12, 0, 1e-12, 1e-9];
    for k = 1:10
        pp = p; raw = 0;
        if mod(k,2) == 1
            pp(2) = 0;
        else
            raw = threshold + deltas(k/2);
        end
        [status, output, state] = actual(raw, pp, state);
        [qstatus, qoutput, qstate] = quantized(double(single(raw)), ...
            double(single(pp)), qstate);
        assert(status == 0 && qstatus == 0, 'Boundary reference assertion %d:%d', seq, k);
        rows(end+1,:) = [seq,k,raw,pp,status,output,state,qstatus,qoutput,qstate,nan(1,6)]; %#ok<SAGROW>
    end
end
names = {'sequence','step','raw','stroke','mode','radius','speed_limit','accel_limit', ...
    'tau_a','tau_r','sample_time','ramp_time','margin','status', ...
    'command','lambda','peak_z','peak_v','peak_a','fallback', ...
    'state_z','state_v','state_r','state_prev','qstatus', ...
    'qcommand','qlambda','qpeak_z','qpeak_v','qpeak_a','qfallback', ...
    'qstate_z','qstate_v','qstate_r','qstate_prev', ...
    'archive_command','archive_lambda','archive_peak_z','archive_peak_v', ...
    'archive_peak_a','archive_fallback'};
writetable(array2table(rows, 'VariableNames', names), ...
    fullfile(here, 'matlab_reference.csv'));
fprintf('Wrote %d stateful MATLAB governor samples across 8 sequences.\n', size(rows,1));
clear cleanup;

function [status, out, state] = actual(raw, p, state)
try
    [a,b,c,d,e,f] = Reference_Governor(raw,p(1),p(2),p(3),p(4),p(5),p(6),p(7),p(8),p(9),p(10));
    ok = true;
catch ME
    if ~is_chart_assertion(ME, 'Reference_Governor'), rethrow(ME); end
    ok = false;
end
try
    [aa,bb,cc,dd,ee,ff,x,prev] = Diagnostic_Governor(raw,p(1),p(2),p(3),p(4),p(5),p(6),p(7),p(8),p(9),p(10));
    dok = true;
catch ME
    if ~is_chart_assertion(ME, 'Diagnostic_Governor'), rethrow(ME); end
    dok = false;
end
assert(ok == dok, 'Instrumented chart assertion mismatch.');
if ok
    out = [a,b,c,d,e,double(f)];
    assert(isequaln(out,[aa,bb,cc,dd,ee,double(ff)]), 'Instrumented chart output mismatch.');
    state = [x(:)',prev]; status = 0;
else
    out = nan(1,6); status = 1;
end
end

function [status, out, state] = quantized(raw, p, state)
try
    [a,b,c,d,e,f,x,prev] = Quantized_Governor(raw,p(1),p(2),p(3),p(4),p(5),p(6),p(7),p(8),p(9),p(10));
    out = [a,b,c,d,e,double(f)]; state = [x(:)',prev]; status = 0;
catch ME
    if ~is_chart_assertion(ME, 'Quantized_Governor'), rethrow(ME); end
    out = nan(1,6); status = 1;
end
end

function yes = is_chart_assertion(ME, chart)
custom = {'Previous held command infeasible: stop simulation', ...
          'Governor selected infeasible command', 'Invalid actuator rates/horizon'};
assertion = strcmp(ME.identifier, 'MATLAB:assertion:failed') || ...
    (isempty(ME.identifier) && any(strcmp(ME.message, custom)));
yes = assertion && ~isempty(ME.stack) && ...
    strcmp(ME.stack(1).file, fullfile(getenv('PREDICTIVE_GOVERNOR_CHART_DIR'), [chart '.m']));
end

function boundary = find_transition(p)
lo = 0; hi = 2*p(1)/1000;
for j = 1:42
    clear Reference_Governor
    mid = (lo+hi)/2;
    [~,lambda] = Reference_Governor(mid,p(1),p(2),p(3),p(4),p(5),p(6),p(7),p(8),p(9),p(10));
    if lambda == 1, lo = mid; else, hi = mid; end
end
boundary = lo;
clear Reference_Governor
end
