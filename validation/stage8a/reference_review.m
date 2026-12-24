% The wrapper verifies every chart before extracting temporary copies.
here = fileparts(mfilename('fullpath'));
chartDir = getenv('STAGE8A_CHART_DIR');
assert(~isempty(chartDir));
addpath(chartDir,'-begin');
cleanup = onCleanup(@() rmpath(chartDir));
clear RegOriginal RegDeg RegRad RegFresh RegInvalid RegBypass LowReference WaveReference GovAdvance GovFreeze

% Each regulator is an independent chart instance, not a controller pipeline.
targets = [0.1,1,5,15,25,40,41,80,89,179.99];
roundtrip = rad2deg(deg2rad(targets));
unitInputError = max(abs(roundtrip-targets));
maxOutputError = 0; maxStateError = 0; branches = 0;
sequence = zeros(600,7);
ts = 0.005; kp = 1/deg2rad(15); ki = 0.25; rate = 1;
amplitude = deg2rad(39);
for k = 1:600
    if k <= 200, target = 40;
    elseif k <= 400, target = 41;
    else, target = 25; end
    [a,b,c,i,p] = RegDeg(amplitude,true,target,kp,ki,rate,ts,true);
    [aa,bb,cc,ii,pp] = RegRad(amplitude,true,rad2deg(deg2rad(target)),kp,ki,rate,ts,true);
    [ao,bo,co] = RegOriginal(amplitude,true,target,kp,ki,rate,ts,true);
    assert(isequaln([a,b,c],[ao,bo,co]), 'Instrumented reference output differs');
    maxOutputError = max(maxOutputError,max(abs([a-aa,b-bb,c-cc])));
    maxStateError = max(maxStateError,max(abs([i-ii,p-pp])));
    branches = branches + ((b == 0 || b == 1) ~= (bb == 0 || bb == 1));
    sequence(k,:) = [target,amplitude,a,b,c,i,p];
    if k == 201
        [~,freshRequested,freshRho,freshI] = RegFresh(amplitude,true,target,kp,ki,rate,ts,true);
        change = [b,c,i,freshRequested,freshRho,freshI];
    end
end
assert(maxOutputError < 1e-12 && maxStateError < 1e-12 && branches == 0);
assert(change(3) > change(6), 'The retained PI state did not differ from a fresh instance');
fid=fopen(fullfile(here,'target_sequence.csv'),'w');
assert(fid>=0,'Cannot write target sequence');
fprintf(fid,'target,amplitude,error,requested,rho,integral,previous\n');
fprintf(fid,'%.17g,%.17g,%.17g,%.17g,%.17g,%.17g,%.17g\n',sequence');
fclose(fid);

% Compare enabled-invalid and disabled-bypass separately.
RegInvalid(deg2rad(20),true,40,kp,ki,rate,ts,true);
RegBypass(deg2rad(20),true,40,kp,ki,rate,ts,true);
[ie,ir,io,ii,ip] = RegInvalid(0,true,40,kp,ki,rate,ts,false);
[be,br,bo,bi,bp] = RegBypass(0,false,40,kp,ki,rate,ts,false);
[~,~,recoverInvalid] = RegInvalid(deg2rad(20),true,40,kp,ki,rate,ts,true);
[~,~,recoverBypass] = RegBypass(deg2rad(20),true,40,kp,ki,rate,ts,true);
assert(isequal([ie,ir,io,ii,ip],[0,0,0,0,0]));
assert(isequal([be,br,bo,bi,bp],[0,1,1,0,1]));
assert(abs(recoverInvalid-0.005)<1e-15 && recoverBypass==1);

% Protection uses the instantaneous angle and has its own latch.
for k=1:50, [stopBefore,dwellBefore]=LowReference(0,true,deg2rad(3),ts,1); end
[stopInvalid,dwellInvalid]=LowReference(nan,true,deg2rad(3),ts,1);
assert(~stopBefore && dwellBefore>0 && ~stopInvalid && dwellInvalid==0);
for k=1:201, [stopLatched,~]=LowReference(0,true,deg2rad(3),ts,1); end
[stopAfterLatch,~]=LowReference(nan,true,deg2rad(3),ts,1);
assert(stopLatched && stopAfterLatch);

% Invalid PLL makes the reference waveform produce zero, not an unavailable flag.
U = complex([0.001 0 0 0 0]);
[raw,ramp] = WaveReference(0.3,1,5,false,0.2,U,1,7.5,5,1);
assert(raw==0 && ramp==0);

% Separately compare the reference governor stepping zero versus not being called.
args={7.5,5,6.366197723675814,20,314.15926535897927,0.02,0.0001,ts,1,0.98};
[c1,~,~,~,~,~,x1,p1]=GovAdvance(0.0004,args{:});
[c2,~,~,~,~,~,x2,p2]=GovFreeze(0.0004,args{:});
assert(isequaln([c1;x1(:);p1],[c2;x2(:);p2]));
for k=1:10, [~,~,~,~,~,~,xa,pa]=GovAdvance(0,args{:}); end
% GovFreeze is deliberately not called for the same ten intervals.
[ca,la,za,va,aa,fa,xar,par]=GovAdvance(0.0002,args{:});
[cf,lf,zf,vf,af,ff,xfr,pfr]=GovFreeze(0.0002,args{:});
assert(norm(xar-xfr)>0);
result=struct();
result.target=struct('samples',600,'unit_input_max_deg',unitInputError, ...
    'output_max',maxOutputError,'state_max',maxStateError,'saturation_branch_mismatches',branches, ...
    'at_change_retained_and_fresh',change);
result.regulator_lifecycle=struct('invalid_recovery_rho',recoverInvalid,'bypass_recovery_rho',recoverBypass);
result.protection_lifecycle=struct('dwell_before_invalid_s',dwellBefore, ...
    'dwell_after_invalid_s',dwellInvalid,'latched_after_invalid',logical(stopAfterLatch));
result.waveform_invalid=struct('raw_m',raw,'ramp',ramp);
result.governor=struct('zero_advance_state_before_recovery',[xa(:)' pa], ...
    'zero_advance_recovery',[ca,la,za,va,aa,double(fa),xar(:)',par], ...
    'frozen_recovery',[cf,lf,zf,vf,af,double(ff),xfr(:)',pfr]);
text=jsonencode(result,PrettyPrint=true);
fid=fopen(fullfile(here,'reference_metrics.json'),'w');
assert(fid>=0,'Cannot write reference metrics');
closer=onCleanup(@() fclose(fid));
fprintf(fid,'%s\n',text);
fprintf('%s\n',text);
clear closer cleanup;
