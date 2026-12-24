function timing_isolated(modelFile, dictionaryFile, scratchDir, outputFile)
% Compile an isolated copy of the active PLL subsystem with synthetic input.
assert(~isfolder(scratchDir), 'Scratch directory already exists: %s', scratchDir);
mkdir(scratchDir);
[~, modelName, modelExt] = fileparts(modelFile);
[~, dictionaryName, dictionaryExt] = fileparts(dictionaryFile);
copyfile(modelFile, fullfile(scratchDir, [modelName modelExt]));
copyfile(dictionaryFile, fullfile(scratchDir, [dictionaryName dictionaryExt]));
addpath(scratchDir);
Simulink.fileGenControl('set', 'CacheFolder', fullfile(scratchDir, 'cache'), ...
    'CodeGenFolder', fullfile(scratchDir, 'codegen'), 'createDir', true);
load_system(fullfile(scratchDir, [modelName modelExt]));
assert(strcmp(get_param(modelName, 'DataDictionary'), [dictionaryName dictionaryExt]), ...
    'Unexpected source dictionary binding.');
source = Simulink.ID.getFullName(sprintf('%s:1151', modelName));
isolated = 'stage8b_v2_isolated_pll';
new_system(isolated);
Simulink.BlockDiagram.deleteContents(isolated);
Simulink.SubSystem.copyContentsToBlockDiagram(source, isolated);
set_param(isolated, 'DataDictionary', [dictionaryName dictionaryExt]);
cleanup = onCleanup(@() close_copies(isolated, modelName));

holdBlock = [isolated '/Angle Sampling'];
delayBlock = [isolated '/Unit Delay'];
pllBlock = [isolated '/Adaptive PLL'];
assert(strcmp(get_param(delayBlock, 'Commented'), 'through'), ...
    'The copied delay is not commented through.');
holdPorts = get_param(holdBlock, 'PortHandles');
delete_line(get_param(holdPorts.Inport(1), 'Line'));
delete_block([isolated '/theta_rad']);
outputPorts = get_param([isolated '/PLL_State'], 'PortHandles');
delete_line(get_param(outputPorts.Inport(1), 'Line'));
delete_block([isolated '/PLL_State']);
add_block('simulink/Sinks/Terminator', [isolated '/PLL State Terminator']);
add_line(isolated, 'PLL State Bus/1', 'PLL State Terminator/1', 'autorouting', 'on');
add_block('simulink/Sources/Sine Wave', [isolated '/Synthetic Angle'], ...
    'Amplitude', '0.5', 'Frequency', '5.2', 'SampleTime', '0.005');
add_line(isolated, 'Synthetic Angle/1', 'Angle Sampling/1', 'autorouting', 'on');
add_block('simulink/Sinks/To Workspace', [isolated '/Before Delay'], ...
    'VariableName', 'beforeDelay', 'SaveFormat', 'Timeseries');
add_block('simulink/Sinks/To Workspace', [isolated '/PLL Input'], ...
    'VariableName', 'pllInput', 'SaveFormat', 'Timeseries');
add_line(isolated, 'Angle Sampling/1', 'Before Delay/1', 'autorouting', 'on');
add_line(isolated, 'Unit Delay/1', 'PLL Input/1', 'autorouting', 'on');
set_param(isolated, 'SolverType', 'Fixed-step', 'Solver', 'FixedStepDiscrete', ...
    'FixedStep', '0.005', 'StopTime', '2');

feval(isolated, [], [], [], 'compile');
try
    for block = {holdBlock, pllBlock}
        fprintf('ISOLATED_COMPILED %s SAMPLE_TIME=%s TYPES=%s\n', block{1}, ...
            jsonencode(get_param(block{1}, 'CompiledSampleTime')), ...
            jsonencode(get_param(block{1}, 'CompiledPortDataTypes')));
    end
catch err
    feval(isolated, [], [], [], 'term');
    rethrow(err);
end
feval(isolated, [], [], [], 'term');

result = sim(isolated, 'ReturnWorkspaceOutputs', 'on');
beforeDelay = result.get('beforeDelay');
pllInput = result.get('pllInput');
assert(isequal(beforeDelay.Time, pllInput.Time), 'Logged time grids differ.');
assert(isequal(beforeDelay.Data, pllInput.Data), 'Delay output is not the held input.');
assert(any(diff(beforeDelay.Data) ~= 0), 'Synthetic input did not change.');
save(outputFile, 'beforeDelay', 'pllInput');
fprintf('ISOLATED_MATCH SAMPLES=%d FIRST=%.17g LAST=%.17g OUTPUT=%s\n', ...
    numel(beforeDelay.Time), beforeDelay.Time(1), beforeDelay.Time(end), outputFile);
end

function close_copies(isolated, source)
close_system(isolated, 0);
close_system(source, 0);
end
