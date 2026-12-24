function timing_audit(modelFile, dictionaryFile, scratchDir, outputFile)
% Compile and observe an isolated copy of the reference model.
arguments
    modelFile (1,:) char
    dictionaryFile (1,:) char
    scratchDir (1,:) char
    outputFile (1,:) char
end

assert(isfile(modelFile), 'Model not found: %s', modelFile);
assert(isfile(dictionaryFile), 'Dictionary not found: %s', dictionaryFile);
assert(~isfolder(scratchDir), 'Scratch directory already exists: %s', scratchDir);
mkdir(scratchDir);
[~, modelName, modelExt] = fileparts(modelFile);
[~, dictionaryName, dictionaryExt] = fileparts(dictionaryFile);
modelCopy = fullfile(scratchDir, [modelName modelExt]);
dictionaryCopy = fullfile(scratchDir, [dictionaryName dictionaryExt]);
copyfile(modelFile, modelCopy);
copyfile(dictionaryFile, dictionaryCopy);
cadDir = fullfile(fileparts(fileparts(fileparts(modelFile))), '05_CAD', 'STEP');
geometry = {'LinearRail_V2.stp', 'Pivot_Axel_V2.stp'};
for i = 1:numel(geometry)
    geometryFile = fullfile(cadDir, geometry{i});
    assert(isfile(geometryFile), 'Geometry not found: %s', geometryFile);
    copyfile(geometryFile, fullfile(scratchDir, geometry{i}));
end
addpath(scratchDir);
Simulink.fileGenControl('set', 'CacheFolder', fullfile(scratchDir, 'cache'), ...
    'CodeGenFolder', fullfile(scratchDir, 'codegen'), 'createDir', true);
load_system(modelCopy);
closer = onCleanup(@() close_system(modelName, 0));

dictionary = get_param(modelName, 'DataDictionary');
fprintf('MODEL_COPY=%s\nDICTIONARY_BINDING=%s\n', modelCopy, dictionary);
assert(strcmp(dictionary, [dictionaryName dictionaryExt]), ...
    'Unexpected dictionary binding: %s', dictionary);

ids = [1154 1405 1153 1516 1517 1484 1473 1525 1461 1511];
names = {'angle_hold', 'pll_delay', 'pll', 'protection_hold', ...
    'protection', 'scheduler', 'compensation_scaling', 'regulator', ...
    'waveform', 'governor'};
blocks = cell(size(ids));
for i = 1:numel(ids)
    blocks{i} = Simulink.ID.getFullName(sprintf('%s:%d', modelName, ids(i)));
    fprintf('BLOCK %s SID=%d PATH=%s COMMENTED=%s\n', ...
        names{i}, ids(i), blocks{i}, get_param(blocks{i}, 'Commented'));
end
assert(strcmp(get_param(blocks{2}, 'Commented'), 'through'), ...
    'PLL-path Unit Delay is not commented through.');

for i = 1:3
    ports = get_param(blocks{i}, 'PortHandles');
    if ~isempty(ports.Inport)
        line = get_param(ports.Inport(1), 'Line');
        src = get_param(line, 'SrcPortHandle');
        fprintf('INPUT %s SOURCE=%s PORT=%d\n', names{i}, ...
            getfullname(get_param(src, 'Parent')), get_param(src, 'PortNumber'));
    end
end

pllPorts = get_param(blocks{3}, 'PortHandles');
parent = get_param(blocks{1}, 'Parent');
add_block('simulink/Sinks/To Workspace', [parent '/Stage8B Sampled Angle'], ...
    'VariableName', 'stage8bSampledAngle', 'SaveFormat', 'Timeseries');
add_block('simulink/Sinks/To Workspace', [parent '/Stage8B PLL Input'], ...
    'VariableName', 'stage8bPllInput', 'SaveFormat', 'Timeseries');
add_line(parent, 'Angle Sampling/1', 'Stage8B Sampled Angle/1', 'autorouting', 'on');
add_line(parent, 'Unit Delay/1', 'Stage8B PLL Input/1', 'autorouting', 'on');
loggedPorts = pllPorts.Outport;
loggedNames = {'phase', 'frequency', ...
    'valid', 'amplitude', 'acquisition_elapsed'};
for i = 1:numel(loggedPorts)
    set_param(loggedPorts(i), 'DataLogging', 'on', ...
        'DataLoggingNameMode', 'Custom', 'DataLoggingName', loggedNames{i});
end
set_param(modelName, 'SignalLogging', 'on', 'SignalLoggingName', 'logsout');

feval(modelName, [], [], [], 'compile');
try
    for i = 1:numel(ids)
        st = get_param(blocks{i}, 'CompiledSampleTime');
        types = get_param(blocks{i}, 'CompiledPortDataTypes');
        fprintf('COMPILED %s SAMPLE_TIME=%s TYPES=%s\n', ...
            names{i}, jsonencode(st), jsonencode(types));
    end
catch err
    feval(modelName, [], [], [], 'term');
    rethrow(err);
end
feval(modelName, [], [], [], 'term');

simOut = sim(modelName, 'StopTime', '0.5', 'ReturnWorkspaceOutputs', 'on');
logs = simOut.get('logsout');
assert(~isempty(logs), 'Simulation produced no signal logs.');
observations = struct();
observations.sampled_angle = simOut.get('stage8bSampledAngle');
observations.pll_input = simOut.get('stage8bPllInput');
assert(isequal(observations.sampled_angle.Time, observations.pll_input.Time), ...
    'Angle and PLL-input time grids differ.');
assert(isequal(observations.sampled_angle.Data, observations.pll_input.Data), ...
    'PLL input does not match the sampled angle.');
assert(any(diff(observations.sampled_angle.Data) ~= 0), ...
    'The model angle did not change.');
fprintf('FULL_MODEL_PLL_INPUT_MATCH SAMPLES=%d\n', ...
    numel(observations.sampled_angle.Time));
for i = 1:numel(loggedNames)
    entry = logs.getElement(loggedNames{i});
    assert(~isempty(entry), 'Missing logged signal: %s', loggedNames{i});
    observations.(loggedNames{i}) = entry.Values;
    fprintf('LOG %s SAMPLES=%d FIRST_TIME=%.17g LAST_TIME=%.17g\n', ...
        loggedNames{i}, numel(entry.Values.Time), entry.Values.Time(1), ...
        entry.Values.Time(end));
end
save(outputFile, 'observations');
fprintf('OBSERVATIONS=%s\n', outputFile);
end
